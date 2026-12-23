"""The studio's settings (#6), one section at a time at `/console/settings/<section>`: the
studio's lists (each with its active and retired items, and kilns' firing counts and new
elements, firing types' default programs, #42, and clay bodies' statuses, #79), emails and
pickup (the sending address, the test email, the cap on received emails, the pickup window
and hours), and the change history. `/console/settings` goes to kilns. Kilns, firing types
and clay bodies show their counts, default programs and statuses as columns; one Edit per
row (`?edit=<item>`) swaps that row for its forms.

The domain decides every rule (an address only at asmbly.org, the window's range, unique
names, retire before delete, a used item kept) and the use cases log every change by
username and item ID. A page never logs the address or the hours text, and puts no typed
value in a URL.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import timedelta
from enum import StrEnum
from typing import Any
from urllib.parse import urlencode

from starlette.requests import Request
from starlette.responses import RedirectResponse, Response

from asmbly_ceramics.domain.errors import (
    DuplicateItem,
    InvalidRecord,
    InvalidSetting,
    ItemInUse,
    NoStaffEmail,
    SendingAddressOutsideAsmbly,
    TestEmailFailed,
    UnknownItem,
)
from asmbly_ceramics.domain.firing import RECORD_LABELS, WHOLE_RANGES, Program, Speed
from asmbly_ceramics.domain.ids import ItemId, is_item_id
from asmbly_ceramics.domain.limits import (
    EMAIL_MAX,
    FIRING_NUMBER_MAX,
    HOURS_TEXT_MAX,
    ITEM_NAME_MAX,
    PICKUP_WINDOW_MAX,
    PICKUP_WINDOW_MIN,
    RECEIVED_CAP_WINDOW,
    RECEIVED_EMAILS_PER_DAY_MAX,
    RECEIVED_EMAILS_PER_DAY_MIN,
    STUDIO_TZ,
)
from asmbly_ceramics.domain.studio import (
    Approval,
    CatalogItem,
    CatalogList,
    SettingChange,
    Studio,
    approval_label,
    can_delete_item,
    describe_program,
    kind_name,
    nameable_cones,
)
from asmbly_ceramics.mail.compose import austin_date, austin_time
from asmbly_ceramics.ports.records import BadCursor, CommitOutcomeUnknown, Conflict
from asmbly_ceramics.ports.staff import StaffMember
from asmbly_ceramics.use_cases.settings import HISTORY_PAGE as HISTORY_PAGE  # 50 a page, one constant
from asmbly_ceramics.use_cases.settings import StudioView
from asmbly_ceramics.web.console.auth import require_staff, require_staff_post
from asmbly_ceramics.web.console.common import Staff, form_version, render, services
from asmbly_ceramics.web.errors import PageError

LISTS = {
    "kilns": CatalogList.KILNS,
    "firing-types": CatalogList.FIRING_TYPES,
    "glaze-types": CatalogList.GLAZE_TYPES,
    "reasons": CatalogList.REASONS,
    "cones": CatalogList.CONES,
    "clay-bodies": CatalogList.CLAY_BODIES,
}
SLUGS = {which: slug for slug, which in LISTS.items()}
TITLES = {
    CatalogList.KILNS: "Kilns",
    CatalogList.FIRING_TYPES: "Firing types",
    CatalogList.GLAZE_TYPES: "Glaze types",
    CatalogList.REASONS: "Rejection reasons",
    CatalogList.CONES: "Cones",
    CatalogList.CLAY_BODIES: "Clay bodies",
}
# The domain's names for one item, but "Add rejection reason": the section's add button
# names the whole thing, where a domain message about a reason doesn't need to.
NOUNS = {which: kind_name(which) for which in CatalogList} | {CatalogList.REASONS: "rejection reason"}


class Section(StrEnum):
    """A settings section, at `/console/settings/<value>`. The six lists' values are
    `LISTS`'s keys, so each list's section and its POST paths share one slug."""

    KILNS = "kilns"
    FIRING_TYPES = "firing-types"
    GLAZE_TYPES = "glaze-types"
    REASONS = "reasons"
    CONES = "cones"
    CLAY_BODIES = "clay-bodies"
    EMAILS = "emails"
    HISTORY = "history"


class View(StrEnum):
    """A list section's items: the active ones (the default) or the retired ones."""

    ACTIVE = "active"
    RETIRED = "retired"


SECTION_TITLES = {Section(SLUGS[which]): title for which, title in TITLES.items()} | {
    Section.EMAILS: "Emails and pickup",
    Section.HISTORY: "Change history",
}
NAV_GROUPS = (
    ("Studio lists", tuple(Section(slug) for slug in LISTS)),
    ("Studio", (Section.EMAILS, Section.HISTORY)),
)
FLAGS = {
    CatalogList.FIRING_TYPES: ("needs_glaze_type", "Needs a glaze type"),
    CatalogList.REASONS: ("needs_message", "Needs a message"),
}
FIRST_SECTION = Section.KILNS
NO_SUCH_SECTION = "No such settings section."
CHANGED_ELSEWHERE = "The settings changed while you were working. Here they are now; try again."
MAYBE_SAVED = "That may or may not have been saved. Reload the settings to check before trying again."
TEST_SENT = "A test email is on its way to you from the new address."
DONE = {
    "email": "Email settings saved.",
    "added": "Added.",
    "retired": "Retired.",
    "restored": "Brought back.",
    "deleted": "Deleted.",
    "program": "Default program saved.",
    "counts": "Firing counts saved.",
    "approval": "Status saved.",
    "elements": "New elements recorded. The next firing is number 1.",
}
CHECK_PROGRAM = "Check the default program: the fields marked need fixing."
CHECK_APPROVAL = "Check the status: the form shows what needs fixing."
CHECK_COUNTS = "Check the firing counts: the form shows what needs fixing."
PROGRAM_FIELDS = ("cone", "speed", "preheat_hours", "hold_minutes")
COUNT_FIELDS = ("since_elements", "all_time")
# A clay body's status as its two radio buttons: the posted value and its label. There is
# no "Not set" to choose.
APPROVAL_CHOICES = tuple((approval.value, approval_label(approval)) for approval in Approval)
# The lists whose rows open for edit, each with its own table; the other lists share one.
EDIT_TABLES = {
    CatalogList.KILNS: "console/settings/_kilns_table.html",
    CatalogList.FIRING_TYPES: "console/settings/_firing_types_table.html",
    CatalogList.CLAY_BODIES: "console/settings/_clay_bodies_table.html",
}
# The id of the first field in each edit table's open row (`{item}` is the item's ID):
# the kiln's first count, the firing type's cone ("—", the first of its choices), the
# clay body's "Approved".
EDIT_FIRST_FIELDS = {
    CatalogList.KILNS: "counts-{item}-since_elements",
    CatalogList.FIRING_TYPES: "prog-{item}-cone",
    CatalogList.CLAY_BODIES: f"approval-{{item}}-{Approval.APPROVED.value}",
}
CONFIRM_ELEMENTS = "elements"  # `?confirm=elements`: "New elements fitted…" asks first


@dataclass(frozen=True)
class EmailForm:
    """The emails and pickup section's form as typed; staff-typed text is never logged."""

    sending_address: str = field(default="", repr=False)
    pickup_window_days: str = ""
    pickup_hours_text: str = field(default="", repr=False)
    received_emails_per_day: str = ""
    error_field: str | None = None
    error: str | None = None


@dataclass(frozen=True)
class ListForm:
    """A list's add form as typed, after a refusal or a `Conflict`; `flag` is its "Needs a
    glaze type" or "Needs a message" box, `approval` a clay body's status, and
    `error_field` the field the message is about ("name" or "approval")."""

    which: CatalogList
    name: str = ""
    flag: bool = False
    approval: Approval | None = None
    error_field: str = "name"
    error: str | None = None


@dataclass(frozen=True)
class ProgramForm:
    """A firing type's default program as typed, after `InvalidRecord` or a `Conflict`."""

    item: ItemId
    values: Mapping[str, str]
    errors: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class CountsForm:
    """A kiln's firing counts as typed, after `InvalidSetting` or a `Conflict`."""

    item: ItemId
    values: Mapping[str, str]
    error_field: str | None = None
    error: str | None = None


@dataclass(frozen=True)
class ApprovalForm:
    """A clay body's status as chosen, after `InvalidSetting` or a `Conflict`."""

    item: ItemId
    chosen: Approval | None = None
    error: str | None = None


def program_values(program: Program | None) -> dict[str, str]:
    """A default program as its four fields show it ("" when not set)."""
    if program is None:
        return dict.fromkeys(PROGRAM_FIELDS, "")
    return {
        "cone": program.cone or "",
        "speed": "" if program.speed is None else program.speed.value,
        "preheat_hours": "" if program.preheat_hours is None else str(program.preheat_hours),
        "hold_minutes": "" if program.hold_minutes is None else str(program.hold_minutes),
    }


def _program_row(studio: Studio, item: CatalogItem, refused: ProgramForm | None) -> dict[str, Any]:
    """One firing type's "Default program" column and its form: the form's cones are the
    domain's `nameable_cones`, the ones `set_default_program` takes."""
    program = item.default_program
    cones = nameable_cones(studio, None if program is None else program.cone)
    mine = refused is not None and refused.item == item.id
    return {
        "summary": None if program is None else describe_program(studio, program),
        "fields": dict(refused.values) if mine and refused else program_values(program),
        "errors": dict(refused.errors) if mine and refused else {},
        "cones": [(cone.id, f"{cone.name} (retired)" if cone.retired else cone.name) for cone in cones],
    }


def _counts_row(item: CatalogItem, refused: CountsForm | None) -> dict[str, Any]:
    """One kiln's count columns ("Since new elements", "All time", the day they were set,
    or none) and its "Firing counts" form. The form's fields start blank, not with the
    stored counts: those are as of their own day, and saving them again unchanged would
    date them today and lose the firings since. The columns show them, with their day."""
    counts = item.counts
    mine = refused is not None and refused.item == item.id
    values = dict(refused.values) if mine and refused else dict.fromkeys(COUNT_FIELDS, "")
    shown = None
    if counts is not None:
        shown = {
            "since_elements": f"{counts.since_elements:,}",
            "all_time": f"{counts.all_time:,}",
            "as_of": austin_date(counts.as_of.astimezone(STUDIO_TZ).date()),
        }
    return {
        "fields": values,
        "shown": shown,
        "error_field": refused.error_field if mine and refused else None,
        "error": refused.error if mine and refused else None,
    }


def _approval_row(item: CatalogItem, refused: ApprovalForm | None) -> dict[str, Any]:
    """One clay body's "Status" column and its form: `shown` is the status stored, whatever
    was chosen in a form a conflict refused."""
    mine = refused is not None and refused.item == item.id
    return {
        "shown": approval_label(item.approval),
        "set": item.approval is not None,
        "chosen": refused.chosen if mine and refused else item.approval,
        "error": refused.error if mine and refused else None,
    }


def _email_form(studio: Studio) -> EmailForm:
    return EmailForm(
        studio.sending_address,
        str(studio.pickup_window_days),
        studio.pickup_hours_text,
        str(studio.received_emails_per_day),
    )


def change_line(change: SettingChange) -> dict[str, str]:
    return {"what": change.what, "by": change.by, "at": austin_time(change.at)}


def _nav(studio: Studio, current: Section) -> list[dict[str, Any]]:
    """The section nav's two groups; a list's link carries its active count."""
    groups = []
    for heading, sections in NAV_GROUPS:
        links = []
        for section in sections:
            which = LISTS.get(section.value)
            count = None if which is None else sum(not item.retired for item in studio.items(which))
            links.append(
                {
                    "slug": section.value,
                    "title": SECTION_TITLES[section],
                    "count": count,
                    "current": section is current,
                }
            )
        groups.append({"heading": heading, "links": links})
    return groups


def _section_href(section: Section, **query: str) -> str:
    return f"/console/settings/{section.value}" + (f"?{urlencode(query)}" if query else "")


def _list_context(
    view: StudioView,
    which: CatalogList,
    shown: View,
    *,
    add_open: bool,
    list_form: ListForm | None,
    program_form: ProgramForm | None,
    counts_form: CountsForm | None,
    approval_form: ApprovalForm | None,
    focus: ItemId | None,
    edit: str | None,
    confirm_elements: bool,
) -> dict[str, Any]:
    """One list's section: the items of the view shown, each with what may be done to it
    (`can_delete_item` decides Delete), and the add form, open or not. A retired item
    in focus (a refused form's, or `focus`) shows the retired items, where it is listed.

    A kiln's, firing type's or clay body's row in focus, or the one `edit` names, is open
    for edit; `edit` counts only as the ID of an item listed in the view shown, and is
    otherwise ignored (never echoed). `confirm_elements` opens an open kiln at "New elements
    fitted…"'s confirm."""
    studio = view.studio
    refused = program_form or counts_form or approval_form
    focus = refused.item if refused else focus
    items = studio.items(which)
    if focus is not None and any(item.id == focus and item.retired for item in items):
        shown = View.RETIRED  # a refused form is shown where its item is listed
    listed = [item for item in items if item.retired == (shown is View.RETIRED)]
    editing = None
    if which in EDIT_TABLES:
        editing = focus if focus is not None else next((item.id for item in listed if item.id == edit), None)
    section = Section(SLUGS[which])
    back = {"view": View.RETIRED.value} if shown is View.RETIRED else {}
    rows = []
    for item in listed:
        used = view.used.get((which, item.id), False)
        anchor = f"#item-{item.id}"
        # An Edit link's fragment is the first field of the row it opens, so the browser
        # focuses it (autofocus is skipped when the address has a fragment).
        first = EDIT_FIRST_FIELDS.get(which)
        first_field = f"#{first.format(item=item.id)}" if first else anchor
        confirm = {"edit": item.id, "confirm": CONFIRM_ELEMENTS}
        rows.append(
            {
                "item": item,
                "used": used,
                "can_delete": can_delete_item(item, used=used),
                "program": _program_row(studio, item, program_form)
                if which is CatalogList.FIRING_TYPES
                else None,
                "counts": _counts_row(item, counts_form) if which is CatalogList.KILNS else None,
                "approval": _approval_row(item, approval_form) if which is CatalogList.CLAY_BODIES else None,
                "editing": item.id == editing,
                "confirming": item.id == editing and confirm_elements and which is CatalogList.KILNS,
                "edit_href": _section_href(section, **back, edit=item.id) + first_field,
                "confirm_href": _section_href(section, **back, **confirm) + anchor,
                "cancel_href": _section_href(section, **back) + anchor,
            }
        )
    open_item = next((item for item in listed if item.id == editing), None)
    typed = list_form is not None and list_form.which is which
    form = list_form if list_form is not None and typed else ListForm(which)
    active = sum(not item.retired for item in items)
    slug = SLUGS[which]
    return {
        "catalog": {
            "slug": slug,
            "title": TITLES[which],
            "noun": NOUNS[which],
            "flag": FLAGS.get(which),  # the add form's box: (its field, its label), or None
            "needs_approval": which is CatalogList.CLAY_BODIES,  # the add form asks for the status
        },
        "view": shown.value,
        "views": {each.name.lower(): each.value for each in View},  # `views.active`, ...
        "rows": rows,
        "edit_table": EDIT_TABLES.get(which),  # the table whose rows open for edit, or None
        # The row open for edit, which a problem's banner links to: a refused or
        # conflicted form in it is below the banner, not beside it.
        "open_row": None if open_item is None else {"href": f"#item-{open_item.id}", "name": open_item.name},
        "active_count": active,
        "retired_count": len(items) - active,
        "active_href": _section_href(section),
        "retired_href": _section_href(section, view=View.RETIRED.value),
        # The Name field's own id, so the browser focuses it (see `first_field`).
        "add_href": _section_href(section, add="1") + f"#add-{slug}",
        "add_open": shown is View.ACTIVE and (add_open or typed),
        "form": form,
    }


def _section_page(
    request: Request,
    staff: Staff,
    section: Section,
    *,
    view: View = View.ACTIVE,
    add_open: bool = False,
    email: EmailForm | None = None,
    list_form: ListForm | None = None,
    program_form: ProgramForm | None = None,
    counts_form: CountsForm | None = None,
    approval_form: ApprovalForm | None = None,
    focus: ItemId | None = None,
    edit: str | None = None,
    confirm_elements: bool = False,
    notice: str | None = None,
    problem: str | None = None,
    status: int = 200,
) -> Response:
    """A list section or emails and pickup, from one `view_studio` call. Neither shows
    history, so it asks for one change only; emails and pickup shows no list, so it skips
    the per-item scan."""
    which = LISTS.get(section.value)
    studio_view: StudioView = services(request).view_studio(None, 1, with_used=which is not None)
    studio = studio_view.studio
    context: dict[str, Any] = {
        "tab": "settings",
        "section": section.value,
        "section_title": SECTION_TITLES[section],
        "nav": _nav(studio, section),
        "studio": studio,
        "notice": notice,
        "problem": problem,
        "open_row": None,
    }
    if which is None:  # emails and pickup
        context |= {
            "email": email or _email_form(studio),
            "email_max": EMAIL_MAX,
            "hours_max": HOURS_TEXT_MAX,
            "window_min": PICKUP_WINDOW_MIN,
            "window_max": PICKUP_WINDOW_MAX,
            "cap_min": RECEIVED_EMAILS_PER_DAY_MIN,
            "cap_max": RECEIVED_EMAILS_PER_DAY_MAX,
            "cap_window_hours": RECEIVED_CAP_WINDOW // timedelta(hours=1),
        }
        return render(request, "console/settings/emails.html", context, staff, status=status)
    context |= _list_context(
        studio_view,
        which,
        view,
        add_open=add_open,
        list_form=list_form,
        program_form=program_form,
        counts_form=counts_form,
        approval_form=approval_form,
        focus=focus,
        edit=edit,
        confirm_elements=confirm_elements,
    )
    context |= {
        "name_max": ITEM_NAME_MAX,
        "labels": RECORD_LABELS,
        "whole": WHOLE_RANGES,
        "speeds": [(speed.value, speed.value.capitalize()) for speed in Speed],
        "count_max": FIRING_NUMBER_MAX,
        "approval_choices": APPROVAL_CHOICES,
    }
    return render(request, "console/settings/list.html", context, staff, status=status)


async def settings_page(request: Request) -> Response:
    """The first section, keeping a known `done` notice (an old bookmark or redirect)."""
    require_staff(request)
    done = request.query_params.get("done", "")
    query = {"done": done} if done in DONE else {}
    return RedirectResponse(_section_href(FIRST_SECTION, **query), status_code=303)


async def section_page(request: Request) -> Response:
    """A list section or emails and pickup. The history has its own route, matched first
    (`history_page`), so `Section.HISTORY` never reaches here. `?edit=<item>` opens a
    kiln's, firing type's or clay body's row, and `?confirm=elements` that kiln's "New elements
    fitted…" confirm; `_list_context` keeps them only for an item listed."""
    staff = require_staff(request)
    try:
        section = Section(request.path_params["section"])
    except ValueError:
        raise PageError(404, NO_SUCH_SECTION) from None  # the value is never echoed
    query = request.query_params
    view = View.RETIRED if query.get("view") == View.RETIRED.value else View.ACTIVE
    notice = DONE.get(query.get("done", ""))
    return _section_page(
        request,
        staff,
        section,
        view=view,
        add_open=query.get("add") == "1",
        edit=query.get("edit"),
        confirm_elements=query.get("confirm") == CONFIRM_ELEMENTS,
        notice=notice,
    )


async def history_page(request: Request) -> Response:
    staff = require_staff(request)
    console = services(request)
    before = request.query_params.get("before")
    try:
        view = console.view_studio(before, HISTORY_PAGE, with_used=False)
    except BadCursor:  # an edited address: the first page
        before = None
        view = console.view_studio(None, HISTORY_PAGE, with_used=False)
    context = {
        "tab": "settings",
        "section": Section.HISTORY.value,
        "section_title": SECTION_TITLES[Section.HISTORY],
        "nav": _nav(view.studio, Section.HISTORY),
        "history": [change_line(change) for change in view.history],
        "older": view.older,
        "first_page": before is None,
        "notice": None,
        "problem": None,
    }
    return render(request, "console/settings/history.html", context, staff)


# --- POST /console/settings/email and /test-email -------------------------------------------


def _typed(form: Mapping[str, str]) -> EmailForm:
    return EmailForm(
        form.get("sending_address", ""),
        form.get("pickup_window_days", ""),
        form.get("pickup_hours_text", ""),
        form.get("received_emails_per_day", ""),
    )


def _with_error(typed: EmailForm, error_field: str, error: str) -> EmailForm:
    return EmailForm(
        typed.sending_address,
        typed.pickup_window_days,
        typed.pickup_hours_text,
        typed.received_emails_per_day,
        error_field,
        error,
    )


async def save_email_settings(request: Request) -> Response:
    staff, form = await require_staff_post(request)
    typed = _typed(form)
    version = form_version(form)
    try:
        services(request).change_email_settings(
            sending_address=typed.sending_address,
            pickup_window_days=typed.pickup_window_days,
            pickup_hours_text=typed.pickup_hours_text,
            received_emails_per_day=typed.received_emails_per_day,
            version=version,
            staff=staff.member,
        )
    except SendingAddressOutsideAsmbly as refused:
        email = _with_error(typed, "sending_address", refused.message)
        return _section_page(request, staff, Section.EMAILS, email=email, status=400)
    except InvalidSetting as refused:
        email = _with_error(typed, refused.field, refused.message)
        return _section_page(request, staff, Section.EMAILS, email=email, status=400)
    except Conflict:  # the stored values, so a second Save can't overwrite them unseen
        return _section_page(request, staff, Section.EMAILS, problem=CHANGED_ELSEWHERE, status=409)
    except CommitOutcomeUnknown:
        raise PageError(503, MAYBE_SAVED) from None
    return RedirectResponse(_section_href(Section.EMAILS, done="email"), status_code=303)


async def send_test_email(request: Request) -> Response:
    """Sends from the address in the field, saved or not, to the signed-in member; saves
    nothing, and shows the page again with what was typed, so it can be saved after."""
    staff, form = await require_staff_post(request)
    typed = _typed(form)
    try:
        services(request).send_test_email(sending_address=typed.sending_address, staff=staff.member)
    except SendingAddressOutsideAsmbly as refused:
        email = _with_error(typed, "sending_address", refused.message)
        return _section_page(request, staff, Section.EMAILS, email=email, status=400)
    except (NoStaffEmail, TestEmailFailed) as refused:
        return _section_page(request, staff, Section.EMAILS, email=typed, problem=refused.message, status=400)
    return _section_page(request, staff, Section.EMAILS, email=typed, notice=TEST_SENT)


# --- POST /console/settings/{list}/... -----------------------------------------------------


def _list(request: Request) -> CatalogList:
    which = LISTS.get(request.path_params["list"])
    if which is None:
        raise PageError(404)
    return which


def _item_id(form: Mapping[str, str]) -> ItemId:
    raw = form.get("item", "")
    if not is_item_id(raw):
        raise PageError(400)
    return ItemId(raw)


def _posted_approval(form: Mapping[str, str]) -> Approval | None:
    """The status chosen. Anything but the two values is the same as nothing chosen, which
    the domain refuses, and is never echoed."""
    try:
        return Approval(form.get("approval", ""))
    except ValueError:
        return None


async def add_item(request: Request) -> Response:
    staff, form = await require_staff_post(request)
    which = _list(request)
    name = form.get("name", "")
    flag = FLAGS.get(which)
    ticked = flag is not None and form.get(flag[0]) == "1"
    needs_glaze_type = ticked and which is CatalogList.FIRING_TYPES
    needs_message = ticked and which is CatalogList.REASONS
    approval = _posted_approval(form) if which is CatalogList.CLAY_BODIES else None
    typed = ListForm(which, name, ticked, approval)
    section = Section(SLUGS[which])
    try:
        services(request).add_item(
            which,
            name,
            needs_glaze_type=needs_glaze_type,
            needs_message=needs_message,
            approval=approval,
            version=form_version(form),
            staff=staff.member,
        )
    except (InvalidSetting, DuplicateItem) as refused:
        error_field = refused.field if isinstance(refused, InvalidSetting) else "name"
        list_form = replace(typed, error_field=error_field, error=refused.message)
        return _section_page(request, staff, section, list_form=list_form, status=400)
    except Conflict:  # the typed name, open, under the page's new version
        return _section_page(request, staff, section, list_form=typed, problem=CHANGED_ELSEWHERE, status=409)
    except CommitOutcomeUnknown:
        raise PageError(503, MAYBE_SAVED) from None
    return RedirectResponse(_section_href(section, done="added"), status_code=303)


async def _change_item(request: Request, action: str) -> Response:
    staff, form = await require_staff_post(request)
    which = _list(request)
    item = _item_id(form)
    version = form_version(form)
    console = services(request)
    changes: dict[str, Callable[[CatalogList, ItemId, int, StaffMember], Studio]] = {
        "retired": console.retire_item,
        "restored": console.restore_item,
        "deleted": console.delete_item,
    }
    change = changes[action]
    section = Section(SLUGS[which])
    # A refusal shows the view the button was in: Retire is on the active items, Bring
    # back and Delete on the retired ones. A kiln's, firing type's or clay body's Retire is
    # in its edit row, so a refusal reopens that row.
    view = View.ACTIVE if action == "retired" else View.RETIRED
    focus = item if action == "retired" and which in EDIT_TABLES else None
    try:
        change(which, item, version, staff.member)
    except (InvalidSetting, ItemInUse, UnknownItem) as refused:
        return _section_page(
            request, staff, section, view=view, focus=focus, problem=refused.message, status=400
        )
    except Conflict:
        return _section_page(
            request, staff, section, view=view, focus=focus, problem=CHANGED_ELSEWHERE, status=409
        )
    except CommitOutcomeUnknown:
        raise PageError(503, MAYBE_SAVED) from None
    query = {"view": View.RETIRED.value} if action == "deleted" else {}
    return RedirectResponse(_section_href(section, **query, done=action), status_code=303)


async def retire_item(request: Request) -> Response:
    return await _change_item(request, "retired")


async def restore_item(request: Request) -> Response:
    return await _change_item(request, "restored")


async def delete_item(request: Request) -> Response:
    return await _change_item(request, "deleted")


# --- POST /console/settings/firing-types/{item}/program, /kilns/{item}/..., /clay-bodies/{item}/approval


def _view_of(studio: Studio, which: CatalogList, item: ItemId) -> dict[str, str]:
    """The query that comes back to the view the item is listed in: a retired kiln's,
    firing type's or clay body's saved form returns to the retired items."""
    return {"view": View.RETIRED.value} if studio.item(which, item).retired else {}


def _path_item(request: Request) -> ItemId:
    """The path's item ID, or a 404 page before any use case runs."""
    raw = request.path_params["item"]
    if not is_item_id(raw):
        raise PageError(404)
    return ItemId(raw)


async def set_default_program(request: Request) -> Response:
    """The firing type's default program; all four fields blank clears it."""
    staff, form = await require_staff_post(request)
    item = _path_item(request)
    version = form_version(form)
    values = {name: form.get(name, "") for name in PROGRAM_FIELDS}
    try:
        studio = services(request).set_default_program(item, values, version, staff.member)
    except UnknownItem:
        raise PageError(404) from None
    except InvalidRecord as refused:
        program = ProgramForm(item, values, refused.errors)
        return _section_page(
            request, staff, Section.FIRING_TYPES, program_form=program, problem=CHECK_PROGRAM, status=400
        )
    except Conflict:  # the typed values, open, under the page's new version
        program = ProgramForm(item, values)
        return _section_page(
            request, staff, Section.FIRING_TYPES, program_form=program, problem=CHANGED_ELSEWHERE, status=409
        )
    except CommitOutcomeUnknown:
        raise PageError(503, MAYBE_SAVED) from None
    query = _view_of(studio, CatalogList.FIRING_TYPES, item)
    return RedirectResponse(_section_href(Section.FIRING_TYPES, **query, done="program"), status_code=303)


async def set_kiln_counts(request: Request) -> Response:
    """The kiln's firing counts as staff typed them, as of now."""
    staff, form = await require_staff_post(request)
    item = _path_item(request)
    version = form_version(form)
    values = {name: form.get(name, "") for name in COUNT_FIELDS}
    try:
        studio = services(request).set_kiln_counts(
            item, values["since_elements"], values["all_time"], version, staff.member
        )
    except UnknownItem:
        raise PageError(404) from None
    except InvalidSetting as refused:
        counts = CountsForm(item, values, refused.field, refused.message)
        return _section_page(
            request, staff, Section.KILNS, counts_form=counts, problem=CHECK_COUNTS, status=400
        )
    except Conflict:  # the typed values, open, under the page's new version
        counts = CountsForm(item, values)
        return _section_page(
            request, staff, Section.KILNS, counts_form=counts, problem=CHANGED_ELSEWHERE, status=409
        )
    except CommitOutcomeUnknown:
        raise PageError(503, MAYBE_SAVED) from None
    query = _view_of(studio, CatalogList.KILNS, item)
    return RedirectResponse(_section_href(Section.KILNS, **query, done="counts"), status_code=303)


async def set_clay_approval(request: Request) -> Response:
    """The clay body's status, active or retired (#79)."""
    staff, form = await require_staff_post(request)
    item = _path_item(request)
    version = form_version(form)
    approval = _posted_approval(form)
    try:
        studio = services(request).set_clay_approval(item, approval, version, staff.member)
    except UnknownItem:
        raise PageError(404) from None
    except InvalidSetting as refused:
        chosen = ApprovalForm(item, approval, refused.message)
        return _section_page(
            request, staff, Section.CLAY_BODIES, approval_form=chosen, problem=CHECK_APPROVAL, status=400
        )
    except Conflict:  # the choice, open, under the page's new version, beside the status stored
        chosen = ApprovalForm(item, approval)
        return _section_page(
            request, staff, Section.CLAY_BODIES, approval_form=chosen, problem=CHANGED_ELSEWHERE, status=409
        )
    except CommitOutcomeUnknown:
        raise PageError(503, MAYBE_SAVED) from None
    query = _view_of(studio, CatalogList.CLAY_BODIES, item)
    return RedirectResponse(_section_href(Section.CLAY_BODIES, **query, done="approval"), status_code=303)


def _confirm_elements_href(studio: Studio, item: ItemId) -> str:
    """The kiln's row, open at "New elements fitted…"'s confirm, in the view it is listed in."""
    query = _view_of(studio, CatalogList.KILNS, item) | {"edit": item, "confirm": CONFIRM_ELEMENTS}
    return _section_href(Section.KILNS, **query) + f"#item-{item}"


async def record_new_elements(request: Request) -> Response:
    """New elements in the kiln: its next firing is number 1 since elements. Only with
    `confirm=1`, the confirm's own button: without it nothing changes and the answer is the
    confirm, so a stale or crafted post can't restart the count in one tap."""
    staff, form = await require_staff_post(request)
    item = _path_item(request)
    console = services(request)
    if form.get("confirm") != "1":
        try:
            href = _confirm_elements_href(console.studio(), item)
        except UnknownItem:
            raise PageError(404) from None
        return RedirectResponse(href, status_code=303)
    version = form_version(form)
    try:
        studio = console.record_new_elements(item, version, staff.member)
    except UnknownItem:
        raise PageError(404) from None
    except Conflict:  # the confirm again, under the page's new version
        return _section_page(
            request,
            staff,
            Section.KILNS,
            focus=item,
            confirm_elements=True,
            problem=CHANGED_ELSEWHERE,
            status=409,
        )
    except CommitOutcomeUnknown:
        raise PageError(503, MAYBE_SAVED) from None
    query = _view_of(studio, CatalogList.KILNS, item)
    return RedirectResponse(_section_href(Section.KILNS, **query, done="elements"), status_code=303)
