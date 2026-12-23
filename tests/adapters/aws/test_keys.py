"""The records table's key design and the item <-> entity conversions."""

import logging
from dataclasses import fields, replace
from datetime import UTC, datetime, timedelta, timezone
from typing import Any

import pytest

from asmbly_ceramics.adapters.aws import keys
from asmbly_ceramics.domain.dropoff import DropOffState, change_test
from asmbly_ceramics.domain.email import EmailKind, claim, mark_sent, new_email, rejection_occasion
from asmbly_ceramics.domain.firing import EMPTY_RECORD, NO_CONE, FiringRecord, Program, Speed
from asmbly_ceramics.domain.ids import DropOffId, ItemId, LoadId, NoteId
from asmbly_ceramics.domain.load import Load, LoadStatus
from asmbly_ceramics.domain.notes import FiringNote, edit_note, remove_note
from asmbly_ceramics.domain.studio import (
    STARTING_CLAY_BODIES,
    STARTING_CONES,
    Approval,
    CatalogList,
    SettingChange,
    Studio,
    add_item,
    set_default_program,
    set_kiln_counts,
    starting_studio,
)
from asmbly_ceramics.ports.records import Item, Submission
from tests.domain.builders import (
    NOW,
    STAFF,
    TEST_DROP_OFF_NOTE,
    TEST_EMAIL,
    TEST_MESSAGE,
    TEST_NAME,
    TEST_PHONE_DIGITS,
    a_drop_off,
    a_load,
    a_note,
    a_sending_address,
    a_studio,
    an_event,
)


def a_submission() -> Submission:
    return Submission(
        token_hash="made-up-token-hash",
        drop_off_id=DropOffId(7),
        pieces=2,
        firing_type="Glaze",
        glaze_type="House dip",
        created_at=NOW,
        expires_at=NOW + timedelta(days=1),
    )


def every_kind() -> list[Item]:
    studio, change = starting_studio(a_sending_address(), NOW)
    ready = mark_sent(claim(new_email(DropOffId(1), EmailKind.READY, NOW), NOW), NOW, pickup_window_days=14)
    return [
        *(replace(a_drop_off(n, state), version=3) for n, state in enumerate(DropOffState, start=1)),
        *(
            replace(a_load(n, status, members=(1, 2)), version=2)
            for n, status in enumerate(LoadStatus, start=1)
        ),
        replace(studio, version=5),
        change,
        replace(ready, version=4),
        new_email(DropOffId(2), EmailKind.REJECTED, NOW, rejection_occasion(NOW)),
        a_submission(),
        replace(a_submission(), test=True),
        replace(a_drop_off(21, test=True, test_note=TEST_DROP_OFF_NOTE), version=1),
        replace(a_drop_off(22, DropOffState.CLOSED, test=True, test_note=TEST_DROP_OFF_NOTE), version=5),
        replace(a_drop_off(23, test=True), version=1),
        change_test(a_drop_off(24, test=True), test=False, note="", by="alex", at=NOW),
        an_event(4, "Started firing"),
        replace(a_note(12, a_load(4)), version=2),
    ]


@pytest.mark.parametrize("entity", every_kind(), ids=lambda e: type(e).__name__)
def test_keys_round_trip_every_item_kind(entity: Item) -> None:
    version = getattr(entity, "version", None)
    item = keys.to_item(entity, keys.item_key(entity), version)
    assert keys.from_item(item) == entity
    assert isinstance(item["type"]["S"], str)
    assert ("version" in item) == (version is not None)


def test_drop_off_item_puts_personal_details_in_their_own_attributes() -> None:
    rejected = a_drop_off(12, DropOffState.REJECTED)
    item = keys.to_item(rejected, keys.item_key(rejected), 1)
    assert item["contact_name"] == {"S": TEST_NAME}
    assert item["contact_email"] == {"S": TEST_EMAIL}
    assert item["contact_phone"] == {"S": TEST_PHONE_DIGITS}
    assert item["rejection_message"] == {"S": TEST_MESSAGE}
    keyed = {item[name]["S"] for name in ("PK", "SK", "GSI1PK", "GSI1SK")}
    for detail in (TEST_NAME, TEST_EMAIL, TEST_PHONE_DIGITS, TEST_MESSAGE):
        assert not [k for k in keyed if detail in k]  # never in a key
    assert (item["PK"], item["SK"], item["GSI1PK"]) == (
        {"S": "DROPOFF#AC-12"},
        {"S": "META"},
        {"S": "DROPOFF#rejected"},
    )
    assert item["GSI1SK"] == {"S": "2026-11-13T18:30:00.000000Z#AC-12"}


def test_email_item_status_is_a_top_level_string_for_the_stream_filter() -> None:
    email = new_email(DropOffId(12), EmailKind.RECEIVED, NOW)
    item = keys.to_item(email, keys.item_key(email), 1)
    # Phase 7's filter: {"dynamodb": {"NewImage": {"type": {"S": ["email"]}, "status": {"S": ["pending"]}}}}
    assert (item["type"], item["status"]) == ({"S": "email"}, {"S": "pending"})
    assert (item["PK"], item["SK"]) == ({"S": "EMAIL#AC-12"}, {"S": "received"})
    assert (item["GSI2PK"], item["GSI2SK"]) == (
        {"S": "EMAIL#pending"},
        {"S": "2026-11-13T18:30:00.000000Z#AC-12#received"},
    )
    rejected = new_email(DropOffId(12), EmailKind.REJECTED, NOW, rejection_occasion(NOW))
    assert keys.item_key(rejected)["SK"] == {"S": "rejected#2026-11-13T18:30:00.000000+00:00"}


def test_a_submission_expires_by_ttl_and_holds_no_contact() -> None:
    submission = a_submission()
    item = keys.to_item(submission, keys.item_key(submission), None)
    assert item["ttl"] == {"N": str(int((NOW + timedelta(days=1)).timestamp()))}
    assert item["PK"] == {"S": "SUBMISSION#made-up-token-hash"}
    assert not {"contact_name", "contact_email", "contact_phone"} & set(item)


def test_a_test_drop_off_stores_its_tick_and_note_and_another_stores_neither() -> None:
    a_test = a_drop_off(12, test=True, test_note=TEST_DROP_OFF_NOTE)
    item = keys.to_item(a_test, keys.item_key(a_test), 1)
    assert (item["test"], item["test_note"]) == ({"BOOL": True}, {"S": TEST_DROP_OFF_NOTE})
    assert not [n for n in ("PK", "SK", "GSI1PK", "GSI1SK") if TEST_DROP_OFF_NOTE in item[n]["S"]]
    without_note = a_drop_off(12, test=True)
    item = keys.to_item(without_note, keys.item_key(without_note), 1)
    assert item["test"] == {"BOOL": True}
    assert "test_note" not in item
    other = a_drop_off(12)
    # As an item stored before #77 is, which `test_keys_round_trip_every_item_kind` reads back.
    assert not {"test", "test_note"} & set(keys.to_item(other, keys.item_key(other), 1))


@pytest.mark.parametrize("state", [state for state in DropOffState if state is not DropOffState.DELETED])
def test_a_corrected_test_keeps_every_other_attribute_and_not_the_old_text(state: DropOffState) -> None:
    """Its index keys, contact, photos and closing time included (#78)."""
    before = a_drop_off(12, state, test=True, test_note=TEST_DROP_OFF_NOTE)
    after = change_test(before, test=True, note="One made-up coat.", by="alex", at=NOW)
    old = keys.to_item(before, keys.item_key(before), 1)
    new = keys.to_item(after, keys.item_key(after), 1)
    assert not {"test_changed_by", "test_changed_at"} & set(old)
    assert new == old | {
        "test_note": {"S": "One made-up coat."},
        "test_changed_by": {"S": "alex"},
        "test_changed_at": {"S": keys.iso(NOW)},
    }
    assert TEST_DROP_OFF_NOTE not in str(new)
    removed = change_test(after, test=False, note="", by="alex", at=NOW)
    item = keys.to_item(removed, keys.item_key(removed), 1)
    assert not {"test", "test_note"} & set(item)
    assert "made-up coat" not in str(item)


@pytest.mark.parametrize("stored", [None, {"BOOL": False}, {"S": "true"}, {"N": "1"}])
def test_a_note_without_the_tick_is_ignored(stored: Any) -> None:
    drop_off = a_drop_off(12)
    item = keys.to_item(drop_off, keys.item_key(drop_off), 1) | {"test_note": {"S": "Stray."}}
    if stored is not None:
        item["test"] = stored
    assert keys.from_item(item) == replace(drop_off, version=1)


def test_a_submission_holds_the_tick_never_a_note() -> None:
    submission = replace(a_submission(), test=True)
    item = keys.to_item(submission, keys.item_key(submission), None)
    assert item["test"] == {"BOOL": True}
    assert "test_note" not in item
    assert "test" not in keys.to_item(a_submission(), keys.item_key(a_submission()), None)


def test_times_sort_as_strings_with_fixed_microseconds() -> None:
    whole = datetime(2026, 11, 13, 18, 30, tzinfo=UTC)
    later = whole + timedelta(microseconds=1)
    assert keys.iso(whole) == "2026-11-13T18:30:00.000000Z"
    assert keys.iso(whole) < keys.iso(later)
    austin = whole.astimezone(timezone(timedelta(hours=-6)))
    assert keys.iso(austin) == keys.iso(whole)  # any offset, one string
    assert keys.parse_iso(keys.iso(later)) == later
    with pytest.raises(ValueError, match="aware"):
        keys.iso(whole.replace(tzinfo=None))


def test_two_history_keys_at_one_instant_differ_and_are_cursors() -> None:
    change = SettingChange(NOW, STAFF, "Pickup window: 10 → 14 days")
    first, second = keys.item_key(change)["SK"]["S"], keys.item_key(change)["SK"]["S"]
    assert first != second
    assert first.startswith("HISTORY#2026-11-13T18:30:00.000000Z#")
    assert keys.is_history_cursor(first.removeprefix("HISTORY#"))
    assert not keys.is_history_cursor(first)


def test_an_item_of_no_entity_type_is_refused() -> None:
    with pytest.raises(ValueError, match="entity"):
        keys.from_item({"PK": {"S": "COUNTER#dropoff"}, "type": {"S": "counter"}})
    with pytest.raises(ValueError, match="whole numbers"):
        keys.from_item({"type": {"S": "studio"}, "version": {"N": "1.5"}})


def test_a_drop_off_holding_anothers_photos_is_refused() -> None:
    drop_off = a_drop_off(1)
    other: Any = replace(drop_off, photos=a_drop_off(2).photos)
    with pytest.raises(ValueError, match="own"):
        keys.to_item(other, keys.item_key(other), 1)


@pytest.mark.parametrize(
    ("kind", "occasion"),
    [(EmailKind.RECEIVED, ""), (EmailKind.READY, ""), (EmailKind.REJECTED, rejection_occasion(NOW))],
)
def test_parse_email_key_inverts_email_key(kind: EmailKind, occasion: str) -> None:
    stored = keys.email_key(DropOffId(12), kind, occasion)
    assert keys.parse_email_key(stored) == (DropOffId(12), kind, occasion)


@pytest.mark.parametrize("kind", list(EmailKind))
def test_parse_email_key_takes_back_every_email_the_domain_makes(kind: EmailKind) -> None:
    occasion = rejection_occasion(NOW) if kind is EmailKind.REJECTED else ""
    email = new_email(DropOffId(12), kind, NOW, occasion)
    stored = keys.email_key(email.drop_off_id, email.kind, email.occasion)
    assert keys.parse_email_key(stored) == (email.drop_off_id, email.kind, email.occasion)


def test_parse_email_key_applies_the_domains_occasion_rule(monkeypatch: pytest.MonkeyPatch) -> None:
    stored = keys.email_key(DropOffId(12), EmailKind.RECEIVED)
    monkeypatch.setattr(keys, "is_email_occasion", lambda kind, occasion: False)
    with pytest.raises(ValueError, match=r"^not an email key$"):
        keys.parse_email_key(stored)


@pytest.mark.parametrize(
    "stored",
    [
        keys.drop_off_key(DropOffId(12)),
        keys.studio_key(),
        keys.key("EMAIL#AC-012", "received"),
        keys.key("EMAIL#AC-12", "sent"),
        keys.key("EMAIL#AC-12", "received#" + rejection_occasion(NOW)),
        keys.key("EMAIL#AC-12", "rejected"),
        keys.key("EMAIL#AC-12", "rejected#yesterday"),
        keys.key("EMAIL#AC-12", "received#"),
        {"PK": {"S": "EMAIL#AC-12"}},
        {"PK": {"N": "12"}, "SK": {"S": "received"}},
        {},
    ],
)
def test_parse_email_key_refuses_any_other_key(stored: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match=r"^not an? (email|records) key$"):
        keys.parse_email_key(stored)


# A load's test flag, its firing stamps and its firing record (#42)

FULL_RECORD = FiringRecord(
    percent_full=85,
    firing_number=98,
    all_time_number=252,
    program=Program(preheat_hours=0, cone=ItemId("cone-6"), speed=Speed.MEDIUM, hold_minutes=7),
    firing_minutes=698,
    max_temp_f=2236,
    board_temp_f=156,
    cost_cents=819,
    cone_top=100,
    cone_center=0,
    cone_bottom=NO_CONE,
)


def stored(load: Load) -> dict[str, Any]:
    return keys.to_item(load, keys.item_key(load), load.version)


def test_load_round_trips_with_record_and_stamps() -> None:
    load = replace(a_load(4, LoadStatus.FIRED, members=(1,), test=True, record=FULL_RECORD), version=3)
    item = stored(load)
    assert keys.from_item(item) == load
    assert (item["test"], item["firing_started_by"], item["fired_by"]) == (
        {"BOOL": True},
        {"S": STAFF},
        {"S": STAFF},
    )
    assert item["firing_started_at"] == {"S": "2026-11-13T18:30:00.000000Z"}
    record = item["record"]["M"]
    assert (record["cost_cents"], record["cone_bottom"], record["cone_center"]) == (
        {"N": "819"},
        {"S": "none"},
        {"N": "0"},
    )
    assert record["program"]["M"]["speed"] == {"S": "medium"}
    partial = replace(load, record=FiringRecord(max_temp_f=2236, program=Program(hold_minutes=7)))
    assert keys.from_item(stored(partial)) == partial
    assert set(stored(partial)["record"]["M"]) == {"max_temp_f", "program"}


def test_empty_record_stores_no_record() -> None:
    item = stored(a_load(4, LoadStatus.LOADING))
    assert not {"record", "program_cone", "test", "firing_started_by", "firing_started_at", "fired_by"} & set(
        item
    )
    load = keys.from_item(item)
    assert isinstance(load, Load)
    assert load.record == EMPTY_RECORD
    no_program = replace(a_load(4), record=FiringRecord(percent_full=0))
    assert stored(no_program)["record"] == {"M": {"percent_full": {"N": "0"}}}


def test_old_load_item_reads_with_defaults() -> None:
    old = replace(a_load(4, LoadStatus.FIRED, members=(1,), before_42=True), version=2)
    item = stored(old)
    # As phase 1's code found it: none of the attributes #42 adds.
    for name in ("test", "firing_started_by", "firing_started_at", "fired_by", "record", "program_cone"):
        assert name not in item
    load = keys.from_item(item)
    assert isinstance(load, Load)
    assert load == old
    assert (load.test, load.firing_started_by, load.firing_started_at, load.fired_by, load.record) == (
        False,
        None,
        None,
        None,
        EMPTY_RECORD,
    )


@pytest.mark.parametrize(
    "record",
    [
        {"M": {"max_temp_f": {"S": "hot"}}},  # a number as text
        {"M": {"max_temp_f": {"BOOL": True}}},
        {"M": {"cone_top": {"S": "half"}}},
        {"M": {"program": {"M": {"speed": {"S": "warp"}}}}},
        {"M": {"program": {"M": {"cone": {"N": "6"}}}}},
        {"M": {"program": {"S": "fast"}}},
        {"S": "a record"},
    ],
)
def test_bad_record_map_names_only_the_load(record: dict[str, Any]) -> None:
    item = stored(a_load(4, LoadStatus.FIRED, members=(1,)))
    item["record"] = record
    with pytest.raises(ValueError, match=r"^load L-4's firing record doesn't parse$"):
        keys.from_item(item)


def test_unknown_record_keys_are_ignored() -> None:
    load = a_load(4, LoadStatus.FIRED, members=(1,), record=FULL_RECORD)
    item = stored(load)
    item["record"]["M"]["colour"] = {"S": "red"}
    item["record"]["M"]["program"]["M"]["flavour"] = {"N": "6"}
    assert keys.from_item(item) == load


def test_record_keys_name_every_field() -> None:
    assert {field.name for field in fields(FiringRecord)} == keys._RECORD_KEYS
    assert {field.name for field in fields(Program)} == keys._PROGRAM_KEYS


def test_program_cone_is_top_level() -> None:
    load = a_load(
        4, LoadStatus.FIRING, members=(1,), record=FiringRecord(program=Program(cone=ItemId("cone-6")))
    )
    assert stored(load)["program_cone"] == {"S": "cone-6"}
    assert "program_cone" not in stored(replace(load, record=FiringRecord(percent_full=50)))


# The studio's lists and item fields (#42, #17)


def a_full_studio() -> Studio:
    studio, _ = starting_studio(a_sending_address(), NOW)
    studio, _ = set_kiln_counts(studio, ItemId("helios"), "97", "251", "kiln-tech", NOW)
    studio, _ = add_item(studio, CatalogList.CONES, "^04", "kiln-tech", NOW)
    studio, _ = add_item(
        studio, CatalogList.CLAY_BODIES, "Speckled Buff", "kiln-tech", NOW, approval=Approval.NOT_APPROVED
    )
    studio, _ = set_default_program(studio, ItemId("glaze"), {"cone": "item-04"}, "kiln-tech", NOW)
    return replace(studio, version=3)


def test_studio_round_trips_new_lists_and_fields() -> None:
    studio = a_full_studio()
    item = keys.to_item(studio, keys.studio_key(), studio.version)
    assert keys.from_item(item) == studio
    helios = next(i for i in item["kilns"]["L"] if i["M"]["id"] == {"S": "helios"})["M"]
    assert helios["counts"]["M"] == {
        "since_elements": {"N": "97"},
        "all_time": {"N": "251"},
        "as_of": {"S": keys.iso(NOW)},
    }
    glaze = item["firing_types"]["L"][1]["M"]
    assert glaze["default_program"]["M"] == {"cone": {"S": "item-04"}}
    # An item with neither holds no attribute for them (never a null).
    athena = item["kilns"]["L"][0]["M"]
    assert "counts" not in athena
    assert "default_program" not in athena


def test_an_empty_default_program_round_trips() -> None:
    studio = a_full_studio()
    bisque = replace(studio.firing_types[0], default_program=Program())
    studio = replace(studio, firing_types=(bisque, *studio.firing_types[1:]))
    assert keys.from_item(keys.to_item(studio, keys.studio_key(), 1)) == replace(studio, version=1)


def test_old_studio_item_reads_starting_lists() -> None:
    studio = a_full_studio()
    item = keys.to_item(studio, keys.studio_key(), studio.version)
    del item["cones"], item["clay_bodies"]
    for listed in (*item["kilns"]["L"], *item["firing_types"]["L"]):
        listed["M"].pop("counts", None)
        listed["M"].pop("default_program", None)
    old = keys.from_item(item)
    assert isinstance(old, Studio)
    assert old.cones == STARTING_CONES
    assert old.clay_bodies == STARTING_CLAY_BODIES
    assert all(i.approval is None for i in old.clay_bodies)
    assert all(i.counts is None for i in old.kilns)
    assert all(i.default_program is None for i in old.firing_types)


def test_studio_round_trips_the_received_emails_cap() -> None:
    studio = replace(a_full_studio(), received_emails_per_day=120)
    item = keys.to_item(studio, keys.studio_key(), studio.version)
    assert item["received_emails_per_day"] == {"N": "120"}
    assert keys.from_item(item) == studio


def test_old_studio_item_reads_a_cap_of_300() -> None:
    studio = replace(a_full_studio(), received_emails_per_day=120)
    item = keys.to_item(studio, keys.studio_key(), studio.version)
    del item["received_emails_per_day"]
    old = keys.from_item(item)
    assert isinstance(old, Studio)
    assert old.received_emails_per_day == 300


@pytest.mark.parametrize(
    "counts",
    [
        {"M": {"since_elements": {"BOOL": True}, "all_time": {"N": "2"}, "as_of": {"S": "x"}}},
        {"M": {"since_elements": {"S": "1"}, "all_time": {"N": "2"}, "as_of": {"S": "x"}}},
        {"M": {"since_elements": {"N": "1"}, "all_time": {"N": "2"}, "as_of": {"S": "not a time"}}},
        {"M": {"since_elements": {"N": "1"}, "all_time": {"N": "2"}, "as_of": {"N": "5"}}},
        {"M": {"since_elements": {"N": "1"}, "all_time": {"N": "2"}}},
        {"S": "97"},
    ],
)
def test_kiln_counts_of_the_wrong_type_read_as_none_and_are_logged(
    counts: dict[str, Any], caplog: pytest.LogCaptureFixture
) -> None:
    # Like a bad default program, it costs that kiln's counts, not the whole studio.
    caplog.set_level(logging.INFO, logger="asmbly_ceramics")
    studio = a_full_studio()
    item = keys.to_item(studio, keys.studio_key(), studio.version)
    item["kilns"]["L"][0]["M"]["counts"] = counts
    read = keys.from_item(item)
    assert isinstance(read, Studio)
    assert read.kilns[0].counts is None
    assert read.kilns[1:] == studio.kilns[1:]
    assert read.firing_types == studio.firing_types
    [record] = [r for r in caplog.records if getattr(r, "event", "") == "unexpected_item"]
    assert record.levelno == logging.ERROR
    assert getattr(record, "item", None) == "athena"
    assert getattr(record, "error_code", None) == "UnexpectedItem"


@pytest.mark.parametrize(
    "program",
    [
        {"S": "slow"},
        {"M": {"speed": {"S": "warp"}}},
        {"M": {"cone": {"N": "6"}}},
        {"M": {"hold_minutes": {"S": "10"}}},
        {"M": {"preheat_hours": {"BOOL": True}}},
    ],
)
def test_a_default_program_of_the_wrong_type_reads_as_none_and_is_logged(
    program: dict[str, Any], caplog: pytest.LogCaptureFixture
) -> None:
    # It costs that program, not the whole studio: staff can still open the console.
    caplog.set_level(logging.INFO, logger="asmbly_ceramics")
    studio = a_full_studio()
    item = keys.to_item(studio, keys.studio_key(), studio.version)
    item["firing_types"]["L"][0]["M"]["default_program"] = program
    read = keys.from_item(item)
    assert isinstance(read, Studio)
    assert read.firing_types[0].default_program is None
    assert read.firing_types[1:] == studio.firing_types[1:]
    assert read.kilns == studio.kilns
    [record] = [r for r in caplog.records if getattr(r, "event", "") == "unexpected_item"]
    assert record.levelno == logging.ERROR
    assert getattr(record, "item", None) == "bisque"
    assert getattr(record, "error_code", None) == "UnexpectedItem"


# Load events and notes (#42, #17)


def test_event_item() -> None:
    event = an_event(4, "Fired")
    item = keys.to_item(event, keys.item_key(event), None)
    assert item["PK"] == {"S": "LOAD#L-4"}
    assert item["SK"]["S"].startswith("EVENT#2026-11-13T18:30:00.000000Z#")
    assert len(item["SK"]["S"].rsplit("#", 1)[1]) == keys.HISTORY_SUFFIX_HEX
    assert keys.item_key(event) != keys.item_key(event)  # two at one instant both land
    assert item["type"] == {"S": "load_event"}
    assert "version" not in item
    assert "GSI1PK" not in item  # read by its load's partition only
    assert keys.from_item(item) == event


def test_note_item_round_trip() -> None:
    note = replace(a_note(12, a_load(4), glaze_types=("house-dip-glaze",), clay_bodies=()), version=1)
    edited = edit_note(
        note, "Pinholes at the shoulder.", [], [], None, "glaze-lead", NOW + timedelta(hours=1), a_studio()
    )
    for entity in (note, edited):
        item = keys.to_item(entity, keys.item_key(entity), entity.version + 1)
        assert item["PK"] == {"S": "LOAD#L-4"}
        assert item["SK"] == {"S": "NOTE#N-12"}
        assert item["GSI1PK"] == {"S": "NOTE"}
        assert item["GSI1SK"] == {"S": "2026-11-13T18:30:00.000000Z#N-12"}  # written, not edited
        assert keys.from_item(item) == replace(entity, version=entity.version + 1)
    assert keys.to_item(note, keys.item_key(note), 2)["clay_bodies"] == {"L": []}
    assert keys.note_key(LoadId(4), NoteId(12)) == keys.item_key(note)


def test_removed_note_leaves_the_note_partition() -> None:
    removed = remove_note(a_note(12, a_load(4)), STAFF, NOW + timedelta(hours=1))
    item = keys.to_item(removed, keys.item_key(removed), 1)
    assert item["GSI1PK"] == {"S": "NOTE#removed"}
    assert item["removed_by"] == {"S": STAFF}
    assert keys.from_item(item) == replace(removed, version=1)


def test_note_with_no_ruling() -> None:
    note = a_note(3, ruling=None)
    item = keys.to_item(note, keys.item_key(note), 1)
    assert "ruling" not in item
    assert "edited_at" not in item
    assert "removed_at" not in item
    parsed = keys.from_item(item)
    assert isinstance(parsed, FiringNote)
    assert parsed.ruling is None


def test_a_clay_body_s_status_is_stored_only_when_set() -> None:
    item = keys.to_item(a_full_studio(), keys.studio_key(), 3)
    clays = {i["M"]["id"]["S"]: i["M"] for i in item["clay_bodies"]["L"]}
    assert clays["speckled-buff"]["approval"] == {"S": "not_approved"}
    assert "approval" not in clays["cinco-blanco"]
    assert "approval" not in item["cones"]["L"][0]["M"]


def test_a_clay_body_stored_before_the_status_reads_as_not_set() -> None:
    studio = a_full_studio()
    item = keys.to_item(studio, keys.studio_key(), studio.version)
    for listed in item["clay_bodies"]["L"]:
        listed["M"].pop("approval", None)
    old = keys.from_item(item)
    assert isinstance(old, Studio)
    assert [i.name for i in old.clay_bodies] == [i.name for i in studio.clay_bodies]
    assert all(i.approval is None for i in old.clay_bodies)


@pytest.mark.parametrize("approval", [{"S": "perhaps"}, {"S": ""}, {"N": "1"}, {"L": []}])
def test_an_unknown_clay_status_reads_as_not_set_and_is_logged(
    approval: dict[str, Any], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="asmbly_ceramics")
    studio = a_full_studio()
    item = keys.to_item(studio, keys.studio_key(), studio.version)
    item["clay_bodies"]["L"][-1]["M"]["approval"] = approval
    read = keys.from_item(item)
    speckled = replace(studio.clay_bodies[-1], approval=None)
    assert read == replace(studio, clay_bodies=(*studio.clay_bodies[:-1], speckled))
    [record] = [r for r in caplog.records if getattr(r, "event", "") == "unexpected_item"]
    assert record.levelno == logging.ERROR
    assert getattr(record, "item", None) == "speckled-buff"
    assert getattr(record, "error_code", None) == "UnexpectedItem"
