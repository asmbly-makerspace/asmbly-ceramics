"""Kiln loads (#4): the list and "Start a load", one load's page, adding (by ID, by name,
from the waiting list), removing, changing, firing, retrying a ready email, and deleting
a load started by mistake. The load page also shows the load's notes (#17), whose
handlers are in `notes.py`.

The use cases decide every rule and log every change; a page turns their result or
refusal into a response, and after a change answers 303 to the load (Post/Redirect/Get)
with a fixed word in the address, never anything typed. The add field's text is often
part of a person's name: it travels only in a POST body and is never logged or put in a
URL.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from starlette.requests import Request
from starlette.responses import RedirectResponse, Response

from asmbly_ceramics.domain.dropoff import DropOff, DropOffState
from asmbly_ceramics.domain.email import EmailKind
from asmbly_ceramics.domain.errors import (
    AddWhileFiring,
    AlreadyFired,
    AlreadyInLoad,
    EmailNotRetryable,
    EmptyLoad,
    FiredLoadNotDeletable,
    FiringTypeLocked,
    FiringTypeMismatch,
    InvalidRecord,
    ItemRetired,
    LoadFull,
    LoadNotLoading,
    NotFound,
    NotInLoad,
    NotWaiting,
    StaffNotListed,
    StepNotReached,
    StepTimeInFuture,
    StepTimeOutOfOrder,
    StepTimeTooEarly,
    TooManyNotesToMove,
    UnknownItem,
    WrongLoadStatus,
)
from asmbly_ceramics.domain.firing import (
    CONE_READING_RANGE,
    CONE_READING_TEXT_MAX,
    COST_TEXT_MAX,
    EMPTY_RECORD,
    FIRING_TIME_TEXT_MAX,
    NO_CONE,
    RECORD_FIELDS,
    RECORD_LABELS,
    WHOLE_RANGES,
    WITNESS_CONES,
    Speed,
    cone_bends,
    is_no_cone,
    record_shown,
)
from asmbly_ceramics.domain.ids import ITEM_ID_MAX, DropOffId, ItemId, LoadId, NoteId, is_item_id
from asmbly_ceramics.domain.limits import LOAD_CAPACITY, STUDIO_TZ
from asmbly_ceramics.domain.load import (
    Load,
    LoadStatus,
    Step,
    accepts_drop_offs,
    accepts_late_drop_offs,
    can_change_step_by,
    require_correctable,
    require_deletable,
    require_firing,
    require_loading,
    step_time,
)
from asmbly_ceramics.domain.search import QUERY_MAX, parse_query
from asmbly_ceramics.domain.studio import CatalogItem, CatalogList, Studio
from asmbly_ceramics.mail.compose import austin_day, austin_time
from asmbly_ceramics.ports.records import CommitOutcomeUnknown, Conflict
from asmbly_ceramics.use_cases.loads import RECENT_LOADS, LoadView, StepState, StepView
from asmbly_ceramics.use_cases.studio import active_items, item_name
from asmbly_ceramics.use_cases.waiting import Found
from asmbly_ceramics.web.console.auth import require_staff, require_staff_post
from asmbly_ceramics.web.console.common import Staff, form_version, parse_date, render, services
from asmbly_ceramics.web.console.dropoffs import email_status
from asmbly_ceramics.web.console.note_views import NoteForm, section_context
from asmbly_ceramics.web.errors import PageError

PICK_KILN = "Pick a kiln from the list."
PICK_FIRING_TYPE = "Pick a firing type from the list."
BAD_DATE = "Enter a date like 2026-11-13."
NO_MATCH = "No waiting drop-off matches that. Check the ID, or try part of the name."
TYPE_SOMETHING = "Scan a slip, or type an ID or name."
NOTHING_ADDED = " Nothing was added."
TOO_MANY = "{count} won't fit: a load holds at most {capacity} drop-offs. Nothing was added."
MIXED_TYPES = (
    "{id} is {drop_off}, and this load is {load}. Nothing was added. "
    "Untick it, or add it on its own with its Add button."
)
TICK_SOMETHING = "Tick at least one drop-off in the waiting list."
MAYBE_SAVED = "That may or may not have been saved. Reload the load to check before trying again."
START_CLASHED = "Another load was started at the same moment, and this one wasn't saved. Try again."
TYPE_THE_ID = "Type {id} exactly to delete this load."
DELETED = "Load {id} deleted. Its drop-offs are back in the waiting list."
BAD_TIME = "Enter a date and time."
SKIPPED_TIME = "The clocks went forward an hour then, so that time didn't happen. Enter another."
CHANGED_ELSEWHERE = "Someone else changed this load. Check it and save again."
NO_CONE_SUFFIX = "_none"  # "<witness cone>_none=1": the "No cone" box, sent as `none`
_LOCAL_TIME = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}", flags=re.ASCII)
_STEP_PROMPTS = {
    Step.STARTED: "When it was started",
    Step.FIRING: "When it started firing",
    Step.FIRED: "When it was fired",
}
_STEP_WHO_PROMPTS = {
    Step.STARTED: "Who started the load",
    Step.FIRING: "Who started firing",
    Step.FIRED: "Who marked it fired",
}
STEP_BY_KEPT_MAX = 64  # what a refused "Save who" keeps of the pick, to select it again
# After a change the page says what happened from a fixed word in its address, and the
# drop-off's ID when there is one (parsed again, so nothing else is ever echoed).
DONE = {
    "started": "Load started. Add drop-offs below.",
    "added": "{id} added.",
    "added-many": "{count} added.",
    "removed": "{id} is back in the waiting list.",
    "changed": "Load changed.",
    "firing": "Firing started. A missed drop-off can still be added from the waiting list.",
    "fired": "Marked fired. The “Ready for pickup” emails are on their way.",
    "retried": "The email to {id} will be sent again.",
    "record": "Firing record saved.",
    "time": "Time corrected.",
    "by": "Saved who did that step.",
}
# After a note's change the page opens at its notes (`#notes`): the notice shows there.
NOTE_DONE = {
    "note-added": "Note added.",
    "note-saved": "Note saved.",
    "note-removed": "Note removed.",
}


def load_id(request: Request) -> LoadId:
    """The path's `L-n`, or a 404 page before any use case runs."""
    try:
        return LoadId.parse(request.path_params["load"])
    except ValueError:
        raise PageError(404) from None


def _load_not_found(id: LoadId) -> PageError:
    return PageError(404, f"There's no load {id}.")


def load_title(studio: Studio, load: Load) -> str:
    """`Athena · Glaze · Fri Nov 13`; a deleted item shows as `DELETED_ITEM`."""
    return " · ".join(
        (
            item_name(studio, CatalogList.KILNS, load.kiln),
            item_name(studio, CatalogList.FIRING_TYPES, load.firing_type),
            austin_day(load.date),
        )
    )


def _choices(studio: Studio, which: CatalogList, current: ItemId | None) -> list[CatalogItem]:
    """The active items, and the current one if it is retired, so a form that keeps it
    doesn't silently submit another."""
    items = list(active_items(studio.items(which)))
    if current is not None and all(item.id != current for item in items):
        items.extend(item for item in studio.items(which) if item.id == current)
    return items


def _test(form: Mapping[str, str]) -> bool:
    """ "This is a test firing" ticked: `test=1` exactly; anything else is not a test."""
    return form.get("test") == "1"


def _drop_offs(count: int) -> str:
    return f"{count} drop-off{'' if count == 1 else 's'}"


BULK_FORM_FIELDS_MAX = 2 * LOAD_CAPACITY + 8
"""Posted to "Add selected": a box ticked per drop-off, the CSRF token and the all-types flag.
Up to this many ticks, more than a load holds is refused by `LoadFull`; beyond it the
page answers 400 (nothing is added)."""


def _item(raw: str) -> ItemId | None:
    return ItemId(raw) if is_item_id(raw) else None


def _drop_off_param(raw: str | None) -> DropOffId | None:
    try:
        return DropOffId.parse(raw or "")
    except ValueError:
        return None


def _item_problem(studio: Studio, kiln: ItemId | None, keep_kiln: ItemId | None = None) -> str:
    """Which select was refused: the kiln when it is neither active nor the one kept."""
    if kiln is None:
        return PICK_KILN
    if kiln != keep_kiln:
        try:
            studio.active_item(CatalogList.KILNS, kiln)
        except UnknownItem, ItemRetired:
            return PICK_KILN
    return PICK_FIRING_TYPE


def _conflict_text(conflict: Conflict, id: LoadId) -> str:
    names = ", ".join(conflict.ids) if conflict.ids else str(id)
    return f"{names} changed while you were working. Here it is now; try again."


# --- GET and POST /console/loads ---------------------------------------------------------


@dataclass(frozen=True)
class StartForm:
    kiln: str = ""
    firing_type: str = ""
    date: str = ""
    test: bool = False
    error: str | None = None


def _loads_page(
    request: Request,
    staff: Staff,
    *,
    add: DropOffId | None,
    form: StartForm,
    status: int = 200,
    studio: Studio | None = None,
) -> Response:
    """The loads, with "Start a load" as `form` says; `studio` when the caller has read it."""
    console = services(request)
    studio = studio or console.studio()
    open_loads, fired = console.list_loads()

    def row(load: Load) -> dict[str, Any]:
        return {
            "load": load,
            "title": load_title(studio, load),
            "count": len(load.members),
            "accepts_drop_offs": accepts_drop_offs(load),
        }

    context = {
        "tab": "loads",
        "open_loads": [row(load) for load in open_loads],
        "fired_loads": [row(load) for load in fired],
        "kilns": active_items(studio.kilns),
        "firing_types": active_items(studio.firing_types),
        "form": form,
        "add": add,
        "recent_weeks": RECENT_LOADS.days // 7,
        "notice": _deleted_notice(request),
    }
    return render(request, "console/loads.html", context, staff, status=status)


def _deleted_notice(request: Request) -> str | None:
    """After a delete, "Load L-4 deleted.", from the ID parsed again, never echoed."""
    if request.query_params.get("done") != "deleted":
        return None
    try:
        return DELETED.format(id=LoadId.parse(request.query_params.get("load", "")))
    except ValueError:
        return None


def _active_param(studio: Studio, which: CatalogList, raw: str | None) -> str:
    """A `kiln` or `firing_type` query value, kept only when it is the ID of an active item
    in that list; anything else is dropped, never echoed."""
    item = _item(raw or "")
    if item is None or all(active.id != item for active in active_items(studio.items(which))):
        return ""
    return item


async def loads_page(request: Request) -> Response:
    """The loads; "Start the next <type> load" on a fired load opens it with
    `?kiln=<id>&firing_type=<id>`, which "Start a load" takes as its choices."""
    staff = require_staff(request)
    console = services(request)
    studio = console.studio()
    today = console.clock.now().astimezone(STUDIO_TZ).date()
    form = StartForm(
        kiln=_active_param(studio, CatalogList.KILNS, request.query_params.get("kiln")),
        firing_type=_active_param(studio, CatalogList.FIRING_TYPES, request.query_params.get("firing_type")),
        date=today.isoformat(),
    )
    add = _drop_off_param(request.query_params.get("add"))
    return _loads_page(request, staff, add=add, form=form, studio=studio)


async def start_load(request: Request) -> Response:
    staff, form = await require_staff_post(request)
    console = services(request)
    add = _drop_off_param(form.get("add"))
    typed = StartForm(
        form.get("kiln", ""), form.get("firing_type", ""), form.get("date", ""), test=_test(form)
    )
    kiln, firing_type, day = _item(typed.kiln), _item(typed.firing_type), parse_date(typed.date)

    def refused(error: str, status: int = 400) -> Response:
        typed_with_error = replace(typed, error=error)
        return _loads_page(request, staff, add=add, form=typed_with_error, status=status)

    if day is None:
        return refused(BAD_DATE)
    if kiln is None:
        return refused(PICK_KILN)
    if firing_type is None:
        return refused(PICK_FIRING_TYPE)
    try:
        load = console.start_load(kiln, firing_type, day, staff.member, test=typed.test)
    except UnknownItem, ItemRetired:
        return refused(_item_problem(console.studio(), kiln))
    except Conflict:  # the load's new number was taken first: nothing was saved
        return refused(START_CLASHED, status=409)
    except CommitOutcomeUnknown:
        raise PageError(503, MAYBE_SAVED) from None
    target = f"/console/loads/{load.id}?done=started"
    if add is not None:
        target += f"&add={add}"
    return RedirectResponse(target, status_code=303)


# --- the steps and the firing record, as the load page shows them (#42) --------------------


@dataclass(frozen=True)
class StepForm:
    """A refused step time (`field` "at") or step who (`field` "by") in the Timeline: which
    step, the text typed (kept), and why."""

    step: Step
    typed: str
    error: str
    field: str = "at"


@dataclass(frozen=True)
class RecordForm:
    """A refused "Save firing record": what was typed (kept), each field's message, and the
    message above the form."""

    values: Mapping[str, str]
    errors: Mapping[str, str] = field(default_factory=dict)
    problem: str | None = None
    changed: bool = False  # refused by a `Conflict`: the page also shows the record as stored now


@dataclass(frozen=True)
class DetailsForm:
    """A refused details change: what was typed (kept, to show again) and the message
    shown by its field (`field`: "kiln", "firing_type" or "date")."""

    kiln: str
    firing_type: str
    date: str
    test: bool
    error: str
    field: str


DETAILS_TYPED_MAX = 32  # what a refused details change keeps of a typed date


def _local_input(at: datetime) -> str:
    """`at` as a `datetime-local` field's value, in Austin time: `2026-11-13T12:30`."""
    return at.astimezone(STUDIO_TZ).strftime("%Y-%m-%dT%H:%M")


def parse_local_time(raw: str) -> datetime | None:
    """A `datetime-local` field's `YYYY-MM-DDTHH:MM` as a naive Austin wall time, or None
    for anything malformed or that has no instant (the page says "Enter a date and time.").
    The domain refuses a year that is a typo (`StepTimeTooEarly`)."""
    if not _LOCAL_TIME.fullmatch(raw):
        return None
    try:
        local = datetime.fromisoformat(raw)
        local.replace(tzinfo=STUDIO_TZ).astimezone(UTC)  # 9999-12-31T23:59 has no UTC instant
    except ValueError, OverflowError:
        return None
    return local


def austin_instant(local: datetime) -> datetime | None:
    """A naive Austin wall time as a UTC instant, or None for one the clocks skip (2:30 am
    on a spring-forward day). In the repeated hour of a fall-back day it is the first."""
    at = local.replace(tzinfo=STUDIO_TZ, fold=0).astimezone(UTC)
    if at.astimezone(STUDIO_TZ).replace(tzinfo=None) != local:
        return None
    return at


class LoadEdit(StrEnum):
    """The part of a load's page shown as its form (`?edit=<value>`): "read, then Edit".
    One part at a time; every other part reads as text."""

    DETAILS = "details"
    RECORD = "record"
    NOTE = "note"
    STEP_STARTED = "step-started"
    STEP_FIRING = "step-firing"
    STEP_FIRED = "step-fired"


_STEP_EDITS = {
    Step.STARTED: LoadEdit.STEP_STARTED,
    Step.FIRING: LoadEdit.STEP_FIRING,
    Step.FIRED: LoadEdit.STEP_FIRED,
}


def _editable(edit: LoadEdit, view: LoadView) -> bool:
    """Whether this load's `edit` part can be edited now: the details when the domain says
    they can change (`can_change_details`), the firing record only while it is behind Edit,
    a step only once reached and when its time or who can be changed. A note can be added
    to any load the page shows."""
    match edit:
        case LoadEdit.DETAILS:
            return view.can_change_details
        case LoadEdit.RECORD:
            return _behind_edit(view)
        case LoadEdit.NOTE:
            return True
    step = next(step for step in view.steps if _STEP_EDITS[step.step] is edit)
    return step.can_correct or step.can_change_by


def _edit_param(raw: str | None, view: LoadView) -> LoadEdit | None:
    """The part of the page shown as its form. An unknown value, or one this load can't
    be edited by now (details once firing, a step not reached or that can't be corrected,
    the record while it is not behind Edit), is ignored: the page shows as it is. The raw
    value is never echoed; only the enum's own value reaches the template."""
    try:
        edit = LoadEdit(raw or "")
    except ValueError:
        return None
    return edit if _editable(edit, view) else None


def _step_rows(view: LoadView, refused: StepForm | None, edit: LoadEdit | None) -> list[dict[str, Any]]:
    """The status steps (done, current, next, later) and the timeline's lines: a reached
    step's line is in edit when `?edit=` names it or its form was refused."""
    rows = []
    for step in view.steps:
        mine = refused if refused is not None and refused.step is step.step else None
        time = mine if mine is not None and mine.field == "at" else None
        who = mine if mine is not None and mine.field == "by" else None
        rows.append(
            {
                "view": step,
                "state": step.state.value,
                "edit": _STEP_EDITS[step.step].value,
                # An Edit link's fragment is the field it opens, so the browser focuses it
                # (autofocus is skipped when the address has a fragment).
                "edit_field": f"step-{step.step.value}-{'at' if step.can_correct else 'by'}",
                "editing": _step_editing(step, mine, edit),
                "prompt": _STEP_PROMPTS[step.step],
                "when": austin_time(step.at) if step.at else "",
                "value": time.typed if time else (_local_input(step.at) if step.at else ""),
                "error": time.error if time else None,
                "who_prompt": _STEP_WHO_PROMPTS[step.step],
                "who_value": who.typed if who else (step.by or ""),
                "who_error": who.error if who else None,
            }
        )
    return rows


def _step_editing(step: StepView, refused: StepForm | None, edit: LoadEdit | None) -> bool:
    if not step.reached or not (step.can_correct or step.can_change_by):
        return False
    return refused is not None or edit is _STEP_EDITS[step.step]


READOUT_TILES = ("cone", "speed", "firing_time", "max_temp_f", "cost", "percent_full")
"""The readout's large tiles; every other field but the witness cones goes on its line below."""
READOUT_LINE = tuple(f for f in RECORD_FIELDS if f not in READOUT_TILES and f not in WITNESS_CONES)


def _suggested(view: LoadView) -> dict[str, int]:
    """The firing numbers the form suggests: each the record doesn't hold yet."""
    names = ("firing_number", "all_time_number")
    return {
        name: number
        for name, number in zip(names, view.suggested, strict=True)
        if number is not None and not view.record_fields.get(name)
    }


def _behind_edit(view: LoadView) -> bool:
    """A fired load's recorded firing reads as text with an Edit, unless a suggested
    firing number is still waiting to be saved: then the form stays open."""
    recorded = view.load.record != EMPTY_RECORD
    return recorded and view.load.status is LoadStatus.FIRED and not _suggested(view)


def _record_context(
    view: LoadView, refused: RecordForm | None, studio: Studio, *, editing: bool = False
) -> dict[str, Any]:
    """The readout of the saved record and the record form. The form stays open while the
    load is loading or firing; once it is fired, a recorded firing shows as the readout with
    an Edit that swaps it for the form (`editing`, or a refused save), unless a
    suggested firing number is still waiting to be saved. After a
    `Conflict` (`changed`), the readout shows the record as it is stored now, whatever the
    state, so the next save, sent with the load's new version, replaces it only once staff
    have seen it. The form holds the values typed (after a refusal) or stored, the numbers
    suggested while the record has none, and every bound from `domain.limits`."""
    values = dict(refused.values if refused else view.record_fields)

    def cone_name(id: ItemId) -> str:
        return item_name(studio, CatalogList.CONES, id)

    changed = refused is not None and refused.changed
    recorded = view.load.record != EMPTY_RECORD
    suggested: set[str] = set()
    if refused is None:
        for name, number in _suggested(view).items():
            values[name] = str(number)
            suggested.add(name)
    behind_edit = _behind_edit(view)
    form_open = not behind_edit or refused is not None or editing
    shown = record_shown(view.load.record, cone_name)
    if "speed" in shown:
        shown["speed"] = shown["speed"].capitalize()  # as the speed choices show it
    return {
        "fields": values,
        "no_cone": {name for name in WITNESS_CONES if is_no_cone(values.get(name, ""))},
        "errors": refused.errors if refused else {},
        "problem": refused.problem if refused else None,
        "changed": changed,
        "readout": recorded and (changed or not form_open),
        "behind_edit": behind_edit,  # the form is behind "Edit firing record"
        "open": behind_edit and form_open,  # ... and swapped in, with a Cancel
        "shown": shown,
        "bends": cone_bends(view.load.record),
        "bend_range": CONE_READING_RANGE,
        "tiles": READOUT_TILES,
        "line": READOUT_LINE,
        "labels": RECORD_LABELS,
        "suggested": suggested,
        "whole": WHOLE_RANGES,
        "cone_reading_max": CONE_READING_TEXT_MAX,
        "firing_time_max": FIRING_TIME_TEXT_MAX,
        "cost_max": COST_TEXT_MAX,
        "cone_options": [
            (cone.id, f"{cone.name} (retired)" if cone.retired else cone.name) for cone in view.cones
        ],
        "speed_options": [(speed.value, speed.value.capitalize()) for speed in Speed],
        "witness": WITNESS_CONES,
        "no_cone_suffix": NO_CONE_SUFFIX,
    }


def posted_record(form: Mapping[str, str]) -> dict[str, str]:
    """The record's fields from the posted form; a ticked "No cone" box sends `none` for its
    witness cone, whatever the number field holds."""
    values = {name: form.get(name, "") for name in RECORD_FIELDS}
    for name in WITNESS_CONES:
        if form.get(name + NO_CONE_SUFFIX) == "1":
            values[name] = NO_CONE.value
    return values


# --- GET /console/loads/{load} -------------------------------------------------------------


@dataclass(frozen=True)
class AddState:
    """The add field as the page shows it: the typed text, what a name search found, and a
    firing-type mismatch waiting for "Add anyway"."""

    text: str = field(default="", repr=False)  # often part of a name: never logged
    found: Found | None = None
    mismatch: FiringTypeMismatch | None = None
    mismatch_id: DropOffId | None = None
    error: str | None = None
    detail: str | None = None


def _member_row(drop_off: DropOff) -> dict[str, Any]:
    return {
        "drop_off": drop_off,
        "name": drop_off.contact.name if drop_off.contact else "Closed",
        "thumb": f"/console/drop-offs/{drop_off.id}/photos/1/thumb"
        if drop_off.contact and drop_off.photos
        else None,
    }


def _load_page(
    request: Request,
    staff: Staff,
    view: LoadView,
    *,
    all_types: bool = False,
    notice: str | None = None,
    problem: str | None = None,
    add: AddState | None = None,
    prefill: str = "",
    confirm_fire: bool = False,
    confirm_delete: bool = False,
    delete_error: str | None = None,
    record: RecordForm | None = None,
    step_form: StepForm | None = None,
    note_form: NoteForm | None = None,
    details_form: DetailsForm | None = None,
    confirm_remove: NoteId | None = None,
    note_notice: str | None = None,
    ticked: frozenset[DropOffId] = frozenset(),
    edit: LoadEdit | None = None,
    waiting_open: bool = False,
    confirm_late: DropOffId | None = None,
    late_question: str | None = None,
    status: int = 200,
) -> Response:
    """The load's page. `edit` is the part shown as its form; a refused form (`record`,
    `step_form`, `note_form`, `details_form`) opens its own part instead. A refused details
    change on a load whose details can no longer change says why above instead.

    The waiting tray is open while loading; on a firing or fired load it folds to a count
    unless `waiting_open` and the view read its rows (`waiting_listed`). `confirm_late` asks "Add
    AC-264 to L-21?" for a firing load, with `late_question` (`AddWhileFiring`'s
    message). An add refused on a load with no add field (firing)
    says why above."""
    console = services(request)
    studio = console.studio()
    load = view.load
    loading = load.status is LoadStatus.LOADING
    if add is not None and add.error is not None and not loading:
        problem = add.error if add.detail is None else f"{add.error} {add.detail}"
        add = replace(add, error=None, detail=None)
    if details_form is not None:
        edit = LoadEdit.DETAILS
        if not view.can_change_details:
            problem, details_form = details_form.error, None
    if edit is not None and (not _editable(edit, view) or record or step_form or note_form):
        edit = None
    try:
        note_rows = console.load_notes(load.id)
    except NotFound:
        raise _load_not_found(load.id) from None
    emails = []
    attention = {email.drop_off_id for email in view.needing_attention}
    for drop_off in view.members:
        email = view.emails.get(drop_off.id)
        emails.append(
            {
                "id": drop_off.id,
                "state": email_status(email) if email is not None else "No email",
                "retry": drop_off.id in attention,
            }
        )
    mismatch = add.mismatch if add else None
    late = accepts_late_drop_offs(load)
    # Open only on rows the view read: a firing or fired load's are read only when asked.
    tray_open = view.waiting_listed and (loading or waiting_open)
    context: dict[str, Any] = {
        "tab": "loads",
        "view": view,
        "load": load,
        "title": load_title(studio, load),
        "firing_name": item_name(studio, CatalogList.FIRING_TYPES, load.firing_type),
        "started": austin_time(load.started_at),
        "load_day": austin_day(load.date),
        "fired_on": austin_time(load.fired_at) if load.fired_at else "",
        "loading": loading,
        "firing": load.status is LoadStatus.FIRING,
        "fired": load.status is LoadStatus.FIRED,
        "steps": _step_rows(view, step_form, edit),
        "edit": edit.value if edit else None,
        "edits": {part.name.lower(): part.value for part in LoadEdit},  # `edits.details`, ...
        "step_states": {state.name.lower(): state.value for state in StepState},  # `step_states.next`, ...
        "details": _details_context(load, details_form),
        # The first field of a part opened by its Edit takes the focus; a refusal's own
        # message or field takes it otherwise, and the add field only when nothing does.
        "focus_edit": edit is not None and problem is None,
        "focus_add": edit is None
        and record is None
        and step_form is None
        and note_form is None
        and confirm_remove is None
        and not confirm_delete,
        "recent_weeks": RECENT_LOADS.days // 7,
        "staff_choices": console.staff_choices(load, view.history, staff.member),
        "record": _record_context(view, record, studio, editing=edit is LoadEdit.RECORD),
        "history": [(austin_time(e.at), e.by, e.what) for e in view.history],
        "members": [_member_row(d) for d in view.members],
        "kilns": _choices(studio, CatalogList.KILNS, load.kiln),
        "firing_types": _choices(studio, CatalogList.FIRING_TYPES, load.firing_type),
        "waiting": view.waiting,
        # Not `waiting_count`: the layout's Waiting tab reads that one, for every waiting drop-off.
        "tray_count": view.waiting_count,
        "tray_open": tray_open,
        # What an Edit or Cancel link keeps of the page's query: the waiting list as shown,
        # and a firing or fired load's tray open.
        "keep": "&".join(
            part for part, kept in (("all=1", all_types), ("waiting=open", tray_open and not loading)) if kept
        ),
        "late": late,  # the tray's rows add after a confirm ("Add to L-21…")
        "confirm_late": confirm_late if late else None,
        "late_question": late_question if late else None,  # `AddWhileFiring`'s own message
        "late_mismatch": mismatch is not None and late,
        "next_load": _next_load(studio, load),
        "ticked": ticked,  # a refused "Add selected" keeps its boxes ticked
        "all_types": all_types,
        "emails": emails,
        "notice": notice,
        "problem": problem,
        "add": add or AddState(text=prefill),
        "mismatch_names": (
            item_name(studio, CatalogList.FIRING_TYPES, mismatch.drop_off_firing_type),
            item_name(studio, CatalogList.FIRING_TYPES, mismatch.load_firing_type),
        )
        if mismatch
        else None,
        "confirm_fire": confirm_fire and load.status is LoadStatus.FIRING,
        "confirm_delete": confirm_delete and view.can_delete,
        "delete_error": delete_error,
        "query_max": QUERY_MAX,
        "notes": section_context(
            studio, note_rows, note_form, confirm_remove, note_notice, editing=edit is LoadEdit.NOTE
        ),
    }
    return render(request, "console/load.html", context, staff, status=status)


def _next_load(studio: Studio, load: Load) -> dict[str, str] | None:
    """A fired load's "Start the next Bisque load": its kiln and firing type, while both are
    active; None otherwise (the page offers plain "Start a load")."""
    if load.status is not LoadStatus.FIRED:
        return None
    kiln = _active_param(studio, CatalogList.KILNS, load.kiln)
    firing_type = _active_param(studio, CatalogList.FIRING_TYPES, load.firing_type)
    if not kiln or not firing_type:
        return None
    return {"kiln": kiln, "firing_type": firing_type}


def _details_context(load: Load, refused: DetailsForm | None) -> dict[str, Any]:
    """The details form's values: as typed after a refusal, with the message by its
    field, or as stored."""
    if refused is not None:
        return {
            "kiln": refused.kiln,
            "firing_type": refused.firing_type,
            "date": refused.date,
            "test": refused.test,
            "error": refused.error,
            "field": refused.field,
        }
    return {
        "kiln": load.kiln,
        "firing_type": load.firing_type,
        "date": load.date.isoformat(),
        "test": load.test,
        "error": None,
        "field": None,
    }


def load_page_for(
    request: Request,
    staff: Staff,
    id: LoadId,
    *,
    problem: str | None = None,
    note_form: NoteForm | None = None,
    confirm_remove: NoteId | None = None,
    status: int = 200,
) -> Response:
    """The load as it is now, for the note pages: with the note form as typed, a remove
    waiting for "Yes", or a refusal above."""
    view = _view(request, id)
    return _load_page(
        request,
        staff,
        view,
        problem=problem,
        note_form=note_form,
        confirm_remove=confirm_remove,
        status=status,
    )


def _view(request: Request, id: LoadId, *, all_types: bool = False, waiting_open: bool = False) -> LoadView:
    """The load. A firing or fired load's waiting list is read row by row only when the
    page opens it (`waiting_open`); otherwise the folded tray asks the store only for a
    count, so no waiting drop-off is returned and no name is passed to the page."""
    try:
        return services(request).view_load(id, all_firing_types=all_types, waiting_rows=waiting_open)
    except NotFound:
        raise _load_not_found(id) from None


async def load_page(request: Request) -> Response:
    staff = require_staff(request)
    id = load_id(request)
    all_types = request.query_params.get("all") == "1"
    waiting_open = request.query_params.get("waiting") == "open"  # anything else is ignored
    view = _view(request, id, all_types=all_types, waiting_open=waiting_open)
    done = request.query_params.get("done", "")
    notice = None
    if done in DONE:
        about = _drop_off_param(request.query_params.get("id"))
        if done == "added-many":
            count = request.query_params.get("count", "")
            if count.isascii() and count.isdigit() and len(count) <= 2 and 0 < int(count) <= LOAD_CAPACITY:
                notice = DONE[done].format(count=_drop_offs(int(count)))
        elif "{id}" not in DONE[done]:
            notice = DONE[done]
        elif about is not None:
            notice = DONE[done].format(id=about)
    prefill = ""
    add = _drop_off_param(request.query_params.get("add"))
    if add is not None and view.load.status is LoadStatus.LOADING:
        prefill = str(add)
    return _load_page(
        request,
        staff,
        view,
        all_types=all_types,
        notice=notice,
        prefill=prefill,
        note_notice=NOTE_DONE.get(done),
        edit=_edit_param(request.query_params.get("edit"), view),
        waiting_open=waiting_open,
    )


def _done(
    id: LoadId,
    word: str,
    drop_off: DropOffId | None = None,
    *,
    all_types: bool = False,
    count: int | None = None,
    fragment: str = "",
    waiting_open: bool = False,
) -> Response:
    target = f"/console/loads/{id}?done={word}"
    if count is not None:
        target += f"&count={count}"
    if drop_off is not None:
        target += f"&id={drop_off}"
    if all_types:
        target += "&all=1"  # no fragment by default: the add field keeps its focus and the notice shows
    if waiting_open:
        target += "&waiting=open"  # a firing load's tray stays open for the next missed drop-off
    if fragment:
        target += f"#{fragment}"
    return RedirectResponse(target, status_code=303)


def _refused(
    request: Request,
    staff: Staff,
    id: LoadId,
    *,
    problem: str | None = None,
    add: AddState | None = None,
    status: int = 400,
    all_types: bool = False,
    ticked: frozenset[DropOffId] = frozenset(),
    edit: LoadEdit | None = None,
    waiting_open: bool = False,
) -> Response:
    """The load as it is now, with the refusal; nothing was stored. `edit` reopens the
    refused part's form, if the load can still be edited that way; `waiting_open` keeps a
    firing or fired load's waiting tray open."""
    view = _view(request, id, all_types=all_types, waiting_open=waiting_open)
    return _load_page(
        request,
        staff,
        view,
        all_types=all_types,
        problem=problem,
        add=add,
        ticked=ticked,
        edit=edit,
        waiting_open=waiting_open,
        status=status,
    )


def _conflicted(
    request: Request,
    staff: Staff,
    id: LoadId,
    conflict: Conflict,
    *,
    edit: LoadEdit | None = None,
    all_types: bool = False,
    waiting_open: bool = False,
) -> Response:
    problem = _conflict_text(conflict, id)
    return _refused(
        request,
        staff,
        id,
        problem=problem,
        status=409,
        edit=edit,
        all_types=all_types,
        waiting_open=waiting_open,
    )


# --- POST .../add and .../remove -----------------------------------------------------------


def _not_waiting_detail(request: Request, drop_off_id: DropOffId) -> str | None:
    """For a fired drop-off, "Fired in Vulcan on Nov 9.", from the records, never from the
    error's message."""
    console = services(request)
    try:
        view = console.view_drop_off(drop_off_id)
    except NotFound:
        return None
    drop_off, load = view.drop_off, view.load
    if drop_off.state is not DropOffState.FIRED or load is None or drop_off.fired_at is None:
        return None
    kiln = item_name(console.studio(), CatalogList.KILNS, load.kiln)
    day = drop_off.fired_at.astimezone(STUDIO_TZ).date()
    return f"Fired in {kiln} on {austin_day(day).split(' ', 1)[1]}."


def _add_by_name(
    request: Request, staff: Staff, id: LoadId, text: str, *, all_types: bool, waiting_open: bool
) -> Response:
    """A name (or a blank) in the add field: the waiting drop-offs it matches, each with its
    own Add. A firing load answers the same way, from a stale page, in its opened tray, so a
    name and an ID both lead to the late add's confirm; a fired one refuses it above."""
    console = services(request)
    current = _view(request, id, all_types=all_types, waiting_open=waiting_open)
    if accepts_late_drop_offs(current.load) and not waiting_open:
        waiting_open = True
        current = _view(request, id, all_types=all_types, waiting_open=True)
    if not accepts_late_drop_offs(current.load):
        try:
            require_loading(current.load)  # a stale page: the add field is gone
        except LoadNotLoading as refused:
            return _load_page(
                request,
                staff,
                current,
                problem=refused.message,
                status=400,
                all_types=all_types,
                waiting_open=waiting_open,
            )
    if not text.strip():
        return _load_page(
            request,
            staff,
            current,
            add=AddState(error=TYPE_SOMETHING),
            status=400,
            all_types=all_types,
            waiting_open=waiting_open,
        )
    found = console.find_drop_offs(text, waiting_only=True)
    if not found.rows:
        state = AddState(text=text, error=NO_MATCH)
        return _load_page(
            request, staff, current, add=state, status=400, all_types=all_types, waiting_open=waiting_open
        )
    return _load_page(
        request,
        staff,
        current,
        add=AddState(text=text, found=found),
        all_types=all_types,
        waiting_open=waiting_open,
    )


async def add_to_load(request: Request) -> Response:
    """Add one drop-off, by ID or name. A firing load takes it only after "Add AC-264 to
    L-21?" (`while_firing=1`, sent by that confirm's "Yes"); `confirm=1` is "Add anyway"
    for another firing type. Both are parsed whole: anything else is not a yes."""
    staff, form = await require_staff_post(request)
    id = load_id(request)
    console = services(request)
    text = form.get("drop_off", "")[:QUERY_MAX]
    confirmed = form.get("confirm") == "1"
    while_firing = form.get("while_firing") == "1"
    all_types = form.get("all") == "1"  # the waiting list stays as it was shown
    waiting_open = form.get("waiting") == "open"  # ... and a firing or fired load's tray stays open
    query = parse_query(text)
    if query.id is None:
        return _add_by_name(request, staff, id, text, all_types=all_types, waiting_open=waiting_open)
    drop_off_id = query.id
    try:
        console.add_to_load(
            id, drop_off_id, confirmed=confirmed, staff=staff.member, while_firing=while_firing
        )
    except NotFound as missing:
        if isinstance(missing.id, LoadId):
            raise _load_not_found(id) from None
        return _refused(
            request,
            staff,
            id,
            add=AddState(text=text, error=NO_MATCH),
            all_types=all_types,
            waiting_open=waiting_open,
        )
    except FiringTypeMismatch as mismatch:
        state = AddState(text=text, mismatch=mismatch, mismatch_id=drop_off_id)
        view = _view(request, id, all_types=all_types, waiting_open=waiting_open)
        if not accepts_late_drop_offs(view.load):  # marked fired since: nothing to confirm
            try:
                require_loading(view.load)
            except LoadNotLoading as refused:
                return _load_page(
                    request,
                    staff,
                    view,
                    all_types=all_types,
                    waiting_open=waiting_open,
                    problem=refused.message,
                    status=400,
                )
        return _load_page(
            request, staff, view, add=state, status=409, all_types=all_types, waiting_open=waiting_open
        )
    except NotWaiting as refused:
        detail = _not_waiting_detail(request, drop_off_id)
        state = AddState(text=text, error=refused.message, detail=detail)
        return _refused(request, staff, id, add=state, all_types=all_types, waiting_open=waiting_open)
    except (AlreadyInLoad, LoadFull) as refused:
        return _refused(
            request,
            staff,
            id,
            add=AddState(text=text, error=refused.message),
            all_types=all_types,
            waiting_open=waiting_open,
        )
    except AddWhileFiring as asked:  # "Add AC-264 to L-21?", with the tray open behind it
        view = _view(request, id, all_types=all_types, waiting_open=True)
        if not accepts_late_drop_offs(view.load):  # marked fired since: nothing to confirm
            try:
                require_loading(view.load)
            except LoadNotLoading as refused:
                return _load_page(
                    request,
                    staff,
                    view,
                    all_types=all_types,
                    waiting_open=True,
                    problem=refused.message,
                    status=400,  # as every other `LoadNotLoading` here (`_refused`)
                )
        return _load_page(
            request,
            staff,
            view,
            all_types=all_types,
            waiting_open=True,
            confirm_late=asked.drop_off_id,
            late_question=asked.message,
            status=409,
        )
    except LoadNotLoading as refused:  # the add field is gone once fired: say it above
        return _refused(
            request, staff, id, problem=refused.message, all_types=all_types, waiting_open=waiting_open
        )
    except Conflict as conflict:
        return _conflicted(request, staff, id, conflict, all_types=all_types, waiting_open=waiting_open)
    except CommitOutcomeUnknown:
        raise PageError(503, MAYBE_SAVED) from None
    return _done(
        id,
        "added",
        drop_off_id,
        all_types=all_types,
        fragment="load" if while_firing else "",
        waiting_open=waiting_open,
    )


async def add_many_to_load(request: Request) -> Response:
    """ "Add selected" in the waiting list: every ticked drop-off, or none. A different
    firing type than the load's is refused here (nothing is added); it is added on its own."""
    staff, form = await require_staff_post(request, max_fields=BULK_FORM_FIELDS_MAX)
    id = load_id(request)
    console = services(request)
    all_types = form.get("all") == "1"
    ids = [_drop_off_param(raw) for raw in form.getlist("drop_off")]
    if any(drop_off is None for drop_off in ids):
        raise PageError(400)
    wanted = [drop_off for drop_off in ids if drop_off is not None]
    ticked = frozenset(wanted)
    if not wanted:
        view = _view(request, id, all_types=all_types)
        try:
            require_loading(view.load)  # a stale page: there is no waiting list to tick in
        except LoadNotLoading as refused:
            return _load_page(request, staff, view, all_types=all_types, problem=refused.message, status=400)
        return _load_page(request, staff, view, all_types=all_types, problem=TICK_SOMETHING, status=400)
    try:
        console.add_many_to_load(id, wanted, staff=staff.member)
    except NotFound as missing:
        if isinstance(missing.id, LoadId):
            raise _load_not_found(id) from None
        return _refused(request, staff, id, problem=missing.message, all_types=all_types, ticked=ticked)
    except FiringTypeMismatch as mismatch:
        studio = console.studio()
        problem = MIXED_TYPES.format(
            id=mismatch.drop_off_id,
            drop_off=item_name(studio, CatalogList.FIRING_TYPES, mismatch.drop_off_firing_type),
            load=item_name(studio, CatalogList.FIRING_TYPES, mismatch.load_firing_type),
        )
        return _refused(request, staff, id, problem=problem, status=409, all_types=all_types, ticked=ticked)
    except LoadFull:
        problem = TOO_MANY.format(count=_drop_offs(len(ticked)), capacity=LOAD_CAPACITY)
        return _refused(request, staff, id, problem=problem, all_types=all_types, ticked=ticked)
    except (AlreadyInLoad, NotWaiting) as refused:
        problem = refused.message + NOTHING_ADDED
        return _refused(request, staff, id, problem=problem, all_types=all_types, ticked=ticked)
    except LoadNotLoading as refused:
        return _refused(request, staff, id, problem=refused.message, all_types=all_types, ticked=ticked)
    except Conflict as conflict:
        problem = _conflict_text(conflict, id)
        return _refused(request, staff, id, problem=problem, status=409, all_types=all_types, ticked=ticked)
    except CommitOutcomeUnknown:
        raise PageError(503, MAYBE_SAVED) from None
    return _done(
        id, "added-many", all_types=all_types, count=len(ticked)
    )  # the use case adds each repeat once, as `ticked` does)


async def remove_from_load(request: Request) -> Response:
    staff, form = await require_staff_post(request)
    id = load_id(request)
    drop_off_id = _drop_off_param(form.get("drop_off"))
    if drop_off_id is None:
        raise PageError(400)
    try:
        services(request).remove_from_load(id, drop_off_id, staff.member)
    except NotFound as missing:
        if isinstance(missing.id, LoadId):
            raise _load_not_found(id) from None
        return _refused(request, staff, id, problem=missing.message)
    except (LoadNotLoading, NotInLoad) as refused:
        return _refused(request, staff, id, problem=refused.message)
    except Conflict as conflict:
        return _conflicted(request, staff, id, conflict)
    except CommitOutcomeUnknown:
        raise PageError(503, MAYBE_SAVED) from None
    return _done(id, "removed", drop_off_id)


# --- POST .../edit -------------------------------------------------------------------------


async def change_load(request: Request) -> Response:
    """The load's details. A refusal reopens the form with what was typed and the message
    by its field, while the load is still loading; a conflict shows the load as it is
    now, with the form, and says so above."""
    staff, form = await require_staff_post(request)
    id = load_id(request)
    console = services(request)
    posted = {name: form.get(name, "") for name in ("kiln", "firing_type", "date")}
    test = _test(form)
    kiln, firing_type, day = _item(posted["kiln"]), _item(posted["firing_type"]), parse_date(posted["date"])
    # Checked whole; only what a refusal keeps to show again is cut, an item's ID to its
    # longest so its option stays selected.
    typed = {
        "kiln": posted["kiln"][:ITEM_ID_MAX],
        "firing_type": posted["firing_type"][:ITEM_ID_MAX],
        "date": posted["date"][:DETAILS_TYPED_MAX],
    }
    version = form_version(form)

    def refused(error: str, field: str) -> Response:
        kept = DetailsForm(typed["kiln"], typed["firing_type"], typed["date"], test, error, field)
        return _load_page(request, staff, _view(request, id), details_form=kept, status=400)

    if day is None:
        return refused(BAD_DATE, "date")
    if kiln is None:
        return refused(PICK_KILN, "kiln")
    if firing_type is None:
        return refused(PICK_FIRING_TYPE, "firing_type")
    try:
        console.change_load(id, kiln, firing_type, day, version, staff.member, test=test)
    except NotFound:
        raise _load_not_found(id) from None
    except UnknownItem, ItemRetired:
        current = _view(request, id).load
        problem = _item_problem(console.studio(), kiln, current.kiln)
        return refused(problem, "kiln" if problem == PICK_KILN else "firing_type")
    except FiringTypeLocked as wrong:
        return refused(wrong.message, "firing_type")
    except TooManyNotesToMove as wrong:  # only a new kiln moves the notes
        return refused(wrong.message, "kiln")
    except LoadNotLoading as wrong:  # a stale page: the form is gone, so it says so above
        return _refused(request, staff, id, problem=wrong.message)
    except Conflict as conflict:
        return _conflicted(request, staff, id, conflict, edit=LoadEdit.DETAILS)
    except CommitOutcomeUnknown:
        raise PageError(503, MAYBE_SAVED) from None
    return _done(id, "changed")


# --- POST .../start-firing and .../fire ----------------------------------------------------


async def start_firing(request: Request) -> Response:
    staff, form = await require_staff_post(request)
    id = load_id(request)
    try:
        services(request).start_firing(id, form_version(form), staff.member)
    except NotFound:
        raise _load_not_found(id) from None
    except (EmptyLoad, WrongLoadStatus) as refused:
        return _refused(request, staff, id, problem=refused.message)
    except Conflict as conflict:
        return _conflicted(request, staff, id, conflict)
    except CommitOutcomeUnknown:
        raise PageError(503, MAYBE_SAVED) from None
    return _done(id, "firing")


async def mark_fired(request: Request) -> Response:
    """Asks first: without `confirm=1` the page shows "Mark L-4 fired?" and changes
    nothing, so a double tap on "Start firing" can't email everyone."""
    staff, form = await require_staff_post(request)
    id = load_id(request)
    version = form_version(form)
    if form.get("confirm") != "1":
        view = _view(request, id)
        try:
            require_firing(view.load)
        except (AlreadyFired, WrongLoadStatus) as refused:
            return _load_page(request, staff, view, problem=refused.message, status=400)
        return _load_page(request, staff, view, confirm_fire=True)
    try:
        services(request).mark_fired(id, version, staff.member)
    except NotFound:
        raise _load_not_found(id) from None
    except (AlreadyFired, WrongLoadStatus) as refused:
        return _refused(request, staff, id, problem=refused.message)
    except Conflict as conflict:
        return _conflicted(request, staff, id, conflict)
    except CommitOutcomeUnknown:
        raise PageError(503, MAYBE_SAVED) from None
    return _done(id, "fired")


# --- POST .../emails/{drop_off}/retry ------------------------------------------------------


async def retry_email(request: Request) -> Response:
    staff, _ = await require_staff_post(request)
    id = load_id(request)
    drop_off_id = _drop_off_param(request.path_params["drop_off"])
    if drop_off_id is None:
        raise PageError(404)
    view = _view(request, id)
    if drop_off_id not in view.load.members:
        raise PageError(404, f"{drop_off_id} isn't in load {id}.")
    try:
        services(request).retry_email(drop_off_id, EmailKind.READY, "", staff.member)
    except NotFound:
        raise PageError(404) from None
    except EmailNotRetryable as refused:
        return _refused(request, staff, id, problem=refused.message)
    except Conflict as conflict:
        return _conflicted(request, staff, id, conflict)
    except CommitOutcomeUnknown:
        raise PageError(503, MAYBE_SAVED) from None
    return _done(id, "retried", drop_off_id)


# --- POST .../delete -----------------------------------------------------------------------


async def delete_load(request: Request) -> Response:
    """Asks first and asks hard: without `confirm=1` the page shows "Delete L-4?" and
    changes nothing, and the delete runs only when the load's ID is typed into that
    question exactly, so neither a stray tap nor a reflexive "Yes" deletes a load."""
    staff, form = await require_staff_post(request)
    id = load_id(request)
    version = form_version(form)
    view = _view(request, id)
    try:
        require_deletable(view.load)
    except FiredLoadNotDeletable as refused:
        return _load_page(request, staff, view, problem=refused.message, status=400)
    if form.get("confirm") != "1":
        return _load_page(request, staff, view, confirm_delete=True)
    if form.get("typed_id", "").strip().upper() != str(id):
        error = TYPE_THE_ID.format(id=id)
        return _load_page(request, staff, view, confirm_delete=True, delete_error=error, status=400)
    try:
        services(request).delete_load(id, version, staff.member)
    except NotFound:
        raise _load_not_found(id) from None
    except (FiredLoadNotDeletable, TooManyNotesToMove) as refused:
        return _refused(request, staff, id, problem=refused.message)
    except Conflict as conflict:
        return _conflicted(request, staff, id, conflict)
    except CommitOutcomeUnknown:
        raise PageError(503, MAYBE_SAVED) from None
    return RedirectResponse(f"/console/loads?done=deleted&load={id}", status_code=303)


# --- POST .../record, .../steps/{step}/time (#42) and .../steps/{step}/by --------------------


async def save_record(request: Request) -> Response:
    """The firing record, on a loading, firing or fired load: it changes nothing else."""
    staff, form = await require_staff_post(request)
    id = load_id(request)
    version = form_version(form)
    values = posted_record(form)
    try:
        services(request).save_firing_record(id, values, version, staff.member)
    except NotFound:
        raise _load_not_found(id) from None
    except InvalidRecord as refused:
        typed = RecordForm(values, refused.errors, refused.message)
        return _load_page(request, staff, _view(request, id), record=typed, status=422)
    except Conflict:
        typed = RecordForm(values, problem=CHANGED_ELSEWHERE, changed=True)
        return _load_page(request, staff, _view(request, id), record=typed, status=409)
    except CommitOutcomeUnknown:
        raise PageError(503, MAYBE_SAVED) from None
    return _done(id, "record")


def _stored_step_time(request: Request, id: LoadId, step: Step) -> datetime | None:
    """The step's stored time, to tell a "Save time" with the text unchanged from a change:
    in the repeated hour of a fall-back day the text alone can't say which hour it was."""
    return step_time(_view(request, id).load, step)


def _step(request: Request) -> Step:
    try:
        return Step(request.path_params["step"])
    except ValueError:
        raise PageError(404) from None


async def correct_step_time(request: Request) -> Response:
    """A reached step's time, typed as Austin time; who reached it stays (`change_step_by`)."""
    staff, form = await require_staff_post(request)
    id = load_id(request)
    step = _step(request)
    version = form_version(form)
    typed = form.get("at", "")[:32]

    def refused(error: str, status: int) -> Response:
        view = _view(request, id)
        try:
            require_correctable(view.load, step)
        except StepNotReached as wrong:  # a stale page or a crafted post: no field to show it by
            return _load_page(request, staff, view, problem=wrong.message, status=status)
        return _load_page(request, staff, view, step_form=StepForm(step, typed, error), status=status)

    local = parse_local_time(typed)
    if local is None:
        return refused(BAD_TIME, 422)
    stored = _stored_step_time(request, id, step)
    if stored is not None and _local_input(stored) == typed:
        at: datetime | None = stored  # unchanged at the minute: the stored instant, not a guess
    else:
        at = austin_instant(local)
    if at is None:
        return refused(SKIPPED_TIME, 422)
    try:
        services(request).correct_step_time(id, step, at, version, staff.member)
    except NotFound:
        raise _load_not_found(id) from None
    except StepNotReached as wrong:  # a stale page: the step has no time field to show it by
        return _load_page(request, staff, _view(request, id), problem=wrong.message, status=422)
    except (StepTimeInFuture, StepTimeTooEarly, StepTimeOutOfOrder) as wrong:
        return refused(wrong.message, 422)
    except Conflict:
        return refused(CHANGED_ELSEWHERE, 409)
    except CommitOutcomeUnknown:
        raise PageError(503, MAYBE_SAVED) from None
    return _done(id, "time")


async def change_step_by(request: Request) -> Response:
    """Who did a reached step, picked from the staff who moved a load lately (or the
    viewer): someone may start a load's paperwork while another fills the kiln. The
    step's time stays."""
    staff, form = await require_staff_post(request)
    id = load_id(request)
    step = _step(request)
    version = form_version(form)
    posted = form.get("by", "")  # checked whole against the list; only what is kept is cut
    typed = posted[:STEP_BY_KEPT_MAX]

    def refused(error: str, status: int) -> Response:
        view = _view(request, id)
        if not can_change_step_by(view.load, step):  # a stale page or a crafted post
            stale = StepNotReached(id, step.value, timed=False).message
            return _load_page(request, staff, view, problem=stale, status=status)
        return _load_page(request, staff, view, step_form=StepForm(step, typed, error, "by"), status=status)

    try:
        services(request).change_step_by(id, step, posted, version, staff.member)
    except NotFound:
        raise _load_not_found(id) from None
    except StaffNotListed as wrong:
        return refused(wrong.message, 422)
    except StepNotReached as wrong:
        return refused(wrong.message, 422)
    except Conflict:
        return refused(CHANGED_ELSEWHERE, 409)
    except CommitOutcomeUnknown:
        raise PageError(503, MAYBE_SAVED) from None
    return _done(id, "by")
