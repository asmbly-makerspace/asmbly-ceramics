from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Unpack, cast

import pytest

from asmbly_ceramics.domain import errors
from asmbly_ceramics.domain.dropoff import (
    DropOff,
    DropOffState,
    can_be_deleted,
    can_change_test,
    change_test,
    checked_test_note,
    delete_drop_off,
    new_drop_off,
    normalized_recipient,
    reject,
    require_deletable,
    undo_rejection,
)
from asmbly_ceramics.domain.ids import DropOffId, ItemId
from asmbly_ceramics.domain.limits import MESSAGE_MAX, NAME_MAX, STUDIO_TZ, TEST_NOTE_MAX
from asmbly_ceramics.domain.photos import PhotoRef
from asmbly_ceramics.domain.studio import CatalogItem, CatalogList, ItemStatus, Studio, retire_item
from tests.domain.builders import (
    NOW,
    STAFF,
    TEST_DROP_OFF_NOTE,
    TEST_EMAIL,
    TEST_MESSAGE,
    TEST_NAME,
    TEST_PHONE,
    TEST_PHONE_DIGITS,
    DetailsArgs,
    a_drop_off,
    a_studio,
    an_address,
    details,
    photo_refs,
)

AC1 = DropOffId(1)
OTHER = ItemId("other")
DRYING = ItemId("needs-more-time-to-dry")


def retired(which: CatalogList, id: str) -> Studio:
    studio, _ = retire_item(a_studio(), which, ItemId(id), STAFF, NOW)
    return studio


def a_reason(id: ItemId = DRYING) -> CatalogItem:
    return a_studio().item(CatalogList.REASONS, id)


def refusal(**overrides: Unpack[DetailsArgs]) -> errors.InvalidDetails:
    with pytest.raises(errors.InvalidDetails) as caught:
        details(**overrides)
    return caught.value


def assert_no_personal_detail(text: str) -> None:
    for detail in (
        TEST_NAME,
        "Test",
        "Person",
        TEST_EMAIL,
        "test.person",
        TEST_PHONE,
        TEST_PHONE_DIGITS,
        "0100",
    ):
        assert detail not in text
    assert TEST_MESSAGE not in text
    assert "unglazed" not in text
    assert "@" not in text


# The details the form sends (#2)


def test_details_accept_a_valid_bisque_and_a_valid_glaze_drop_off() -> None:
    bisque = details()
    assert (bisque.pieces, bisque.firing_type, bisque.glaze_type) == (3, "bisque", None)
    assert (bisque.contact.name, bisque.contact.email, bisque.contact.phone) == (
        TEST_NAME,
        TEST_EMAIL,
        TEST_PHONE_DIGITS,
    )
    glaze = details(firing_type="glaze", glaze_type="house-dip-glaze", pieces=" 50 ", photo_count=6)
    assert (glaze.pieces, glaze.firing_type, glaze.glaze_type) == (50, "glaze", "house-dip-glaze")


def test_fields_are_stripped_and_an_empty_glaze_is_none_for_bisque() -> None:
    checked = details(name="  " + TEST_NAME + " ", email=" " + TEST_EMAIL + " ", glaze_type="", pieces="1")
    assert (checked.contact.name, checked.contact.email, checked.glaze_type, checked.pieces) == (
        TEST_NAME,
        TEST_EMAIL,
        None,
        1,
    )


def test_item_ids_are_stripped_and_a_blank_glaze_type_is_none() -> None:
    assert details(firing_type=" bisque ", glaze_type="  ").glaze_type is None
    glaze = details(firing_type="glaze\n", glaze_type=" commercial-glaze ")
    assert (glaze.firing_type, glaze.glaze_type) == ("glaze", "commercial-glaze")
    assert refusal(firing_type="  ").errors == {"firing_type": "firing_type.required"}
    assert refusal(firing_type="glaze", glaze_type=" ").errors == {"glaze_type": "glaze_type.required"}


def test_a_phone_is_kept_as_its_digits() -> None:
    assert details(phone="+1 " + "512.555." + "0100").contact.phone == "1" + TEST_PHONE_DIGITS
    assert details(phone="5125550" + "100").contact.phone == TEST_PHONE_DIGITS


def test_control_characters_are_removed_from_the_name() -> None:
    assert details(name="Test\r\nPer​son\x00").contact.name == "TestPerson"
    assert details(name="\tTest Person\x7f").contact.name == TEST_NAME


def test_line_and_paragraph_separators_are_removed_from_the_name() -> None:
    assert details(name="Test\u2028 Person\u2029").contact.name == TEST_NAME


def test_the_longest_name_is_accepted() -> None:
    assert details(name="n" * NAME_MAX).contact.name == "n" * NAME_MAX


REFUSALS: list[tuple[str, DetailsArgs, str, str]] = [
    ("empty name", {"name": "  "}, "name", "name.required"),
    ("name of control characters", {"name": "\r\n\x00​"}, "name", "name.required"),
    ("long name", {"name": "n" * (NAME_MAX + 1)}, "name", "name.too_long"),
    ("missing email", {"email": " "}, "email", "email.required"),
    ("email without @", {"email": "test.person.example.org"}, "email", "email.invalid"),
    ("email with two @", {"email": an_address("test@person")}, "email", "email.invalid"),
    ("email with a space", {"email": an_address("test person")}, "email", "email.invalid"),
    ("email with a CR", {"email": an_address("test\rperson")}, "email", "email.invalid"),
    ("email with an LF", {"email": an_address("test\nperson")}, "email", "email.invalid"),
    ("missing phone", {"phone": ""}, "phone", "phone.required"),
    ("phone with letters", {"phone": "512 555 CALL"}, "phone", "phone.invalid"),
    ("phone of 9 digits", {"phone": "512 555 " + "010"}, "phone", "phone.invalid"),
    ("phone of 16 digits", {"phone": "1" * 16}, "phone", "phone.invalid"),
    ("phone with Arabic digits", {"phone": "٥١٢٥٥٥٠١٠٠"}, "phone", "phone.invalid"),
    ("pieces 0", {"pieces": "0"}, "pieces", "pieces.invalid"),
    ("pieces 51", {"pieces": "51"}, "pieces", "pieces.invalid"),
    ("pieces 2.5", {"pieces": "2.5"}, "pieces", "pieces.invalid"),
    ("pieces two", {"pieces": "two"}, "pieces", "pieces.invalid"),
    ("pieces in another script", {"pieces": "٣"}, "pieces", "pieces.invalid"),
    ("pieces superscript", {"pieces": "³"}, "pieces", "pieces.invalid"),
    ("pieces of many digits", {"pieces": "9" * 5000}, "pieces", "pieces.invalid"),
    ("missing firing type", {"firing_type": ""}, "firing_type", "firing_type.required"),
    ("unknown firing type", {"firing_type": "raku"}, "firing_type", "firing_type.unknown"),
    ("glaze missing for Glaze", {"firing_type": "glaze"}, "glaze_type", "glaze_type.required"),
    ("glaze given for Bisque", {"glaze_type": "house-dip-glaze"}, "glaze_type", "glaze_type.not_allowed"),
    (
        "unknown glaze type",
        {"firing_type": "glaze", "glaze_type": "celadon"},
        "glaze_type",
        "glaze_type.unknown",
    ),
    ("0 photos", {"photo_count": 0}, "photos", "photos.count"),
    ("7 photos", {"photo_count": 7}, "photos", "photos.count"),
    ("photo count True", {"photo_count": True}, "photos", "photos.count"),
    ("photo count 2.0", {"photo_count": cast(int, 2.0)}, "photos", "photos.count"),
]


@pytest.mark.parametrize(
    ("overrides", "field", "key"), [r[1:] for r in REFUSALS], ids=[r[0] for r in REFUSALS]
)
def test_each_field_refusal_has_its_key(overrides: DetailsArgs, field: str, key: str) -> None:
    assert refusal(**overrides).errors == {field: key}


def test_a_retired_firing_type_is_refused() -> None:
    studio = retired(CatalogList.FIRING_TYPES, "bisque")
    assert refusal(studio=studio).errors == {"firing_type": "firing_type.unknown"}


def test_a_retired_glaze_type_is_refused() -> None:
    studio = retired(CatalogList.GLAZE_TYPES, "house-dip-glaze")
    assert refusal(studio=studio, firing_type="glaze", glaze_type="house-dip-glaze").errors == {
        "glaze_type": "glaze_type.unknown"
    }


def test_with_a_refused_firing_type_only_a_given_glaze_type_is_checked() -> None:
    assert refusal(firing_type="raku").errors == {"firing_type": "firing_type.unknown"}
    assert refusal(firing_type="raku", glaze_type="house-dip-glaze").errors == {
        "firing_type": "firing_type.unknown"
    }
    assert refusal(firing_type="raku", glaze_type="celadon").errors == {
        "firing_type": "firing_type.unknown",
        "glaze_type": "glaze_type.unknown",
    }


def test_several_bad_fields_are_reported_together() -> None:
    caught = refusal(name="", email="nobody", phone="12", pieces="0", firing_type="glaze", photo_count=9)
    assert caught.errors == {
        "name": "name.required",
        "email": "email.invalid",
        "phone": "phone.invalid",
        "pieces": "pieces.invalid",
        "glaze_type": "glaze_type.required",
        "photos": "photos.count",
    }


@pytest.mark.parametrize("overrides", [r[1] for r in REFUSALS], ids=[r[0] for r in REFUSALS])
def test_a_refusal_message_holds_no_personal_detail(overrides: DetailsArgs) -> None:
    # Every other field holds the made-up person's details, which must not come back.
    caught = refusal(**overrides)
    for text in (caught.message, str(caught), repr(caught), repr(caught.args), repr(dict(caught.errors))):
        assert_no_personal_detail(text)


def test_a_drop_off_repr_holds_no_personal_detail() -> None:
    rejected = a_drop_off(state=DropOffState.REJECTED)
    assert rejected.contact is not None
    assert rejected.rejection is not None
    assert rejected.rejection.message == TEST_MESSAGE
    for value in (rejected, rejected.contact, rejected.rejection, details()):
        assert_no_personal_detail(repr(value))
        assert_no_personal_detail(str(value))
    assert "AC-1" not in repr(rejected)  # the dataclass repr shows DropOffId(number=1)
    assert "DropOffId(number=1)" in repr(rejected)


# A test drop-off and its note (#77)


def test_details_default_to_not_a_test() -> None:
    assert (details().test, details().test_note) == (False, None)
    drop_off = a_drop_off()
    assert (drop_off.test, drop_off.test_note) == (False, None)


def test_a_test_keeps_its_note_cleaned() -> None:
    checked = details(test=True, test_note="  Cone 6.\r\nTwo coats.\u200b ")
    assert (checked.test, checked.test_note) == (True, "Cone 6.\nTwo coats.")
    drop_off = new_drop_off(AC1, checked, photo_refs(AC1), NOW)
    assert (drop_off.test, drop_off.test_note) == (True, "Cone 6.\nTwo coats.")


def test_a_test_with_no_note_is_taken() -> None:
    checked = details(test=True)
    assert (checked.test, checked.test_note) == (True, None)


@pytest.mark.parametrize("note", ["", " \r\n\t ", "\u200b"])
def test_a_blank_note_is_none(note: str) -> None:
    checked = details(test=True, test_note=note)
    assert (checked.test, checked.test_note) == (True, None)


def test_an_unticked_note_is_dropped_unchecked() -> None:
    note = an_address("someone") + "\x00" + "n" * TEST_NOTE_MAX
    checked = details(test=False, test_note=note)
    assert (checked.test, checked.test_note) == (False, None)
    assert checked_test_note(False, note) == (None, None)


TEST_NOTE_REFUSALS = [
    ("a control character", "New\x00glaze", "test_note.plain"),
    ("501 characters", "n" * (TEST_NOTE_MAX + 1), "test_note.too_long"),
    ("an email address", "Ask " + an_address("someone"), "test_note.personal"),
    ("a phone number", "Call " + TEST_PHONE, "test_note.personal"),
]


@pytest.mark.parametrize(
    ("note", "key"), [r[1:] for r in TEST_NOTE_REFUSALS], ids=[r[0] for r in TEST_NOTE_REFUSALS]
)
def test_each_note_refusal_has_its_key(note: str, key: str) -> None:
    caught = refusal(test=True, test_note=note)
    assert caught.errors == {"test_note": key}
    assert note not in repr(caught) + str(caught)
    assert checked_test_note(True, note) == (None, key)  # a refused note is never handed back


def test_the_longest_note_is_accepted() -> None:
    assert details(test=True, test_note="n" * TEST_NOTE_MAX).test_note == "n" * TEST_NOTE_MAX


def test_a_note_refusal_comes_with_the_others() -> None:
    assert refusal(name="", photo_count=0, test=True, test_note="n" * (TEST_NOTE_MAX + 1)).errors == {
        "name": "name.required",
        "photos": "photos.count",
        "test_note": "test_note.too_long",
    }


def test_the_note_is_in_no_repr() -> None:
    drop_off = a_drop_off(test=True, test_note=TEST_DROP_OFF_NOTE)
    assert drop_off.test_note == TEST_DROP_OFF_NOTE
    for value in (details(test=True, test_note=TEST_DROP_OFF_NOTE), drop_off):
        assert "iron wash" not in repr(value) + str(value)
        assert "test=True" in repr(value)


def test_rejecting_and_undoing_keep_the_tick_and_the_note() -> None:
    drop_off = a_drop_off(test=True, test_note=TEST_DROP_OFF_NOTE)
    rejected = reject(drop_off, a_reason(), TEST_MESSAGE, STAFF, NOW)
    assert (rejected.test, rejected.test_note) == (True, TEST_DROP_OFF_NOTE)
    assert undo_rejection(rejected, NOW) == drop_off


def test_deleting_clears_the_note_and_keeps_the_tick() -> None:
    deleted = delete_drop_off(a_drop_off(test=True, test_note=TEST_DROP_OFF_NOTE), STAFF, NOW)
    assert (deleted.test, deleted.test_note) == (True, None)


# Correcting the tick and the note (#78)

LATER = NOW + timedelta(days=40)
NEW_NOTE = "A second made-up slip, one coat."
CHANGEABLE = [state for state in DropOffState if state is not DropOffState.DELETED]


@pytest.mark.parametrize("state", CHANGEABLE)
def test_every_state_but_deleted_takes_a_new_note_and_nothing_else_changes(state: DropOffState) -> None:
    drop_off = a_drop_off(state=state, test=True, test_note=TEST_DROP_OFF_NOTE)
    assert can_change_test(drop_off)
    changed = change_test(drop_off, test=True, note=f"  {NEW_NOTE}\r\n", by="alex", at=LATER)
    assert changed == replace(drop_off, test_note=NEW_NOTE, test_changed_by="alex", test_changed_at=LATER)
    values = [getattr(changed, name) for name in DropOff.__dataclass_fields__]
    assert TEST_DROP_OFF_NOTE not in values  # the replaced text is kept nowhere
    assert NEW_NOTE not in repr(changed)


@pytest.mark.parametrize("state", CHANGEABLE)
def test_ticking_and_unticking_in_every_state_but_deleted(state: DropOffState) -> None:
    drop_off = a_drop_off(state=state)
    ticked = change_test(drop_off, test=True, note="", by="alex", at=LATER)
    assert ticked == replace(drop_off, test=True, test_changed_by="alex", test_changed_at=LATER)
    noted = change_test(ticked, test=True, note=NEW_NOTE, by="alex", at=LATER)
    # Unticked, whatever note was sent is dropped unchecked, and the stored one goes.
    unticked = change_test(noted, test=False, note=TEST_EMAIL, by="kiln.lead", at=LATER)
    assert unticked == replace(drop_off, test_changed_by="kiln.lead", test_changed_at=LATER)


def test_a_deleted_drop_off_s_test_can_t_change() -> None:
    deleted = a_drop_off(12, DropOffState.DELETED, test=True)
    assert not can_change_test(deleted)
    with pytest.raises(errors.DropOffNotEditable) as caught:
        change_test(deleted, test=False, note="", by="alex", at=LATER)
    assert caught.value.message == "AC-12 was deleted: it can't be changed now."


@pytest.mark.parametrize(
    ("note", "key"), [r[1:] for r in TEST_NOTE_REFUSALS], ids=[r[0] for r in TEST_NOTE_REFUSALS]
)
def test_a_corrected_note_follows_the_form_s_rules(note: str, key: str) -> None:
    with pytest.raises(errors.InvalidDetails) as caught:
        change_test(a_drop_off(), test=True, note=note, by="alex", at=LATER)
    assert caught.value.errors == {"test_note": key}
    assert note not in repr(caught.value) + str(caught.value)


def test_a_change_that_changes_nothing_isn_t_stamped() -> None:
    a_test = a_drop_off(test=True, test_note=TEST_DROP_OFF_NOTE)
    assert change_test(a_test, test=True, note=f"{TEST_DROP_OFF_NOTE}\r\n", by="alex", at=LATER) is a_test
    other = a_drop_off()
    assert change_test(other, test=False, note=NEW_NOTE, by="alex", at=LATER) is other


def test_changing_a_test_needs_the_staff_username_and_an_aware_time() -> None:
    with pytest.raises(ValueError, match="staff username"):
        change_test(a_drop_off(), test=True, note="", by="", at=NOW)
    with pytest.raises(ValueError, match="aware"):
        change_test(a_drop_off(), test=True, note="", by="alex", at=NOW.replace(tzinfo=None))


# A new drop-off


def test_a_new_drop_off_is_waiting_at_version_0() -> None:
    checked = details(firing_type="glaze", glaze_type="commercial-glaze")
    drop_off = new_drop_off(AC1, checked, photo_refs(AC1, 3), NOW)
    assert drop_off == DropOff(
        id=AC1,
        contact=checked.contact,
        pieces=3,
        firing_type=ItemId("glaze"),
        glaze_type=ItemId("commercial-glaze"),
        photos=(PhotoRef(AC1, 1), PhotoRef(AC1, 2), PhotoRef(AC1, 3)),
        created_at=NOW,
        state=DropOffState.WAITING,
    )
    assert drop_off.version == 0


@pytest.mark.parametrize(
    "photos",
    [
        (),
        (*photo_refs(AC1, 6), PhotoRef(AC1, 6)),  # seven
        (PhotoRef(AC1, 2),),
        (PhotoRef(AC1, 1), PhotoRef(AC1, 1)),
        (PhotoRef(DropOffId(2), 1),),
    ],
)
def test_a_new_drop_off_needs_its_own_photos_indexed_from_1(photos: tuple[PhotoRef, ...]) -> None:
    with pytest.raises(ValueError, match="photos"):
        new_drop_off(AC1, details(), photos, NOW)


@pytest.mark.parametrize("index", [0, 7, True, cast(int, 2.0)])
def test_a_photo_index_is_from_1_to_6(index: int) -> None:
    with pytest.raises(ValueError, match="index"):
        PhotoRef(AC1, index)


def test_a_new_drop_off_needs_an_aware_time() -> None:
    with pytest.raises(ValueError, match="aware"):
        new_drop_off(AC1, details(), photo_refs(AC1), datetime(2026, 11, 13))  # noqa: DTZ001


# Rejection (#5)


def test_reject_a_waiting_drop_off() -> None:
    rejected = reject(a_drop_off(), a_reason(), "  " + TEST_MESSAGE + "\r\n", STAFF, NOW)
    assert rejected.state is DropOffState.REJECTED
    assert rejected.rejection is not None
    assert (rejected.rejection.reason, rejected.rejection.message, rejected.rejection.by) == (
        DRYING,
        TEST_MESSAGE,
        STAFF,
    )
    assert rejected.rejection.at == NOW


def test_reject_keeps_the_messages_lines_as_lf() -> None:
    rejected = reject(a_drop_off(), a_reason(), "First.\r\nSecond.\rThird.", STAFF, NOW)
    assert rejected.rejection is not None
    assert rejected.rejection.message == "First.\nSecond.\nThird."


def test_reject_removes_control_characters_but_keeps_lf_and_tab() -> None:
    typed = "\x00First.\x1b[2J\r\n\tSecond\x08.\x7f\x85"
    rejected = reject(a_drop_off(), a_reason(), typed, STAFF, NOW)
    assert rejected.rejection is not None
    assert rejected.rejection.message == "First.[2J\n\tSecond."


def test_reject_with_only_control_characters_has_no_message() -> None:
    rejected = reject(a_drop_off(), a_reason(), "\x00\x1b\x08", STAFF, NOW)
    assert rejected.rejection is not None
    assert rejected.rejection.message is None
    with pytest.raises(errors.MessageRequired) as caught:
        reject(a_drop_off(), a_reason(OTHER), "\x00\x1b", STAFF, NOW)
    assert "\x00" not in repr(caught.value)


@pytest.mark.parametrize("message", [None, "", "  \r\n "])
def test_reject_stores_an_empty_message_as_none(message: str | None) -> None:
    rejected = reject(a_drop_off(), a_reason(), message, STAFF, NOW)
    assert rejected.rejection is not None
    assert rejected.rejection.message is None


@pytest.mark.parametrize("message", [None, " "])
def test_reject_needs_a_message_for_other(message: str | None) -> None:
    with pytest.raises(errors.MessageRequired):
        reject(a_drop_off(), a_reason(OTHER), message, STAFF, NOW)
    assert reject(a_drop_off(), a_reason(OTHER), TEST_MESSAGE, STAFF, NOW).state is DropOffState.REJECTED


def test_reject_refuses_a_message_over_1000() -> None:
    assert MESSAGE_MAX == 1000
    accepted = reject(a_drop_off(), a_reason(), "m" * MESSAGE_MAX, STAFF, NOW)
    assert accepted.rejection is not None
    assert accepted.rejection.message == "m" * MESSAGE_MAX
    with pytest.raises(errors.MessageTooLong) as caught:
        reject(a_drop_off(), a_reason(), "m" * (MESSAGE_MAX + 1), STAFF, NOW)
    assert "mmmm" not in repr(caught.value)


@pytest.mark.parametrize(
    ("state", "said"),
    [
        (DropOffState.IN_LOAD, "in load"),
        (DropOffState.FIRED, "fired"),
        (DropOffState.REJECTED, "rejected"),
        (DropOffState.CLOSED, "closed"),
    ],
)
def test_reject_only_from_waiting(state: DropOffState, said: str) -> None:
    with pytest.raises(errors.NotWaiting) as caught:
        reject(a_drop_off(12, state), a_reason(), TEST_MESSAGE, STAFF, NOW)
    assert caught.value.message == f"AC-12 isn't waiting: it is {said}."
    assert_no_personal_detail(repr(caught.value))


def test_reject_refuses_a_retired_reason() -> None:
    reason = replace(a_reason(), status=ItemStatus.RETIRED)
    with pytest.raises(errors.ItemRetired, match="Needs more time to dry is retired"):
        reject(a_drop_off(), reason, None, STAFF, NOW)


def test_reject_needs_a_username_and_an_aware_time() -> None:
    with pytest.raises(ValueError, match="username"):
        reject(a_drop_off(), a_reason(), None, "", NOW)
    with pytest.raises(ValueError, match="aware"):
        reject(a_drop_off(), a_reason(), None, STAFF, datetime(2026, 11, 13))  # noqa: DTZ001


# Undo the same Austin day (#5)


def austin(hour: int, minute: int, day: int = 13) -> datetime:
    return datetime(2026, 11, day, hour, minute, tzinfo=STUDIO_TZ)


def test_undo_on_the_same_austin_day() -> None:
    rejected = reject(a_drop_off(), a_reason(), None, STAFF, austin(0, 5))
    undone = undo_rejection(rejected, austin(23, 55))
    assert undone.state is DropOffState.WAITING
    assert undone.rejection is None
    assert undone == a_drop_off()


def test_undo_refused_the_next_austin_day() -> None:
    at = austin(23, 30)
    later = austin(0, 10, day=14)
    # Both fall on the same UTC day, 14 November: the studio's day is what counts.
    assert at.astimezone(UTC).date() == later.astimezone(UTC).date()
    rejected = reject(a_drop_off(12), a_reason(), None, STAFF, at)
    with pytest.raises(errors.UndoTooLate, match="AC-12 was rejected on an earlier day"):
        undo_rejection(rejected, later)


def test_undo_counts_austin_days_even_when_utc_changes_date() -> None:
    # 17:30 and 19:30 in Austin fall on either side of UTC midnight in November.
    rejected = reject(a_drop_off(), a_reason(), None, STAFF, austin(17, 30))
    assert undo_rejection(rejected, austin(19, 30)).state is DropOffState.WAITING
    assert austin(17, 30).astimezone(UTC).date() != austin(19, 30).astimezone(UTC).date()


@pytest.mark.parametrize(
    "state", [DropOffState.WAITING, DropOffState.IN_LOAD, DropOffState.FIRED, DropOffState.CLOSED]
)
def test_undo_only_from_rejected(state: DropOffState) -> None:
    with pytest.raises(errors.NotRejected, match="AC-12 isn't rejected"):
        undo_rejection(a_drop_off(12, state), NOW)


def test_undo_needs_an_aware_time() -> None:
    with pytest.raises(ValueError, match="aware"):
        undo_rejection(a_drop_off(state=DropOffState.REJECTED), NOW.replace(tzinfo=None))


def test_a_rejection_after_an_undo_is_a_new_rejection() -> None:
    first = reject(a_drop_off(), a_reason(), None, STAFF, NOW)
    again = reject(
        undo_rejection(first, NOW + timedelta(minutes=1)), a_reason(), None, STAFF, NOW + timedelta(2)
    )
    assert again.rejection is not None
    assert again.rejection.at == NOW + timedelta(2)


@pytest.mark.parametrize("state", list(DropOffState))
def test_only_a_waiting_drop_off_can_be_rejected(state: DropOffState) -> None:
    from asmbly_ceramics.domain.dropoff import can_be_rejected
    from tests.domain.builders import a_drop_off

    assert can_be_rejected(a_drop_off(state=state)) is (state is DropOffState.WAITING)


# delete_drop_off


def test_delete_a_waiting_drop_off_erases_its_details_and_photo_refs() -> None:
    later = NOW + timedelta(minutes=5)
    deleted = delete_drop_off(a_drop_off(1), "alex", later)
    assert (deleted.state, deleted.contact, deleted.photos) == (DropOffState.DELETED, None, ())
    assert (deleted.deleted_by, deleted.deleted_at) == ("alex", later)
    assert (deleted.pieces, deleted.firing_type) == (3, ItemId("bisque"))  # what isn't personal stays
    assert TEST_NAME not in repr(deleted)


@pytest.mark.parametrize(
    "state",
    [
        DropOffState.IN_LOAD,
        DropOffState.FIRED,
        DropOffState.REJECTED,
        DropOffState.CLOSED,
        DropOffState.DELETED,
    ],
)
def test_only_a_waiting_drop_off_can_be_deleted(state: DropOffState) -> None:
    drop_off = a_drop_off(1, state)
    with pytest.raises(errors.DropOffNotDeletable) as caught:
        delete_drop_off(drop_off, "alex", NOW)
    assert caught.value.message == f"AC-1 is {state.label}: only a waiting drop-off can be deleted."
    assert TEST_NAME not in caught.value.message


@pytest.mark.parametrize("state", list(DropOffState))
def test_can_be_deleted_agrees_with_require_deletable(state: DropOffState) -> None:
    drop_off = a_drop_off(1, state)
    try:
        require_deletable(drop_off)
    except errors.DropOffNotDeletable:
        assert not can_be_deleted(drop_off)
    else:
        assert can_be_deleted(drop_off)


def test_delete_drop_off_needs_the_staff_username_and_an_aware_time() -> None:
    with pytest.raises(ValueError, match="staff username"):
        delete_drop_off(a_drop_off(1), "", NOW)
    with pytest.raises(ValueError, match="aware"):
        delete_drop_off(a_drop_off(1), "alex", NOW.replace(tzinfo=None))


def test_normalized_recipient_lowercases_and_strips() -> None:
    assert normalized_recipient("  " + an_address("Made.Up", "Example.ORG") + "\n") == an_address("made.up")


def test_normalized_recipient_drops_a_plus_tag() -> None:
    assert normalized_recipient(an_address("made.up+pots")) == an_address("made.up")
    assert normalized_recipient(an_address("made.up+pots+more")) == an_address("made.up")


def test_normalized_recipient_keeps_a_local_part_that_starts_with_plus() -> None:
    assert normalized_recipient(an_address("+pots")) == an_address("+pots")


def test_normalized_recipient_folds_gmail_dots_and_googlemail() -> None:
    one = an_address("abcd", "gmail.com")  # under six characters: not a real mailbox there
    assert normalized_recipient(an_address("Ab.Cd", "gmail.com")) == one
    assert normalized_recipient(an_address("a.b.c.d+kiln", "GMAIL.com")) == one
    assert normalized_recipient(an_address("ab.cd", "googlemail.com")) == one


def test_normalized_recipient_keeps_dots_elsewhere() -> None:
    assert normalized_recipient(an_address("made.up")) == an_address("made.up")
    for domain in ("gmail.example.org", "googlemail.example.org", "mail.example.org"):
        # Gmail's first label under another parent isn't Gmail.
        assert normalized_recipient(an_address("ab.cd", domain)) == an_address("ab.cd", domain)


@pytest.mark.parametrize("typed", ["", "made-up", an_address("made up"), an_address("a", "b") + "@c.org"])
def test_normalized_recipient_refuses_an_invalid_address(typed: str) -> None:
    with pytest.raises(ValueError, match=r"^not a valid email address$"):  # never the address
        normalized_recipient(typed)
