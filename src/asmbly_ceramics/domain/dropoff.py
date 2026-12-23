"""A drop-off: what the public form sends (#2), its rejection and the same-day undo (#5),
correcting its test tick and note (#78), and deleting one made by mistake or only to try
the form.

Everything the form sends is hostile until `DropOffDetails.create` has checked it, on the
server, every field at once. The person's name, email, phone and a rejection's message
are personal details: they never appear in a `repr`, an error or a message key. Nor does
a test drop-off's note (#77): it is kept for good (decision 0011), so one holding
something shaped like an email address or a phone number is refused.
"""

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from enum import StrEnum
from typing import Self

from asmbly_ceramics.domain.errors import (
    DropOffNotDeletable,
    DropOffNotEditable,
    InvalidDetails,
    ItemRetired,
    MessageRequired,
    MessageTooLong,
    NotRejected,
    NotWaiting,
    UndoTooLate,
    UnknownItem,
)
from asmbly_ceramics.domain.ids import DropOffId, ItemId, LoadId
from asmbly_ceramics.domain.limits import (
    MESSAGE_MAX,
    NAME_MAX,
    PHONE_DIGITS_MAX,
    PHONE_DIGITS_MIN,
    PHOTOS_MAX,
    PHOTOS_MIN,
    PIECES_MAX,
    PIECES_MIN,
    STUDIO_TZ,
    TEST_NOTE_MAX,
)
from asmbly_ceramics.domain.photos import PHOTO_COUNT_KEY, PhotoRef, is_photo_count
from asmbly_ceramics.domain.plain_text import TextRefusal, check_plain_text
from asmbly_ceramics.domain.studio import CatalogItem, CatalogList, ItemStatus, Studio, is_valid_email

# What a phone number may be typed with: ASCII digits, spaces and + - . ( ).
_PHONE_TYPED = re.compile(r"[0-9 +\-.()]+", flags=re.ASCII)
# Pieces as ASCII digits only; the length bound comes before int().
_PIECES = re.compile(r"[0-9]{1,3}", flags=re.ASCII)
_MESSAGE_ALLOWED_CONTROLS = frozenset("\n\t")
# The key of each refusal of a test's note; an empty note isn't one, the note is optional.
_TEST_NOTE_KEYS = {
    TextRefusal.PLAIN: "test_note.plain",
    TextRefusal.TOO_LONG: "test_note.too_long",
    TextRefusal.PERSONAL: "test_note.personal",
}


class DropOffState(StrEnum):
    WAITING = "waiting"
    IN_LOAD = "in_load"
    FIRED = "fired"
    REJECTED = "rejected"
    CLOSED = "closed"
    DELETED = "deleted"  # made by mistake or to try the form: its details and photos gone at once

    @property
    def label(self) -> str:
        """The state as words, for messages: `in load`."""
        return self.value.replace("_", " ")


@dataclass(frozen=True, slots=True)
class Contact:
    name: str = field(repr=False)
    email: str = field(repr=False)
    phone: str = field(repr=False)  # the digits typed; the page formats them


@dataclass(frozen=True, slots=True)
class Rejection:
    reason: ItemId
    message: str | None = field(repr=False)  # None once closed, or when none was written
    by: str  # staff username
    at: datetime


@dataclass(frozen=True, slots=True)
class DropOffDetails:
    contact: Contact
    pieces: int
    firing_type: ItemId
    glaze_type: ItemId | None
    test: bool = False  # the whole drop-off is a test (#77)
    test_note: str | None = field(default=None, repr=False)  # what is being tested

    @classmethod
    def create(
        cls,
        *,
        name: str,
        email: str,
        phone: str,
        pieces: str,
        firing_type: str,
        glaze_type: str | None,
        photo_count: int,
        studio: Studio,
        test: bool = False,
        test_note: str = "",
    ) -> Self:
        """Check every field at once; raise `InvalidDetails` with every bad field's key."""
        errors: dict[str, str] = {}

        # Control and format characters, and the line and paragraph separators, go.
        name = "".join(c for c in name if not _is_dropped_from_name(c)).strip()
        if not name:
            errors["name"] = "name.required"
        elif len(name) > NAME_MAX:
            errors["name"] = "name.too_long"

        email = email.strip()
        if not email:
            errors["email"] = "email.required"
        elif not is_valid_email(email):
            errors["email"] = "email.invalid"

        phone = phone.strip()
        digits = "".join(c for c in phone if "0" <= c <= "9")
        if not phone:
            errors["phone"] = "phone.required"
        elif not _PHONE_TYPED.fullmatch(phone) or not PHONE_DIGITS_MIN <= len(digits) <= PHONE_DIGITS_MAX:
            errors["phone"] = "phone.invalid"

        count = 0
        pieces = pieces.strip()
        if _PIECES.fullmatch(pieces):
            count = int(pieces)
        if not PIECES_MIN <= count <= PIECES_MAX:
            errors["pieces"] = "pieces.invalid"

        firing_type = firing_type.strip()
        glaze_type = (glaze_type or "").strip()
        firing: CatalogItem | None = None
        if not firing_type:
            errors["firing_type"] = "firing_type.required"
        else:
            firing = _active(studio, CatalogList.FIRING_TYPES, firing_type)
            if firing is None:
                errors["firing_type"] = "firing_type.unknown"

        glaze: CatalogItem | None = None
        if firing is not None and not firing.needs_glaze_type:
            if glaze_type:
                errors["glaze_type"] = "glaze_type.not_allowed"
        elif not glaze_type:
            if firing is not None:
                errors["glaze_type"] = "glaze_type.required"
        else:
            # Checked when the firing type needs it, or when the firing type was refused.
            glaze = _active(studio, CatalogList.GLAZE_TYPES, glaze_type)
            if glaze is None:
                errors["glaze_type"] = "glaze_type.unknown"

        if not is_photo_count(photo_count):
            errors["photos"] = PHOTO_COUNT_KEY

        note, note_key = checked_test_note(test, test_note)
        if note_key is not None:
            errors["test_note"] = note_key

        if errors or firing is None:  # no firing type always comes with its error
            raise InvalidDetails(errors)
        return cls(
            contact=Contact(name=name, email=email, phone=digits),
            pieces=count,
            firing_type=firing.id,
            glaze_type=glaze.id if glaze is not None else None,
            test=test,
            test_note=note,
        )


def checked_test_note(test: bool, note: str) -> tuple[str | None, str | None]:
    """The note to store and, when it is refused, its message key (then the note is
    `None`). A drop-off that isn't a test has no note, whatever was sent: it is dropped
    unchecked. A test's note is optional: one that is empty once cleaned is `None`."""
    if not test:
        return None, None
    clean, refusal = check_plain_text(note, TEST_NOTE_MAX)
    if refusal is None:
        return clean, None
    if refusal is TextRefusal.EMPTY:
        return None, None
    return None, _TEST_NOTE_KEYS[refusal]


@dataclass(frozen=True, slots=True)
class DropOff:
    id: DropOffId
    contact: Contact | None  # None once closed
    pieces: int
    firing_type: ItemId
    glaze_type: ItemId | None
    photos: tuple[PhotoRef, ...]
    created_at: datetime
    state: DropOffState
    load_id: LoadId | None = None
    rejection: Rejection | None = None
    fired_at: datetime | None = None
    closed_at: datetime | None = None
    deleted_by: str | None = None  # staff username
    deleted_at: datetime | None = None
    # The person said the whole drop-off is a test, and what they are testing (#77): a note
    # only when `test`. Both stay after the close (decision 0011). Not a load's `test`.
    test: bool = False
    test_note: str | None = field(default=None, repr=False)
    test_changed_by: str | None = None  # the staff username that last corrected either (#78)
    test_changed_at: datetime | None = None
    version: int = 0


def new_drop_off(id: DropOffId, details: DropOffDetails, photos: Sequence[PhotoRef], at: datetime) -> DropOff:
    """A waiting drop-off; `photos` are this ID's refs, indexed 1 to n."""
    _check_aware(at)
    photos = tuple(photos)
    if not PHOTOS_MIN <= len(photos) <= PHOTOS_MAX:
        raise ValueError(f"a drop-off has {PHOTOS_MIN} to {PHOTOS_MAX} photos")
    if photos != tuple(PhotoRef(id, index) for index in range(1, len(photos) + 1)):
        raise ValueError(f"{id}'s photos must be its own, indexed from 1")
    return DropOff(
        id=id,
        contact=details.contact,
        pieces=details.pieces,
        firing_type=details.firing_type,
        glaze_type=details.glaze_type,
        photos=photos,
        created_at=at,
        state=DropOffState.WAITING,
        test=details.test,
        test_note=details.test_note,
    )


# Gmail's two domains, which deliver an address with or without dots in its local part.
_GMAIL_DOMAINS = frozenset({"gmail.com", "googlemail.com"})


def normalized_recipient(address: str) -> str:
    """What the recipient limit counts an address as (#18, decision 0008): stripped and
    lowercased; anything from a `+` in the local part dropped when something comes before
    it; for gmail.com and googlemail.com, the local part's dots dropped and the domain
    read as gmail.com. Only for counting: the drop-off keeps the address as typed.
    `ValueError` for anything `is_valid_email` refuses (a caller's bug: the submit checks
    the address first); its message never holds the address."""
    address = address.strip()
    if not is_valid_email(address):
        raise ValueError("not a valid email address")
    local, domain = address.lower().split("@")  # the local part is ASCII, so lower() is exact
    untagged = local.split("+", 1)[0]
    if untagged:
        local = untagged
    if domain in _GMAIL_DOMAINS:
        local, domain = local.replace(".", ""), "gmail.com"
    return f"{local}@{domain}"


def can_be_rejected(drop_off: DropOff) -> bool:
    """Only a waiting drop-off can be rejected (#5): `reject`'s own state rule."""
    return drop_off.state is DropOffState.WAITING


def reject(drop_off: DropOff, reason: CatalogItem, message: str | None, by: str, at: datetime) -> DropOff:
    """Reject a waiting drop-off (#5). `reason` comes from `studio.item(CatalogList.REASONS, id)`."""
    _check_aware(at)
    if not by:
        raise ValueError("a rejection needs the staff username")
    if not can_be_rejected(drop_off):
        raise NotWaiting(drop_off.id, drop_off.state.label)
    if reason.status is not ItemStatus.ACTIVE:
        raise ItemRetired(reason.name)
    # A browser's textarea posts CRLF; the stored text holds LF only. Other control
    # characters (NUL, ESC, backspace) go: the message is put into an email.
    lines = (message or "").replace("\r\n", "\n").replace("\r", "\n")
    plain = "".join(c for c in lines if unicodedata.category(c) != "Cc" or c in _MESSAGE_ALLOWED_CONTROLS)
    text = plain.strip() or None
    if text is None and reason.needs_message:
        raise MessageRequired()
    if text is not None and len(text) > MESSAGE_MAX:
        raise MessageTooLong(MESSAGE_MAX)
    return replace(drop_off, state=DropOffState.REJECTED, rejection=Rejection(reason.id, text, by, at))


def undo_rejection(drop_off: DropOff, at: datetime) -> DropOff:
    """Put a rejected drop-off back to waiting, on the same Austin day only (#5)."""
    _check_aware(at)
    if drop_off.state is not DropOffState.REJECTED or drop_off.rejection is None:
        raise NotRejected(drop_off.id)
    if at.astimezone(STUDIO_TZ).date() != drop_off.rejection.at.astimezone(STUDIO_TZ).date():
        raise UndoTooLate(drop_off.id)
    return replace(drop_off, state=DropOffState.WAITING, rejection=None)


def can_change_test(drop_off: DropOff) -> bool:
    """`change_test` accepts `drop_off`: every state but deleted (#78), closed and in a
    fired load included."""
    return drop_off.state is not DropOffState.DELETED


def change_test(drop_off: DropOff, *, test: bool, note: str, by: str, at: datetime) -> DropOff:
    """The test tick and note replaced, stamped with who did it and when (#78). Nothing
    else changes: this is the one thing about a fired load's drop-offs that can. The
    replaced note is kept nowhere, so staff can remove a personal detail for good, and
    unticking drops the note. The same drop-off back, not stamped, when neither changes.

    `DropOffNotEditable` once deleted; `InvalidDetails` for a note the form would refuse.
    """
    _check_aware(at)
    if not by:
        raise ValueError("changing a test needs the staff username")
    if not can_change_test(drop_off):
        raise DropOffNotEditable(drop_off.id)
    clean, key = checked_test_note(test, note)
    if key is not None:
        raise InvalidDetails({"test_note": key})
    if (test, clean) == (drop_off.test, drop_off.test_note):
        return drop_off
    return replace(drop_off, test=test, test_note=clean, test_changed_by=by, test_changed_at=at)


def can_be_deleted(drop_off: DropOff) -> bool:
    """`delete_drop_off` accepts `drop_off`: it is waiting (in no load, not fired, not rejected)."""
    return drop_off.state is DropOffState.WAITING


def require_deletable(drop_off: DropOff) -> None:
    """`DropOffNotDeletable` unless `drop_off` can be deleted now: one in a load is removed
    from it first, a fired or rejected one has emailed the person so it closes in its
    time, and a deleted one is deleted already. A page asks before "Delete AC-12?"."""
    if not can_be_deleted(drop_off):
        raise DropOffNotDeletable(drop_off.id, drop_off.state.label)


def delete_drop_off(drop_off: DropOff, by: str, at: datetime) -> DropOff:
    """Delete a waiting drop-off made by mistake or only to try the form. Like a close
    (#7) its name, email, phone and photo refs go, but at once and with no email. Unlike
    a close, a test's note goes too (decision 0011) and only its tick is kept. The record stays,
    marked deleted with who did it and when, so a slip with its ID still finds it.

    `DropOffNotDeletable` unless it is waiting (`require_deletable`).
    """
    _check_aware(at)
    if not by:
        raise ValueError("deleting a drop-off needs the staff username")
    require_deletable(drop_off)
    return replace(
        drop_off,
        state=DropOffState.DELETED,
        contact=None,
        photos=(),
        test_note=None,
        deleted_by=by,
        deleted_at=at,
    )


def _active(studio: Studio, which: CatalogList, id: str) -> CatalogItem | None:
    try:
        return studio.active_item(which, ItemId(id))
    except UnknownItem, ItemRetired:
        return None


def _is_dropped_from_name(c: str) -> bool:
    category = unicodedata.category(c)
    return category.startswith("C") or category in ("Zl", "Zp")


def _check_aware(at: datetime) -> None:
    if at.utcoffset() is None:
        raise ValueError("a drop-off's times are aware")
