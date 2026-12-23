"""The studio's settings and lists, their history, and the test email (#6).

Each change reads the studio, applies the domain's function, checks the version the page
showed, and commits the new studio with one `SettingChange` per change, recording the
staff username and the time. Logs carry the username and item IDs, never an address, the
hours text or an item's name.
"""

import logging
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from types import MappingProxyType

from asmbly_ceramics.domain.errors import NoStaffEmail, TestEmailFailed
from asmbly_ceramics.domain.ids import ItemId
from asmbly_ceramics.domain.load import LoadStatus, numbers_window, suggest_numbers
from asmbly_ceramics.domain.studio import (
    Approval,
    CatalogList,
    ItemStatus,
    SettingChange,
    Studio,
    add_item,
    change_email_settings,
    check_sending_address,
    delete_item,
    record_new_elements,
    restore_item,
    retire_item,
    set_clay_approval,
    set_default_program,
    set_kiln_counts,
)
from asmbly_ceramics.ports.clock import Clock
from asmbly_ceramics.ports.composer import Composer, outgoing
from asmbly_ceramics.ports.mailer import Mailer, SendFailed
from asmbly_ceramics.ports.records import Change, Conflict, Put, Records, Update
from asmbly_ceramics.ports.staff import StaffMember
from asmbly_ceramics.use_cases.log import log_event
from asmbly_ceramics.use_cases.studio import CurrentStudio

HISTORY_PAGE = 50  # a page of the settings' change history
BAD_RECIPIENT = "bad_recipient"  # the signed-in staff member's address isn't an address


@dataclass(frozen=True, slots=True)
class StudioView:
    studio: Studio
    history: tuple[SettingChange, ...]  # newest first
    used: Mapping[tuple[CatalogList, ItemId], bool]  # a used item can only be retired
    older: str | None  # the next page's cursor (`HistoryPage.older`); None at the end


class ViewStudio:
    def __init__(self, records: Records, studio: CurrentStudio) -> None:
        self._records = records
        self._studio = studio

    def __call__(
        self, before: str | None = None, limit: int = HISTORY_PAGE, *, with_used: bool = True
    ) -> StudioView:
        """The settings, which items are used, and a page of history. `BadCursor` for a
        `before` no page gave (the page shows the first page instead). `with_used=False`
        skips the per-item scan (`used` is then empty) for a page that shows no list."""
        studio = self._studio()
        page = self._records.history(limit, before)
        used = (
            {
                (which, item.id): self._records.is_item_used(which, item.id)
                for which in CatalogList
                for item in studio.items(which)
            }
            if with_used
            else {}
        )
        return StudioView(studio, page.changes, MappingProxyType(used), page.older)


def _save(
    records: Records,
    current: Studio,
    version: int,
    new: Studio,
    changes: list[SettingChange],
    staff: StaffMember,
    item: tuple[CatalogList, ItemId] | None = None,
) -> Studio:
    """Commits the new studio and its history, or nothing when nothing changed. `Conflict`
    when the studio isn't at the version the page showed."""
    if current.version != version:
        raise Conflict()
    if not changes:
        return current
    commit: list[Change] = [Update(new), *(Put(change) for change in changes)]
    records.commit(commit)
    if item is None:
        log_event("settings_changed", user=staff.username)
    else:
        log_event("settings_changed", user=staff.username, list=item[0].value, item=str(item[1]))
    return replace(new, version=new.version + 1)


class _StudioChange:
    def __init__(self, records: Records, clock: Clock, studio: CurrentStudio) -> None:
        self._records = records
        self._clock = clock
        self._studio = studio

    def _now(self) -> datetime:
        return self._clock.now()


class ChangeEmailSettings(_StudioChange):
    def __call__(
        self,
        *,
        sending_address: str,
        pickup_window_days: str,
        pickup_hours_text: str,
        received_emails_per_day: str,
        version: int,
        staff: StaffMember,
    ) -> Studio:
        """`SendingAddressOutsideAsmbly`, `InvalidSetting`, `Conflict`. Saving the same
        values commits and logs nothing."""
        current = self._studio()
        new, changes = change_email_settings(
            current,
            sending_address=sending_address,
            pickup_window_days=pickup_window_days,
            pickup_hours_text=pickup_hours_text,
            received_emails_per_day=received_emails_per_day,
            by=staff.username,
            at=self._now(),
        )
        return _save(self._records, current, version, new, changes, staff)


class AddCatalogItem(_StudioChange):
    def __call__(
        self,
        which: CatalogList,
        name: str,
        *,
        needs_glaze_type: bool,
        needs_message: bool,
        approval: Approval | None = None,
        version: int,
        staff: StaffMember,
    ) -> Studio:
        """`approval` is a clay body's status (#79), which only a clay body has and needs.
        `InvalidSetting`, `DuplicateItem`, `Conflict`."""
        current = self._studio()
        new, change = add_item(
            current,
            which,
            name,
            staff.username,
            self._now(),
            needs_glaze_type=needs_glaze_type,
            needs_message=needs_message,
            approval=approval,
        )
        added = new.items(which)[-1]
        return _save(self._records, current, version, new, [change], staff, (which, added.id))


class RetireCatalogItem(_StudioChange):
    def __call__(self, which: CatalogList, id: ItemId, version: int, staff: StaffMember) -> Studio:
        """`UnknownItem`, `InvalidSetting` (already retired, or the last active one), `Conflict`."""
        current = self._studio()
        new, change = retire_item(current, which, id, staff.username, self._now())
        return _save(self._records, current, version, new, [change], staff, (which, id))


class RestoreCatalogItem(_StudioChange):
    def __call__(self, which: CatalogList, id: ItemId, version: int, staff: StaffMember) -> Studio:
        """`UnknownItem`, `InvalidSetting` (already active), `Conflict`."""
        current = self._studio()
        new, change = restore_item(current, which, id, staff.username, self._now())
        return _save(self._records, current, version, new, [change], staff, (which, id))


class DeleteCatalogItem(_StudioChange):
    def __call__(self, which: CatalogList, id: ItemId, version: int, staff: StaffMember) -> Studio:
        """Only a retired item nothing uses (#6). `UnknownItem`, `InvalidSetting` (still
        active: retire it first), `ItemInUse`, `Conflict`."""
        current = self._studio()
        item = current.item(which, id)
        # Use is asked only of a retired item: retiring stops new use. A request that read
        # the studio before the retire and commits after the delete can still name it
        # (no commit checks the studio's version): an accepted, narrow race, noted in
        # the phase 3 document.
        used = item.status is ItemStatus.RETIRED and self._records.is_item_used(which, id)
        new, change = delete_item(current, which, id, used=used, by=staff.username, at=self._now())
        return _save(self._records, current, version, new, [change], staff, (which, id))


class SetDefaultProgram(_StudioChange):
    def __call__(
        self, firing_type: ItemId, values: Mapping[str, str], version: int, staff: StaffMember
    ) -> Studio:
        """The firing type's default program from the page's four program fields (#42);
        all blank clears it. `UnknownItem`, `InvalidRecord`, `Conflict`. The same program
        again commits and logs nothing."""
        current = self._studio()
        new, change = set_default_program(current, firing_type, values, staff.username, self._now())
        changes = [] if change is None else [change]
        item = (CatalogList.FIRING_TYPES, firing_type)
        return _save(self._records, current, version, new, changes, staff, item)


class SetClayApproval(_StudioChange):
    def __call__(
        self, clay_body: ItemId, approval: Approval | None, version: int, staff: StaffMember
    ) -> Studio:
        """The clay body's status (#79); no note, ruling or retirement changes with it.
        `UnknownItem`, `InvalidSetting` (none chosen), `Conflict`. The same status again
        commits and logs nothing."""
        current = self._studio()
        new, change = set_clay_approval(current, clay_body, approval, staff.username, self._now())
        changes = [] if change is None else [change]
        item = (CatalogList.CLAY_BODIES, clay_body)
        return _save(self._records, current, version, new, changes, staff, item)


class SetKilnCounts(_StudioChange):
    def __call__(
        self, kiln: ItemId, since_elements: str, all_time: str, version: int, staff: StaffMember
    ) -> Studio:
        """The kiln's firing counts as staff typed them, as of now (#42). `UnknownItem`,
        `InvalidSetting`, `Conflict`."""
        current = self._studio()
        new, change = set_kiln_counts(current, kiln, since_elements, all_time, staff.username, self._now())
        return _save(self._records, current, version, new, [change], staff, (CatalogList.KILNS, kiln))


class RecordNewElements(_StudioChange):
    def __call__(self, kiln: ItemId, version: int, staff: StaffMember) -> Studio:
        """New elements in the kiln (#42): its next firing is number 1 since elements, and
        its all-time count carries on from its latest fired load's, or its counts, plus
        every load fired after that one: any firing counts, numbered or not, test or not,
        empty or not (`suggest_numbers`). With no counts and no fired load holding an
        all-time number, it starts at 0. `UnknownItem`, `Conflict`.

        Reads the fired loads dated in `numbers_window` (from `NUMBERS_DATE_MARGIN` before
        the counts' Austin day, but not more than `NUMBERS_LOOKBACK` ago, to
        `NUMBERS_READ_AHEAD` after today), never every fired load. `suggest_numbers` then
        keeps those fired after the counts. A load dated outside the window isn't read. The read is
        eventually consistent: a load marked fired a moment ago may be missed, so the
        all-time count can come out one short. Staff can correct either with
        `SetKilnCounts`."""
        current = self._studio()
        counts = current.item(CatalogList.KILNS, kiln).counts  # `UnknownItem` before any load is read
        since, until = numbers_window(counts, self._now())
        dated = self._records.loads_dated_between({LoadStatus.FIRED}, since, until)
        fired = [load for load in dated if load.kiln == kiln]
        _, next_all_time = suggest_numbers(counts, fired)
        so_far = 0 if next_all_time is None else next_all_time - 1
        new, change = record_new_elements(current, kiln, so_far, staff.username, self._now())
        return _save(self._records, current, version, new, [change], staff, (CatalogList.KILNS, kiln))


class SendTestEmail:
    def __init__(self, mailer: Mailer, studio: CurrentStudio, composer: Composer) -> None:
        self._mailer = mailer
        self._studio = studio
        self._composer = composer

    def __call__(self, *, sending_address: str, staff: StaffMember) -> None:
        """Sends the test email now, from the new (unsaved) address, to the signed-in staff
        member's own address from their verified token, and to no one else. Saves and
        queues nothing. `SendingAddressOutsideAsmbly`, `NoStaffEmail`, `TestEmailFailed`."""
        address = check_sending_address(sending_address)
        if staff.email is None:
            raise NoStaffEmail()
        composed = self._composer.test(replace(self._studio(), sending_address=address))
        try:
            message = outgoing(composed, to=staff.email, sending_address=address, photos=())
        except ValueError:
            self._failed(staff, BAD_RECIPIENT)
            raise TestEmailFailed(BAD_RECIPIENT) from None
        try:
            self._mailer.send(message)
        except SendFailed as failed:
            self._failed(staff, failed.code)
            raise TestEmailFailed(failed.code) from None
        log_event("test_email", user=staff.username, outcome="sent")

    def _failed(self, staff: StaffMember, code: str) -> None:
        log_event("test_email", level=logging.WARNING, user=staff.username, outcome="failed", error_code=code)
