"""The records table's key design and the item <-> entity conversions.

One table, string keys `PK` and `SK`, two global secondary indexes:

| Item | `PK` | `SK` | `GSI1PK` / `GSI1SK` | `GSI2PK` / `GSI2SK` | `ttl` |
| --- | --- | --- | --- | --- | --- |
| Drop-off | `DROPOFF#AC-12` | `META` | `DROPOFF#<state>` / `<created_at>#AC-12` | | |
| Load | `LOAD#L-4` | `META` | `LOAD#<status>` / `<date>#L-4` | | |
| Studio | `STUDIO` | `CURRENT` | | | |
| Settings history | `STUDIO` | `HISTORY#<at>#<16 hex>` | | | |
| Load history | `LOAD#L-4` | `EVENT#<at>#<16 hex>` | | | |
| Firing note | `LOAD#L-4` | `NOTE#N-12` | `NOTE` (removed: `NOTE#removed`) / `<written_at>#N-12` | | |
| Email (outbox) | `EMAIL#AC-12` | `<kind>[#<occasion>]` | | `EMAIL#<status>` / `<created>#AC-12#<kind>` | |
| ID counters | `COUNTER#dropoff`, `COUNTER#load`, `COUNTER#note` | `META` | | | |
| Rate-limit hits | `RATE#<keyed hash>`, `RATE#received-emails` | `META` | | | a day after the window |
| Submission | `SUBMISSION#<keyed hash>` | `META` | | | `expires_at` |

Every item has a top-level `type` string; a drop-off, a load, an email, the studio and
a note also have a `version` number. Times are UTC with
fixed microseconds and a `Z` (`2026-11-13T18:30:00.000000Z`), so they sort as strings;
a load's date is `YYYY-MM-DD`. A drop-off's personal details are their own top-level
attributes (`contact_name`, `contact_email`, `contact_phone`, `rejection_message`), and an
item is always written whole, so a closed drop-off's item holds none of them (#7). Its
`test` is stored only when true, and `test_note`, which the close keeps (decision 0011),
only with a note; an item written before #77 has neither and reads as not a test.
`test_changed_by` and `test_changed_at` are stored once staff correct either (#78), and
the text they replaced is in no attribute. A submission has the same `test`, never the
note. An email's `type` and `status` are top-level strings, for phase 7's stream filter.

A load's firing record (#42) is a `record` map of the fields that are set, left out when
none is; a cone reading is a number or the string `none`, the cost a number of cents. The
program's cone is also a top-level `program_cone`, so an item's use can be found by a
filter as a kiln's is. `test` is stored only when true. An item written before #42 reads
with the defaults: not a test, no firing stamps, an empty record.

The studio item holds each list as a list of maps. A firing type's map has a
`default_program` map, a kiln's a `counts` map and a clay body's an `approval` string
(#79) only when set; a clay body without one reads "Not set". A studio stored before
#42 and #17 has no `cones` or `clay_bodies` and reads with the starting lists. A studio
stored before #30 has no `received_emails_per_day` and reads 300.

A load's partition holds its `META` item, its history (`EVENT#`) and its notes
(`NOTE#`); a query of the partition names the prefix it wants in its key condition, so
the others aren't read. A note's tags are lists of item IDs (an empty list is stored as
one), its ruling is left out when it has none, and a removed note moves to the
`NOTE#removed` index partition, so a search's range read never meets it.

Lists sort in Python after a query, so an ID's number needs no padding in a sort key.
"""

import logging
import re
import secrets
from collections.abc import Mapping
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any, TypeGuard

from boto3.dynamodb.types import TypeDeserializer, TypeSerializer

from asmbly_ceramics.domain.dropoff import Contact, DropOff, DropOffState, Rejection
from asmbly_ceramics.domain.email import Email, EmailKind, EmailStatus, is_email_occasion
from asmbly_ceramics.domain.firing import EMPTY_RECORD, NO_CONE, ConeReading, FiringRecord, Program, Speed
from asmbly_ceramics.domain.history import LoadEvent
from asmbly_ceramics.domain.ids import DropOffId, ItemId, LoadId, NoteId
from asmbly_ceramics.domain.load import Load, LoadStatus
from asmbly_ceramics.domain.notes import FiringNote, Ruling
from asmbly_ceramics.domain.photos import PhotoRef
from asmbly_ceramics.domain.studio import (
    STARTING_CLAY_BODIES,
    STARTING_CONES,
    STARTING_RECEIVED_EMAILS_PER_DAY,
    Approval,
    CatalogItem,
    ItemStatus,
    KilnCounts,
    SettingChange,
    Studio,
)
from asmbly_ceramics.ports.records import Item, Submission
from asmbly_ceramics.use_cases.log import log_event

AttributeMap = dict[str, Any]  # a low-level item: attribute name -> {"S": ...}, {"N": ...}

DROP_OFF = "drop_off"
LOAD = "load"
STUDIO = "studio"
HISTORY = "history"
LOAD_EVENT = "load_event"
NOTE = "note"
EMAIL = "email"
COUNTER = "counter"
RATE = "rate"
SUBMISSION = "submission"

META = "META"
STUDIO_PK = "STUDIO"
STUDIO_SK = "CURRENT"
HISTORY_PREFIX = "HISTORY#"
EVENT_PREFIX = "EVENT#"
NOTE_PREFIX = "NOTE#"
NOTE_PARTITION = "NOTE"  # GSI1PK of every note that isn't removed
REMOVED_NOTE_PARTITION = "NOTE#removed"
GSI1 = "GSI1"
GSI2 = "GSI2"

_TIME_FORMAT = "%Y-%m-%dT%H:%M:%S.%fZ"
_TIME = r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{6}Z"
HISTORY_SUFFIX_HEX = 16
# A history cursor: a history item's sort key without `HISTORY#`.
_HISTORY_CURSOR = re.compile(rf"({_TIME})#[0-9a-f]{{{HISTORY_SUFFIX_HEX}}}", flags=re.ASCII)

_serializer = TypeSerializer()
_deserializer = TypeDeserializer()


def iso(at: datetime) -> str:
    """An aware time as the table stores it: UTC, fixed microseconds, `Z`."""
    if at.utcoffset() is None:
        raise ValueError("a stored time is aware")
    return at.astimezone(UTC).strftime(_TIME_FORMAT)


def parse_iso(text: str) -> datetime:
    return datetime.strptime(text, _TIME_FORMAT).replace(tzinfo=UTC)


def is_history_cursor(text: object) -> bool:
    return isinstance(text, str) and _HISTORY_CURSOR.fullmatch(text) is not None


# Keys ---------------------------------------------------------------------------------


def key(pk: str, sk: str) -> AttributeMap:
    return {"PK": {"S": pk}, "SK": {"S": sk}}


def drop_off_key(id: DropOffId) -> AttributeMap:
    return key(f"DROPOFF#{id}", META)


def load_pk(id: LoadId) -> str:
    return f"LOAD#{id}"


def load_key(id: LoadId) -> AttributeMap:
    return key(load_pk(id), META)


def note_key(load_id: LoadId, note_id: NoteId) -> AttributeMap:
    return key(load_pk(load_id), f"{NOTE_PREFIX}{note_id}")


def studio_key() -> AttributeMap:
    return key(STUDIO_PK, STUDIO_SK)


def email_pk(drop_off_id: DropOffId) -> str:
    return f"EMAIL#{drop_off_id}"


def email_key(drop_off_id: DropOffId, kind: EmailKind, occasion: str = "") -> AttributeMap:
    return key(email_pk(drop_off_id), f"{kind}#{occasion}" if occasion else str(kind))


def parse_email_key(stored_key: Mapping[str, Any]) -> tuple[DropOffId, EmailKind, str]:
    """`email_key`'s inverse: the (`drop_off_id`, `kind`, `occasion`) an outbox item's
    low-level `PK`/`SK` name, as a stream record's `dynamodb.Keys` holds them (phase 7's
    mailer passes them to `SendPendingEmail`). `ValueError` for any key `email_key`
    doesn't make, so a stray record never reaches the use case. The error never quotes
    the key."""
    try:
        pk = stored_key["PK"]["S"]
        sk = stored_key["SK"]["S"]
    except KeyError, TypeError:
        raise ValueError("not a records key") from None
    if not isinstance(pk, str) or not isinstance(sk, str) or not pk.startswith("EMAIL#"):
        raise ValueError("not an email key")
    kind_text, _, occasion = sk.partition("#")
    try:
        drop_off_id = DropOffId.parse(pk.removeprefix("EMAIL#"))
        kind = EmailKind(kind_text)
    except ValueError:
        raise ValueError("not an email key") from None
    if not is_email_occasion(kind, occasion):
        raise ValueError("not an email key")
    if email_key(drop_off_id, kind, occasion) != key(pk, sk):
        raise ValueError("not an email key")
    return drop_off_id, kind, occasion


def submission_key(token_hash: str) -> AttributeMap:
    return key(f"SUBMISSION#{token_hash}", META)


def counter_key(which: str) -> AttributeMap:
    return key(f"COUNTER#{which}", META)


def rate_key(hashed: str) -> AttributeMap:
    return key(f"RATE#{hashed}", META)


def drop_off_partition(state: DropOffState) -> str:
    return f"DROPOFF#{state}"


def load_partition(status: LoadStatus) -> str:
    return f"LOAD#{status}"


def email_partition(status: EmailStatus) -> str:
    return f"EMAIL#{status}"


def new_history_sk(at: datetime) -> str:
    """A settings change's sort key: its time and a random suffix, so two changes at one
    instant both land and keep a fixed order."""
    return f"{HISTORY_PREFIX}{iso(at)}#{secrets.token_hex(HISTORY_SUFFIX_HEX // 2)}"


def new_event_sk(at: datetime) -> str:
    """A load event's sort key: as a settings change's, under `EVENT#`."""
    return f"{EVENT_PREFIX}{iso(at)}#{secrets.token_hex(HISTORY_SUFFIX_HEX // 2)}"


def item_key(item: Item) -> AttributeMap:
    """The key an entity is stored under. A `SettingChange` or a `LoadEvent` gets a new
    random one each call: call once per change."""
    match item:
        case DropOff():
            return drop_off_key(item.id)
        case Load():
            return load_key(item.id)
        case Studio():
            return studio_key()
        case Email():
            return email_key(item.drop_off_id, item.kind, item.occasion)
        case Submission():
            return submission_key(item.token_hash)
        case SettingChange():
            return key(STUDIO_PK, new_history_sk(item.at))
        case LoadEvent():
            return key(load_pk(item.load_id), new_event_sk(item.at))
        case FiringNote():
            return note_key(item.load_id, item.id)


# Entity -> item -----------------------------------------------------------------------


def to_item(entity: Item, stored_key: AttributeMap, version: int | None) -> AttributeMap:
    """The whole item for `entity`, under `stored_key`, at `version` (`None` for an item
    that has none: a settings change, a load event, a submission). `None` attributes are left out,
    never stored as nulls."""
    attributes: dict[str, object] = {"version": version, **_attributes(entity)}
    item = dict(stored_key)
    item.update(
        {name: _serializer.serialize(value) for name, value in attributes.items() if value is not None}
    )
    return item


def _attributes(entity: Item) -> dict[str, object]:
    match entity:
        case DropOff():
            return _drop_off(entity)
        case Load():
            return {
                "type": LOAD,
                "GSI1PK": load_partition(entity.status),
                "GSI1SK": f"{entity.date.isoformat()}#{entity.id}",
                "id": str(entity.id),
                "kiln": entity.kiln,
                "firing_type": entity.firing_type,
                "date": entity.date.isoformat(),
                "status": entity.status.value,
                "members": [str(member) for member in entity.members],
                "started_by": entity.started_by,
                "started_at": iso(entity.started_at),
                "fired_at": _iso_or_none(entity.fired_at),
                "deleted_by": entity.deleted_by,
                "deleted_at": _iso_or_none(entity.deleted_at),
                "test": True if entity.test else None,
                "firing_started_by": entity.firing_started_by,
                "firing_started_at": _iso_or_none(entity.firing_started_at),
                "fired_by": entity.fired_by,
                "record": _record(entity.record),
                "program_cone": entity.record.program.cone,
            }
        case Studio():
            return {
                "type": STUDIO,
                "sending_address": entity.sending_address,
                "pickup_window_days": entity.pickup_window_days,
                "pickup_hours_text": entity.pickup_hours_text,
                "kilns": [_catalog_item(i) for i in entity.kilns],
                "firing_types": [_catalog_item(i) for i in entity.firing_types],
                "glaze_types": [_catalog_item(i) for i in entity.glaze_types],
                "reasons": [_catalog_item(i) for i in entity.reasons],
                "cones": [_catalog_item(i) for i in entity.cones],
                "clay_bodies": [_catalog_item(i) for i in entity.clay_bodies],
                "received_emails_per_day": entity.received_emails_per_day,
            }
        case SettingChange():
            return {"type": HISTORY, "at": iso(entity.at), "by": entity.by, "what": entity.what}
        case LoadEvent():
            return {
                "type": LOAD_EVENT,
                "load_id": str(entity.load_id),
                "at": iso(entity.at),
                "by": entity.by,
                "what": entity.what,
            }
        case FiringNote():
            return _note(entity)
        case Email():
            return {
                "type": EMAIL,
                "GSI2PK": email_partition(entity.status),
                "GSI2SK": f"{iso(entity.created_at)}#{entity.drop_off_id}#{entity.kind}",
                "drop_off_id": str(entity.drop_off_id),
                "kind": entity.kind.value,
                "occasion": entity.occasion,
                "status": entity.status.value,
                "created_at": iso(entity.created_at),
                "attempts": entity.attempts,
                "claimed_at": _iso_or_none(entity.claimed_at),
                "sent_at": _iso_or_none(entity.sent_at),
                "error_code": entity.error_code,
                "pickup_window_days": entity.pickup_window_days,
                "retried_at": _iso_or_none(entity.retried_at),
            }
        case Submission():
            return {
                "type": SUBMISSION,
                "drop_off_id": str(entity.drop_off_id),
                "pieces": entity.pieces,
                "firing_type": entity.firing_type,
                "glaze_type": entity.glaze_type,
                "test": True if entity.test else None,
                "created_at": iso(entity.created_at),
                "expires_at": iso(entity.expires_at),
                # DynamoDB deletes it some time after this (typically within days), so a
                # reader checks `expires_at` itself (`use_cases.received.is_live`).
                "ttl": int(entity.expires_at.timestamp()),
            }


def _drop_off(d: DropOff) -> dict[str, object]:
    attributes: dict[str, object] = {
        "type": DROP_OFF,
        "GSI1PK": drop_off_partition(d.state),
        "GSI1SK": f"{iso(d.created_at)}#{d.id}",
        "id": str(d.id),
        "pieces": d.pieces,
        "firing_type": d.firing_type,
        "glaze_type": d.glaze_type,
        "photos": [ref.index for ref in d.photos],
        "created_at": iso(d.created_at),
        "state": d.state.value,
        "load_id": None if d.load_id is None else str(d.load_id),
        "fired_at": _iso_or_none(d.fired_at),
        "closed_at": _iso_or_none(d.closed_at),
        "deleted_by": d.deleted_by,
        "deleted_at": _iso_or_none(d.deleted_at),
        "test": True if d.test else None,
        "test_note": d.test_note,
        "test_changed_by": d.test_changed_by,
        "test_changed_at": _iso_or_none(d.test_changed_at),
    }
    if any(ref.drop_off_id != d.id for ref in d.photos):
        raise ValueError(f"{d.id}'s photos must be its own")
    if d.contact is not None:
        attributes |= {
            "contact_name": d.contact.name,
            "contact_email": d.contact.email,
            "contact_phone": d.contact.phone,
        }
    if d.rejection is not None:
        attributes |= {
            "rejection_reason": d.rejection.reason,
            "rejection_message": d.rejection.message,
            "rejection_by": d.rejection.by,
            "rejection_at": iso(d.rejection.at),
        }
    return attributes


def _note(note: FiringNote) -> dict[str, object]:
    return {
        "type": NOTE,
        "GSI1PK": REMOVED_NOTE_PARTITION if note.removed else NOTE_PARTITION,
        "GSI1SK": f"{iso(note.written_at)}#{note.id}",
        "id": str(note.id),
        "load_id": str(note.load_id),
        "kiln": note.kiln,
        "text": note.text,
        "glaze_types": [str(tag) for tag in note.glaze_types],
        "clay_bodies": [str(tag) for tag in note.clay_bodies],
        "ruling": None if note.ruling is None else note.ruling.value,
        "written_by": note.written_by,
        "written_at": iso(note.written_at),
        "edited_by": note.edited_by,
        "edited_at": _iso_or_none(note.edited_at),
        "removed_by": note.removed_by,
        "removed_at": _iso_or_none(note.removed_at),
    }


_RECORD_NUMBERS = (
    "percent_full",
    "firing_number",
    "all_time_number",
    "firing_minutes",
    "max_temp_f",
    "board_temp_f",
    "cost_cents",
)
_PROGRAM_NUMBERS = ("preheat_hours", "hold_minutes")
_CONE_READINGS = ("cone_top", "cone_center", "cone_bottom")
# The keys `record` and its `program` map hold: a test checks they name every field of
# `FiringRecord` and `Program`, so a field added there is stored and read here too.
_RECORD_KEYS = frozenset({*_RECORD_NUMBERS, *_CONE_READINGS, "program"})
_PROGRAM_KEYS = frozenset({*_PROGRAM_NUMBERS, "cone", "speed"})


def _record(record: FiringRecord) -> dict[str, object] | None:
    """The record's set fields, or None (no attribute) for an empty record."""
    stored: dict[str, object] = {name: getattr(record, name) for name in _RECORD_NUMBERS}
    stored |= {name: _stored_reading(getattr(record, name)) for name in _CONE_READINGS}
    stored["program"] = _program(record.program)
    return {name: value for name, value in stored.items() if value is not None} or None


def _program(program: Program) -> dict[str, object] | None:
    """The program's set fields, or None for an empty program."""
    program_map = {
        "preheat_hours": program.preheat_hours,
        "cone": program.cone,
        "speed": None if program.speed is None else program.speed.value,
        "hold_minutes": program.hold_minutes,
    }
    return {name: value for name, value in program_map.items() if value is not None} or None


def _stored_reading(reading: ConeReading | None) -> object:
    return reading.value if reading is NO_CONE else reading


def _catalog_item(item: CatalogItem) -> dict[str, object]:
    """A list item's map. `default_program` (a firing type's), `counts` (a kiln's) and
    `approval` (a clay body's) are there only when set: DynamoDB's serializer would store
    a None inside a map as a null."""
    stored: dict[str, object] = {
        "id": item.id,
        "name": item.name,
        "status": item.status.value,
        "needs_glaze_type": item.needs_glaze_type,
        "needs_message": item.needs_message,
    }
    if item.default_program is not None:
        stored["default_program"] = _program(item.default_program) or {}
    if item.counts is not None:
        stored["counts"] = {
            "since_elements": item.counts.since_elements,
            "all_time": item.counts.all_time,
            "as_of": iso(item.counts.as_of),
        }
    if item.approval is not None:
        stored["approval"] = item.approval.value
    return stored


def _iso_or_none(at: datetime | None) -> str | None:
    return None if at is None else iso(at)


# Item -> entity -----------------------------------------------------------------------


def item_type(item: Mapping[str, Any]) -> str | None:
    value = item.get("type", {}).get("S")
    return value if isinstance(value, str) else None


def from_item(item: Mapping[str, Any]) -> Item:
    """The entity an item holds, at its stored version. `ValueError` for an item of no
    entity type (a counter, a rate-limit item) or one that doesn't parse."""
    values = {name: _plain(_deserializer.deserialize(value)) for name, value in item.items()}
    match values.get("type"):
        case "drop_off":
            return _to_drop_off(values)
        case "load":
            return Load(
                id=LoadId.parse(values["id"]),
                kiln=ItemId(values["kiln"]),
                firing_type=ItemId(values["firing_type"]),
                date=date.fromisoformat(values["date"]),
                status=LoadStatus(values["status"]),
                members=tuple(DropOffId.parse(m) for m in values["members"]),
                started_by=values["started_by"],
                started_at=parse_iso(values["started_at"]),
                fired_at=_time_or_none(values.get("fired_at")),
                deleted_by=values.get("deleted_by"),
                deleted_at=_time_or_none(values.get("deleted_at")),
                test=values.get("test", False) is True,
                firing_started_by=values.get("firing_started_by"),
                firing_started_at=_time_or_none(values.get("firing_started_at")),
                fired_by=values.get("fired_by"),
                record=_to_record(values["id"], values.get("record")),
                version=values["version"],
            )
        case "studio":
            return Studio(
                sending_address=values["sending_address"],
                pickup_window_days=values["pickup_window_days"],
                pickup_hours_text=values["pickup_hours_text"],
                kilns=_catalog(values["kilns"]),
                firing_types=_catalog(values["firing_types"]),
                glaze_types=_catalog(values["glaze_types"]),
                reasons=_catalog(values["reasons"]),
                # A studio stored before #42 and #17 has neither list: the starting ones.
                cones=_catalog(values["cones"]) if "cones" in values else STARTING_CONES,
                clay_bodies=(
                    _catalog(values["clay_bodies"]) if "clay_bodies" in values else STARTING_CLAY_BODIES
                ),
                # A studio stored before #30 has no cap: the starting one.
                received_emails_per_day=values.get(
                    "received_emails_per_day", STARTING_RECEIVED_EMAILS_PER_DAY
                ),
                version=values["version"],
            )
        case "history":
            return SettingChange(at=parse_iso(values["at"]), by=values["by"], what=values["what"])
        case "load_event":
            return LoadEvent(
                load_id=LoadId.parse(values["load_id"]),
                at=parse_iso(values["at"]),
                by=values["by"],
                what=values["what"],
            )
        case "note":
            return _to_note(values)
        case "email":
            return Email(
                drop_off_id=DropOffId.parse(values["drop_off_id"]),
                kind=EmailKind(values["kind"]),
                occasion=values["occasion"],
                status=EmailStatus(values["status"]),
                created_at=parse_iso(values["created_at"]),
                attempts=values["attempts"],
                claimed_at=_time_or_none(values.get("claimed_at")),
                sent_at=_time_or_none(values.get("sent_at")),
                error_code=values.get("error_code"),
                pickup_window_days=values.get("pickup_window_days"),
                retried_at=_time_or_none(values.get("retried_at")),
                version=values["version"],
            )
        case "submission":
            return Submission(
                token_hash=values["PK"].removeprefix("SUBMISSION#"),
                drop_off_id=DropOffId.parse(values["drop_off_id"]),
                pieces=values["pieces"],
                firing_type=values["firing_type"],
                glaze_type=values.get("glaze_type"),
                created_at=parse_iso(values["created_at"]),
                expires_at=parse_iso(values["expires_at"]),
                test=values.get("test", False) is True,
            )
        case _:
            raise ValueError("not an entity's item")


def _to_drop_off(values: dict[str, Any]) -> DropOff:
    id = DropOffId.parse(values["id"])
    contact = None
    if "contact_name" in values:
        contact = Contact(
            name=values["contact_name"], email=values["contact_email"], phone=values["contact_phone"]
        )
    rejection = None
    if "rejection_reason" in values:
        rejection = Rejection(
            reason=ItemId(values["rejection_reason"]),
            message=values.get("rejection_message"),
            by=values["rejection_by"],
            at=parse_iso(values["rejection_at"]),
        )
    load_id = values.get("load_id")
    glaze_type = values.get("glaze_type")
    test = values.get("test", False) is True
    return DropOff(
        id=id,
        contact=contact,
        pieces=values["pieces"],
        firing_type=ItemId(values["firing_type"]),
        glaze_type=None if glaze_type is None else ItemId(glaze_type),
        photos=tuple(PhotoRef(id, index) for index in values["photos"]),
        created_at=parse_iso(values["created_at"]),
        state=DropOffState(values["state"]),
        load_id=None if load_id is None else LoadId.parse(load_id),
        rejection=rejection,
        fired_at=_time_or_none(values.get("fired_at")),
        closed_at=_time_or_none(values.get("closed_at")),
        deleted_by=values.get("deleted_by"),
        deleted_at=_time_or_none(values.get("deleted_at")),
        test=test,
        test_note=values.get("test_note") if test else None,
        test_changed_by=values.get("test_changed_by"),
        test_changed_at=_time_or_none(values.get("test_changed_at")),
        version=values["version"],
    )


def _to_note(values: dict[str, Any]) -> FiringNote:
    ruling = values.get("ruling")
    return FiringNote(
        id=NoteId.parse(values["id"]),
        load_id=LoadId.parse(values["load_id"]),
        kiln=ItemId(values["kiln"]),
        text=values["text"],
        glaze_types=tuple(ItemId(tag) for tag in values["glaze_types"]),
        clay_bodies=tuple(ItemId(tag) for tag in values["clay_bodies"]),
        ruling=None if ruling is None else Ruling(ruling),
        written_by=values["written_by"],
        written_at=parse_iso(values["written_at"]),
        edited_by=values.get("edited_by"),
        edited_at=_time_or_none(values.get("edited_at")),
        removed_by=values.get("removed_by"),
        removed_at=_time_or_none(values.get("removed_at")),
        version=values["version"],
    )


def _to_record(load_id: str, stored: object) -> FiringRecord:
    """A load's `record` map as a `FiringRecord`. A value of the wrong type is a
    `ValueError` naming the load only, never the value. An unknown key is ignored, so a
    key a later version adds doesn't make the load, and every list holding it, unreadable."""
    if stored is None:
        return EMPTY_RECORD
    refused = ValueError(f"load {load_id}'s firing record doesn't parse")
    if not isinstance(stored, dict):
        raise refused
    numbers = {name: stored.get(name) for name in _RECORD_NUMBERS}
    if not all(_is_number(value) for value in numbers.values()):
        raise refused
    program = _to_program(stored.get("program", {}), refused)
    readings = {name: stored.get(name) for name in _CONE_READINGS}
    if not all(_is_number(value) or value == NO_CONE.value for value in readings.values()):
        raise refused
    return FiringRecord(
        **numbers,
        program=program,
        cone_top=_reading(readings["cone_top"]),
        cone_center=_reading(readings["cone_center"]),
        cone_bottom=_reading(readings["cone_bottom"]),
    )


def _to_program(stored: object, refused: ValueError) -> Program:
    """A stored `program` map as a `Program`, or `refused` for a value of the wrong type."""
    if not isinstance(stored, dict):
        raise refused
    numbers = {name: stored.get(name) for name in _PROGRAM_NUMBERS}
    if not all(_is_number(value) for value in numbers.values()):
        raise refused
    cone, speed = stored.get("cone"), stored.get("speed")
    if not (cone is None or isinstance(cone, str)) or not (
        speed is None or (isinstance(speed, str) and speed in {s.value for s in Speed})
    ):
        raise refused
    return Program(
        **numbers,
        cone=None if cone is None else ItemId(cone),
        speed=None if speed is None else Speed(speed),
    )


def _reading(value: object) -> ConeReading | None:
    """A checked cone reading: `none`, a whole number or None."""
    if value == NO_CONE.value:
        return NO_CONE
    return value if isinstance(value, int) else None


def _is_count(value: object) -> TypeGuard[int]:
    """A whole number; a boolean isn't one."""
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: object) -> bool:
    """None (not recorded) or a whole number; a boolean isn't one."""
    return value is None or (isinstance(value, int) and not isinstance(value, bool))


def _catalog(items: list[dict[str, Any]]) -> tuple[CatalogItem, ...]:
    return tuple(_to_catalog_item(i) for i in items)


def _to_catalog_item(i: dict[str, Any]) -> CatalogItem:
    """A list item's map; one stored before #42 has no `default_program` or `counts`,
    and one stored before #79 no `approval`."""
    refused = ValueError(f"the studio's item {i['id']} doesn't parse")
    stored_program = i.get("default_program")
    return CatalogItem(
        id=ItemId(i["id"]),
        name=i["name"],
        status=ItemStatus(i["status"]),
        needs_glaze_type=i["needs_glaze_type"],
        needs_message=i["needs_message"],
        default_program=_default_program(i["id"], stored_program, refused),
        counts=_kiln_counts(i["id"], i.get("counts")),
        approval=_approval(i["id"], i.get("approval")),
    )


def _approval(item_id: str, stored: object) -> Approval | None:
    """A clay body's stored status, or None when none is stored. One this code doesn't
    know is logged as `unexpected_item` by the clay body's ID and read as None ("Not
    set"), like a bad default program, so it costs that status, not the whole studio."""
    if stored is None:
        return None
    try:
        if not isinstance(stored, str):
            raise ValueError("the status isn't a string")
        return Approval(stored)
    except ValueError:
        log_event("unexpected_item", level=logging.ERROR, error_code="UnexpectedItem", item=item_id)
        return None


def _kiln_counts(item_id: str, stored: object) -> KilnCounts | None:
    """A kiln's stored firing counts, or None when none are stored. Counts that don't
    parse (not a map, a count that isn't a whole number, a missing or malformed `as_of`)
    are logged as `unexpected_item` by the kiln's ID and read as None, like a bad default
    program, so they cost that kiln's counts, not the whole studio: staff set them again
    in the console."""
    if stored is None:
        return None
    try:
        if not isinstance(stored, dict):
            raise ValueError("the counts aren't a map")
        since, total, as_of = stored.get("since_elements"), stored.get("all_time"), stored.get("as_of")
        if not (_is_count(since) and _is_count(total) and isinstance(as_of, str)):
            raise ValueError("the counts don't parse")
        return KilnCounts(since_elements=since, all_time=total, as_of=parse_iso(as_of))
    except ValueError:
        log_event("unexpected_item", level=logging.ERROR, error_code="UnexpectedItem", item=item_id)
        return None


def _default_program(item_id: str, stored: object, refused: ValueError) -> Program | None:
    """A firing type's stored default program, or None when none is stored. One that
    doesn't parse (an unknown speed, a number of the wrong type) is logged as
    `unexpected_item` by the firing type's ID and read as None, so it costs that
    program, not the whole studio: staff set it again in the console."""
    if stored is None:
        return None
    try:
        return _to_program(stored, refused)
    except ValueError:
        log_event("unexpected_item", level=logging.ERROR, error_code="UnexpectedItem", item=item_id)
        return None


def _time_or_none(text: str | None) -> datetime | None:
    return None if text is None else parse_iso(text)


def _plain(value: Any) -> Any:
    """A deserialized value with DynamoDB's `Decimal`s as `int`s, inside lists and maps."""
    if isinstance(value, Decimal):
        if value != value.to_integral_value():
            raise ValueError("the table holds whole numbers only")
        return int(value)
    if isinstance(value, list):
        return [_plain(v) for v in value]
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    return value
