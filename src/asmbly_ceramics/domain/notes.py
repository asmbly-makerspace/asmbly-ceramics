"""Firing notes (#17): what staff note about a firing, to find again later.

A note is written on a load at any stage but deleted, can be tagged with the studio's
glaze types and clay bodies, and can carry a ruling on whether what it is about may be
tested. It records who wrote it and when, and who last edited or removed it and when;
a removed note is kept, as a deleted load is, but listed nowhere again.

A note holds no personal details: its text is refused when it holds something shaped
like an email address or a phone number, and no message quotes it. The close (#7)
never touches a note.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from enum import StrEnum
from typing import Literal

from asmbly_ceramics.domain.errors import InvalidNote, LoadNotNotable, NotFound
from asmbly_ceramics.domain.ids import ItemId, LoadId, NoteId
from asmbly_ceramics.domain.limits import NOTE_TAGS_MAX, NOTE_TEXT_MAX
from asmbly_ceramics.domain.load import Load, LoadStatus
from asmbly_ceramics.domain.plain_text import TextRefusal, check_plain_text
from asmbly_ceramics.domain.studio import CatalogItem, CatalogList, ItemStatus, Studio, kind_name, kinds_name

TEXT_REQUIRED = "Write the note."
TEXT_PLAIN = "Write the note as plain text."
TEXT_TOO_LONG = f"The note is longer than {NOTE_TEXT_MAX:,} characters."
TEXT_PERSONAL = "Notes can't hold an email address or phone number."
_TEXT_MESSAGES = {
    TextRefusal.EMPTY: TEXT_REQUIRED,
    TextRefusal.PLAIN: TEXT_PLAIN,
    TextRefusal.TOO_LONG: TEXT_TOO_LONG,
    TextRefusal.PERSONAL: TEXT_PERSONAL,
}


class Ruling(StrEnum):
    ALLOWED = "allowed"
    ALLOWED_WITH_CONDITIONS = "allowed_with_conditions"
    NOT_ALLOWED = "not_allowed"


@dataclass(frozen=True, slots=True)
class FiringNote:
    id: NoteId
    load_id: LoadId
    kiln: ItemId  # the load's kiln when written, for the search
    text: str = field(repr=False)  # never in a log line or a traceback
    glaze_types: tuple[ItemId, ...]
    clay_bodies: tuple[ItemId, ...]
    ruling: Ruling | None
    written_by: str  # staff username
    written_at: datetime
    edited_by: str | None = None  # staff username
    edited_at: datetime | None = None
    removed_by: str | None = None  # staff username
    removed_at: datetime | None = None
    version: int = 0

    @property
    def removed(self) -> bool:
        return self.removed_at is not None


def check_note_text(text: str) -> str:
    """The text to store: CRLF to LF, a line or paragraph separator as LF, invisible
    characters (Cf, Co, Cn, Cs) dropped, stripped, NFC. `InvalidNote({"text": message})` when
    empty, longer than NOTE_TEXT_MAX, holding a control character but newline or tab, or
    holding something shaped like an email address or a phone number. A phone number's
    shape, looked for on an NFKC copy with Unicode digits, dashes, spaces and newlines
    made ASCII (the email shape is looked for on the same copy): a
    North American 3-3-4 number with an optional leading 1, one unbroken group of 10 or
    more digits, or a + and 10 or more digits; groups joined by any spaces, dots,
    dashes, slashes, colons, underscores or brackets. A clock time (`10:30`) is never
    part of one. The message never quotes the text."""
    clean, message = _check_text(text)
    if message is not None:
        raise InvalidNote({"text": message})
    return clean


def write_note(
    id: NoteId,
    load: Load,
    text: str,
    glaze_types: Sequence[ItemId],
    clay_bodies: Sequence[ItemId],
    ruling: Ruling | None,
    by: str,
    at: datetime,
    studio: Studio,
) -> FiringNote:
    """A new note on `load`, at any stage but deleted (`LoadNotNotable`). The text's, the
    repeated tags' and the tag counts' refusals come together in one `InvalidNote`, keyed
    `text`, `glaze_types` and `clay_bodies`. Each tag must then be an active item of its
    list (`UnknownItem`, `ItemRetired`: only a tampered form sends one)."""
    _check_change(by, at)
    if load.status is LoadStatus.DELETED:
        raise LoadNotNotable(load.id)
    clean, glazes, clays = _check_fields(text, glaze_types, clay_bodies, frozenset(), frozenset(), studio)
    return FiringNote(
        id=id,
        load_id=load.id,
        kiln=load.kiln,
        text=clean,
        glaze_types=glazes,
        clay_bodies=clays,
        ruling=ruling,
        written_by=by,
        written_at=at,
    )


def edit_note(
    note: FiringNote,
    text: str,
    glaze_types: Sequence[ItemId],
    clay_bodies: Sequence[ItemId],
    ruling: Ruling | None,
    by: str,
    at: datetime,
    studio: Studio,
) -> FiringNote:
    """Text, tags and ruling replaced, stamped `edited_by`/`edited_at`; `written_*` kept.
    A tag already on the note may be retired since; a new one must be active. Checked as
    `write_note` checks. `NotFound(note.id)` for a removed note. When nothing changes,
    the note comes back as it was, with no stamp."""
    _check_change(by, at)
    if note.removed:
        raise NotFound(note.id)
    clean, glazes, clays = _check_fields(
        text, glaze_types, clay_bodies, frozenset(note.glaze_types), frozenset(note.clay_bodies), studio
    )
    if (clean, ruling, frozenset(glazes), frozenset(clays)) == (
        note.text,
        note.ruling,
        frozenset(note.glaze_types),
        frozenset(note.clay_bodies),
    ):
        return note  # the same tags in another order are no change
    return replace(
        note,
        text=clean,
        glaze_types=glazes,
        clay_bodies=clays,
        ruling=ruling,
        edited_by=by,
        edited_at=at,
    )


def remove_note(note: FiringNote, by: str, at: datetime) -> FiringNote:
    """Stamped removed; listed nowhere again. `NotFound` if removed already."""
    _check_change(by, at)
    if note.removed:
        raise NotFound(note.id)
    return replace(note, removed_by=by, removed_at=at)


def move_note(note: FiringNote, kiln: ItemId) -> FiringNote:
    """The note filed under its load's new kiln, so the search by kiln finds it where the
    load now is. Not an edit: its text, tags and stamps stay as they are."""
    return replace(note, kiln=kiln)


@dataclass(frozen=True, slots=True)
class NoteFilter:
    kiln: ItemId | None = None
    glaze_type: ItemId | None = None
    clay_body: ItemId | None = None
    ruling: Ruling | Literal["any"] | None = "any"  # None means "no ruling"


def matches(note: FiringNote, f: NoteFilter) -> bool:
    """Not removed, and every set part of the filter holds. The date range is the
    store's (phase 4 reads by `written_at`)."""
    if note.removed:
        return False
    if f.kiln is not None and note.kiln != f.kiln:
        return False
    if f.glaze_type is not None and f.glaze_type not in note.glaze_types:
        return False
    if f.clay_body is not None and f.clay_body not in note.clay_bodies:
        return False
    return f.ruling == "any" or note.ruling == f.ruling


def _check_fields(
    text: str,
    glaze_types: Sequence[ItemId],
    clay_bodies: Sequence[ItemId],
    kept_glaze_types: frozenset[ItemId],
    kept_clay_bodies: frozenset[ItemId],
    studio: Studio,
) -> tuple[str, tuple[ItemId, ...], tuple[ItemId, ...]]:
    errors: dict[str, str] = {}
    clean, message = _check_text(text)
    if message is not None:
        errors["text"] = message
    for key, tags, which in (
        ("glaze_types", glaze_types, CatalogList.GLAZE_TYPES),
        ("clay_bodies", clay_bodies, CatalogList.CLAY_BODIES),
    ):
        if (tag_message := _tags_message(tags, which)) is not None:
            errors[key] = tag_message
    if errors:
        raise InvalidNote(errors)
    _check_items(studio, CatalogList.GLAZE_TYPES, glaze_types, kept_glaze_types)
    _check_items(studio, CatalogList.CLAY_BODIES, clay_bodies, kept_clay_bodies)
    return clean, tuple(glaze_types), tuple(clay_bodies)


def _tags_message(tags: Sequence[ItemId], which: CatalogList) -> str | None:
    if len(set(tags)) != len(tags):
        return f"Pick each {kind_name(which)} once."
    if len(tags) > NOTE_TAGS_MAX:
        return f"Pick at most {NOTE_TAGS_MAX} {kinds_name(which)}."
    return None


def taggable_items(studio: Studio, which: CatalogList, kept: Sequence[ItemId]) -> tuple[CatalogItem, ...]:
    """The glaze types or clay bodies a note may carry: the active ones, in the studio's
    order, then those of `kept` (the tags the note already has) retired since. The one
    rule `add_note`, `edit_note` and the note form all follow."""
    items = studio.items(which)
    active = tuple(item for item in items if item.status is ItemStatus.ACTIVE)
    return active + tuple(item for item in items if item.status is not ItemStatus.ACTIVE and item.id in kept)


def _check_items(studio: Studio, which: CatalogList, tags: Sequence[ItemId], kept: frozenset[ItemId]) -> None:
    """Each tag must be one of `taggable_items`; any other is `UnknownItem` or, when it is
    retired and the note didn't already carry it, `ItemRetired`."""
    allowed = {item.id for item in taggable_items(studio, which, tuple(kept))}
    for tag in tags:
        if tag not in allowed:
            studio.active_item(which, tag)  # raises: unknown, or retired and not kept


def _check_text(text: str) -> tuple[str, str | None]:
    """The cleaned text and the refusal's message, or None when it is fine."""
    clean, refusal = check_plain_text(text, NOTE_TEXT_MAX)
    return clean, None if refusal is None else _TEXT_MESSAGES[refusal]


def _check_change(by: str, at: datetime) -> None:
    if not by:
        raise ValueError("a note change needs the staff username")
    if at.utcoffset() is None:
        raise ValueError("a note change needs an aware time")
