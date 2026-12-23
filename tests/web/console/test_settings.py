"""The settings sections (#6): the sending address and its test email, the pickup window and
hours, the studio's lists, and the change history, each at `/console/settings/<section>`."""

import html
import logging
import re
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from urllib.parse import quote

import httpx2
import pytest

from asmbly_ceramics.domain.email import EmailKind
from asmbly_ceramics.domain.ids import ItemId
from asmbly_ceramics.domain.studio import Approval, CatalogList, ItemStatus
from asmbly_ceramics.ports.records import CommitOutcomeUnknown
from asmbly_ceramics.ports.staff import StaffMember
from asmbly_ceramics.use_cases import settings as use_case
from asmbly_ceramics.use_cases.notes import NoteInput
from asmbly_ceramics.web.console import settings as page
from asmbly_ceramics.web.console.session import SESSION_COOKIE
from tests.domain.builders import STAFF, TEST_NOTE_TEXT, a_sending_address, an_address
from tests.use_cases.flows import ATHENA, STAFF_EMAIL, STAFF_MEMBER, fired, send_all
from tests.web.console.conftest import Console, events

SETTINGS = "/console/settings"
EMAILS = f"{SETTINGS}/emails"
HISTORY = f"{SETTINGS}/history"
KILNS = f"{SETTINGS}/kilns"
FIRING_TYPES = f"{SETTINGS}/firing-types"


@pytest.fixture
def staff(console: Console) -> Console:
    console.sign_in()
    return console


def text(answer: httpx2.Response) -> str:
    return html.unescape(answer.text)


def version(console: Console) -> str:
    return str(console.world.studio().version)


def save(console: Console, **overrides: str) -> httpx2.Response:
    studio = console.world.studio()
    fields = {
        "sending_address": studio.sending_address,
        "pickup_window_days": str(studio.pickup_window_days),
        "pickup_hours_text": studio.pickup_hours_text,
        "received_emails_per_day": str(studio.received_emails_per_day),
        "version": version(console),
    } | overrides
    return console.post(f"{SETTINGS}/email", fields)


def list_post(console: Console, slug: str, action: str, **fields: str) -> httpx2.Response:
    return console.post(f"{SETTINGS}/{slug}/{action}", {"version": version(console)} | fields)


def table(answer: httpx2.Response) -> str:
    """A list section's table, as text."""
    return text(answer).split("<tbody>")[1].split("</tbody>")[0]


# --- the sending address -------------------------------------------------------------------


def test_emails_section_has_sending_and_pickup_and_one_save(staff: Console) -> None:
    answer = staff.get(EMAILS)
    assert answer.status_code == 200
    shown = text(answer)
    assert 'aria-current="page">Settings' in answer.text
    assert "Every drop-off, fired and rejection email comes from this address. Replies go to it too." in shown
    assert "Sends to the address on your staff account. Save after it arrives." in shown
    form = answer.text.split('action="/console/settings/email"')[1].split("</form>")[0]
    sending = form.split('<h4 id="sending-heading">Sending</h4>')[1].split("</section>")[0]
    pickup = form.split('<h4 id="pickup-heading">Pickup</h4>')[1].split("</section>")[0]
    for field in ("sending_address", "received_emails_per_day"):
        assert f'name="{field}"' in sending
    for field in ("pickup_window_days", "pickup_hours_text"):
        assert f'name="{field}"' in pickup
    assert answer.text.count('action="/console/settings/email"') == 1  # one form, one Save
    assert form.count("<button") == 3  # the hidden default, the test email, Save
    assert '<button type="submit">Save</button>' in form


def test_an_address_outside_asmbly_org_is_refused_next_to_the_field(staff: Console) -> None:
    before = staff.world.studio()
    outside = an_address("kilnops")

    answer = save(staff, sending_address=outside)

    assert answer.status_code == 400
    error = re.search(r'id="sending_address-error">([^<]*)<', answer.text)
    assert error is not None
    assert error.group(1) == "Use an address at asmbly.org."
    assert "@" not in error.group(1)
    assert staff.world.studio() == before


@pytest.mark.parametrize(
    "address",
    [
        an_address("kilnops", "asmbly.org.example.net"),
        an_address("kilnops", "xasmbly.org"),
        an_address("kilnops", "asmbly.org."),
    ],
)
def test_a_lookalike_domain_is_refused(staff: Console, address: str) -> None:
    before = staff.world.studio()
    answer = save(staff, sending_address=address)
    assert answer.status_code == 400
    assert "Use an address at asmbly.org." in answer.text
    assert staff.world.studio() == before


def test_an_uppercase_domain_at_asmbly_org_is_fine(staff: Console) -> None:
    assert save(staff, sending_address=an_address("kilnops", "ASMBLY.ORG")).status_code == 303


def test_the_test_email_goes_from_the_unsaved_address_to_the_staff_member_and_saves_nothing(
    staff: Console,
) -> None:
    before = staff.world.studio()
    new = a_sending_address("kilnops")
    fields = {"sending_address": new, "pickup_window_days": "14", "pickup_hours_text": "x", "version": "1"}

    answer = staff.post(f"{SETTINGS}/test-email", fields)

    assert answer.status_code == 200
    assert "A test email is on its way to you from the new address." in answer.text
    assert f'value="{new}"' in answer.text  # kept in the field, to save after it arrives
    [sent] = staff.world.mailer.sent
    assert sent.to == STAFF_EMAIL
    assert sent.from_address == new
    assert staff.world.studio() == before


def test_the_test_email_without_a_verified_staff_address_says_so(staff: Console) -> None:
    token = "made-up-token-no-email"
    staff.tokens.members[token] = StaffMember("no.email", None)
    staff.client.cookies.set(SESSION_COOKIE, staff.seal(token))
    fields = {"sending_address": a_sending_address("kilnops"), "version": "1"}

    answer = staff.post(f"{SETTINGS}/test-email", fields)

    assert answer.status_code == 400
    assert "Your sign-in has no email address, so a test email can't be sent." in text(answer)
    assert staff.world.mailer.sent == []


def test_a_refused_test_email_shows_the_code_and_saves_nothing(staff: Console) -> None:
    before = staff.world.studio()
    staff.world.mailer.fail_with = "MessageRejected"

    answer = staff.post(f"{SETTINGS}/test-email", {"sending_address": a_sending_address("kilnops")})

    assert answer.status_code == 400
    assert "The test email didn't send (MessageRejected). Nothing was saved." in text(answer)
    assert staff.world.studio() == before


def test_a_test_email_from_outside_asmbly_org_is_refused(staff: Console) -> None:
    answer = staff.post(f"{SETTINGS}/test-email", {"sending_address": an_address("kilnops")})
    assert answer.status_code == 400
    assert "Use an address at asmbly.org." in answer.text
    assert staff.world.mailer.sent == []


# --- saving and the history ----------------------------------------------------------------


def test_saving_records_who_and_when_in_the_history(staff: Console, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)

    answer = save(staff, pickup_window_days="10")

    assert answer.status_code == 303
    assert answer.headers["location"] == "/console/settings/emails?done=email"
    assert staff.world.studio().pickup_window_days == 10
    assert "Email settings saved." in text(staff.get(answer.headers["location"]))
    assert f"Pickup window: 14 → 10 days · {STAFF} · Fri Nov 13, 12:30 PM" in text(staff.get(HISTORY))
    assert ("settings_changed", STAFF) in events(caplog)


def test_a_window_outside_1_to_90_is_refused(staff: Console) -> None:
    for days in ("0", "91", "ten"):
        answer = save(staff, pickup_window_days=days)
        assert answer.status_code == 400
        assert "Enter a number of days from 1 to 90." in answer.text
    assert staff.world.studio().pickup_window_days == 14


def test_the_emails_card_shows_the_received_emails_cap(staff: Console) -> None:
    answer = staff.get(EMAILS)
    assert answer.status_code == 200
    assert '<label for="received_emails_per_day">Received emails a day, at most</label>' in answer.text
    assert 'name="received_emails_per_day" value="300" min="1" max="2000" inputmode="numeric"' in answer.text
    assert 'aria-describedby="cap-hint"' in answer.text
    assert "Past it, the form turns drop-offs away and asks people to see staff." in text(answer)
    assert (
        "Turned-away attempts count too, so they keep the form closed; raising this number reopens it."
        in (text(answer))
    )


def test_the_cap_hint_takes_its_window_from_the_domain(
    staff: Console, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(page, "RECEIVED_CAP_WINDOW", timedelta(hours=12))
    assert "emails the form sends in any 12 hours." in text(staff.get(EMAILS))


def test_saving_the_cap_records_it_in_the_history(staff: Console, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)

    answer = save(staff, received_emails_per_day="120")

    assert answer.status_code == 303
    assert staff.world.studio().received_emails_per_day == 120
    assert f"Received emails a day, at most: 300 → 120 · {STAFF}" in text(staff.get(HISTORY))
    assert 'name="received_emails_per_day" value="120"' in staff.get(answer.headers["location"]).text
    assert ("settings_changed", STAFF) in events(caplog)


@pytest.mark.parametrize("cap", ["0", "2001", "lots", "<b>9</b>"])
def test_a_cap_outside_1_to_2000_is_refused_next_to_the_field(staff: Console, cap: str) -> None:
    before = staff.world.studio()

    answer = save(staff, received_emails_per_day=cap, pickup_window_days="10")

    assert answer.status_code == 400
    assert '<p class="field-error" id="cap-error">Enter a number from 1 to 2,000.</p>' in answer.text
    assert 'aria-describedby="cap-hint cap-error"' in answer.text
    assert f'name="received_emails_per_day" value="{html.escape(cap)}"' in answer.text  # kept, escaped
    assert "<b>9</b>" not in answer.text
    assert staff.world.studio() == before


def test_a_signed_in_person_outside_the_group_can_t_change_the_cap(console: Console) -> None:
    console.sign_in(groups=("front-desk",), username="front.desk")
    before = console.world.studio()
    answer = save(console, received_emails_per_day="1")
    assert answer.status_code == 403
    assert console.world.studio() == before


def test_changing_the_cap_needs_csrf(staff: Console) -> None:
    before = staff.world.studio()
    studio = staff.world.studio()
    fields = {
        "sending_address": studio.sending_address,
        "pickup_window_days": str(studio.pickup_window_days),
        "pickup_hours_text": studio.pickup_hours_text,
        "received_emails_per_day": "1",
        "version": version(staff),
    }
    assert staff.post(f"{SETTINGS}/email", fields, csrf=False).status_code == 403
    assert staff.post(f"{SETTINGS}/email", fields | {"csrf": "forged"}, csrf=False).status_code == 403
    assert staff.world.studio() == before


def test_the_history_shows_no_address(staff: Console) -> None:
    old = staff.world.studio().sending_address
    new = a_sending_address("kilnops")
    save(staff, sending_address=new)
    staff.world.mailer.sent.clear()

    shown = text(staff.get(EMAILS))
    history = text(staff.get(HISTORY))

    assert "Changed the sending address" in history
    assert new not in history
    assert old not in history
    assert old not in shown
    assert shown.count(new) == 1  # in the field only


def test_every_email_after_a_change_uses_the_new_settings(staff: Console) -> None:
    world = staff.world
    id = staff.drop_off(1)
    send_all(world)
    fired(world, id)  # the ready email is queued with today's window
    new = a_sending_address("kilnops")
    save(staff, sending_address=new, pickup_hours_text="Tuesdays only, 6 to 9 PM")

    send_all(world)

    ready = world.mailer.sent[-1]
    assert ready.from_address == new
    assert "Tuesdays only, 6 to 9 PM" in ready.text
    assert world.records.email(id, EmailKind.READY) is not None


def test_markup_in_the_pickup_hours_is_escaped_on_the_page_and_in_the_email(staff: Console) -> None:
    world = staff.world
    hours = 'Open <script>alert("x")</script> & <b>late</b>'
    assert save(staff, pickup_hours_text=hours).status_code == 303

    page_html = staff.get(EMAILS).text
    assert "<script>alert" not in page_html
    assert "&lt;script&gt;" in page_html

    id = staff.drop_off(1)
    send_all(world)
    fired(world, id)
    send_all(world)
    ready = world.mailer.sent[-1]
    assert "<script>" not in ready.html
    assert "&lt;script&gt;" in ready.html


def test_the_full_history_pages_with_an_opaque_cursor(
    staff: Console, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(page, "HISTORY_PAGE", 2)
    save(
        staff, sending_address=a_sending_address("kilnops"), pickup_window_days="10", pickup_hours_text="New"
    )

    first = text(staff.get(f"{SETTINGS}/history"))
    cursor = re.search(r'href="/console/settings/history\?before=([^"]+)">Older changes', first)
    assert cursor is not None
    rest = text(staff.get(f"{SETTINGS}/history?before={cursor.group(1)}"))
    last = re.search(r'href="/console/settings/history\?before=([^"]+)">Older changes', rest)
    pages = first + rest
    if last is not None:
        pages += text(staff.get(f"{SETTINGS}/history?before={last.group(1)}"))
    for what in (
        "Changed the sending address",
        "Pickup window: 14 → 10 days",
        "Changed the pickup hours text",
    ):
        assert pages.count(what) == 1
    made_up = text(staff.get(f"{SETTINGS}/history?before=not-a-cursor"))
    assert (
        made_up.split("<h3>Change history</h3>")[1].split("Older")[0]
        == first.split("<h3>Change history</h3>")[1].split("Older")[0]
    )


# --- the studio's lists --------------------------------------------------------------------


def test_a_used_item_can_be_retired_not_deleted(staff: Console) -> None:
    id = staff.drop_off(1)
    fired(staff.world, id)  # Athena is used by a load
    assert "In use" in table(staff.get(KILNS)).split("Athena")[1].split("</tr>")[0]

    assert list_post(staff, "kilns", "retire", item="athena").status_code == 303
    retired = table(staff.get(f"{KILNS}?view=retired"))
    assert "Athena" in retired
    assert "Delete" not in retired

    answer = list_post(staff, "kilns", "delete", item="athena")
    assert answer.status_code == 400
    assert (
        "Athena is in use by a drop-off, a load, a default program or a note, so it stays retired."
        in answer.text
    )
    assert staff.world.studio().item(CatalogList.KILNS, ATHENA).status is ItemStatus.RETIRED


def test_an_active_item_must_be_retired_before_it_is_deleted(staff: Console) -> None:
    answer = list_post(staff, "kilns", "delete", item="vulcan")
    assert answer.status_code == 400
    assert "Retire Vulcan before deleting it." in answer.text
    assert staff.world.studio().item(CatalogList.KILNS, ItemId("vulcan")).name == "Vulcan"


def test_a_retired_unused_item_can_be_deleted(staff: Console) -> None:
    list_post(staff, "kilns", "retire", item="vulcan")
    answer = list_post(staff, "kilns", "delete", item="vulcan")
    assert answer.status_code == 303
    assert answer.headers["location"] == "/console/settings/kilns?view=retired&done=deleted"
    assert all(item.id != "vulcan" for item in staff.world.studio().kilns)
    assert "Deleted." in text(staff.get(answer.headers["location"]))
    assert "Deleted kiln Vulcan" in text(staff.get(HISTORY))


def test_a_retired_item_can_be_brought_back(staff: Console) -> None:
    list_post(staff, "kilns", "retire", item="helios")
    assert "Bring back" in staff.get(f"{KILNS}?view=retired").text
    assert list_post(staff, "kilns", "restore", item="helios").status_code == 303
    assert staff.world.studio().item(CatalogList.KILNS, ItemId("helios")).status is ItemStatus.ACTIVE


def test_a_retired_kiln_is_not_offered_for_a_new_load_but_stays_on_past_loads(staff: Console) -> None:
    id = staff.drop_off(1)
    fired(staff.world, id)  # L-1 in Athena
    list_post(staff, "kilns", "retire", item="athena")

    start_form = staff.get("/console/loads").text.split("Start a load")[1].split("Open loads")[0]
    assert 'value="athena"' not in start_form
    assert "Athena · Bisque" in text(staff.get("/console/loads/L-1"))


def test_adding_items_with_their_flags(staff: Console) -> None:
    assert list_post(staff, "kilns", "add", name="Hestia").status_code == 303
    list_post(staff, "firing-types", "add", name="Raku", needs_glaze_type="1")
    list_post(staff, "reasons", "add", name="Cracked", needs_message="1")
    list_post(
        staff, "glaze-types", "add", name="Celadon", needs_glaze_type="1"
    )  # ignored outside firing types
    studio = staff.world.studio()
    assert studio.kilns[-1].name == "Hestia"
    assert studio.firing_types[-1].needs_glaze_type
    assert studio.reasons[-1].needs_message
    assert not studio.glaze_types[-1].needs_glaze_type


@pytest.mark.parametrize(
    ("slug", "tags", "fields"),
    [
        ("reasons", True, {}),
        ("glaze-types", False, {}),
        ("cones", False, {}),
        ("clay-bodies", False, {"approval": "approved"}),
    ],
)
def test_only_a_list_with_a_flag_has_a_tags_column(
    staff: Console, slug: str, tags: bool, fields: dict[str, str]
) -> None:
    assert list_post(staff, slug, "add", name="Made Up Item", **fields).status_code == 303
    page = text(staff.get(f"/console/settings/{slug}"))
    assert "Made Up Item" in page  # the list has rows, so its table shows
    assert ('<th scope="col">Tags</th>' in page) is tags


def test_duplicate_names_are_refused_ignoring_case(staff: Console) -> None:
    answer = list_post(staff, "kilns", "add", name="athena")
    assert answer.status_code == 400
    assert "There is already a kiln called athena." in answer.text
    assert 'value="athena"' in answer.text  # the typed name is kept
    assert len(staff.world.studio().kilns) == 3


def test_the_last_active_kiln_cannot_be_retired(staff: Console) -> None:
    list_post(staff, "kilns", "retire", item="helios")
    list_post(staff, "kilns", "retire", item="vulcan")
    answer = list_post(staff, "kilns", "retire", item="athena")
    assert answer.status_code == 400
    assert "Athena is the last active kiln: add or restore another first." in answer.text


def test_an_unknown_list_is_404(staff: Console) -> None:
    assert list_post(staff, "colours", "add", name="Red").status_code == 404
    assert list_post(staff, "kilns", "retire", item="<b>").status_code == 400
    assert "doesn" in list_post(staff, "kilns", "retire", item="nope").text


def test_a_stale_settings_page_is_a_conflict_and_saves_nothing(staff: Console) -> None:
    answer = save(staff, pickup_window_days="10", version="0")
    assert answer.status_code == 409
    assert "The settings changed while you were working. Here they are now; try again." in answer.text
    assert staff.world.studio().pickup_window_days == 14
    assert list_post(staff, "kilns", "add", name="Hestia", version="0").status_code == 409
    assert list_post(staff, "kilns", "retire", item="helios", version="0").status_code == 409


def test_settings_changes_log_no_address_or_hours(staff: Console, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    new = a_sending_address("kilnops")
    save(staff, sending_address=new, pickup_hours_text="Secret-ish hours text")
    staff.post(f"{SETTINGS}/test-email", {"sending_address": new})
    for record in caplog.records:
        line = repr(vars(record))
        assert new not in line
        assert STAFF_EMAIL not in line
        assert "Secret-ish hours text" not in line


def test_a_save_whose_outcome_is_unknown_says_to_check(staff: Console) -> None:
    staff.world.studio()  # seeded first: the failure is the save's
    staff.world.records.fail_next_commit_with = CommitOutcomeUnknown("RequestTimeout")
    answer = save(staff, pickup_window_days="10")
    assert answer.status_code == 503
    assert "may or may not have been saved" in answer.text


def test_a_conflict_shows_the_stored_values_not_the_typed_ones(staff: Console) -> None:
    answer = save(staff, pickup_window_days="33", version="0")
    assert answer.status_code == 409
    assert 'value="14"' in answer.text
    assert 'value="33"' not in answer.text


def test_enter_in_the_emails_card_saves_and_the_window_limits_are_the_domain_s(staff: Console) -> None:
    from asmbly_ceramics.domain.limits import PICKUP_WINDOW_MAX, PICKUP_WINDOW_MIN

    card = staff.get(EMAILS).text.split('action="/console/settings/email"')[1].split("</form>")[0]
    first_button = card.split("<button", 1)[1].split(">", 1)[0]
    assert "formaction" not in first_button  # the default button saves
    assert f'min="{PICKUP_WINDOW_MIN}" max="{PICKUP_WINDOW_MAX}"' in card


def test_the_history_page_skips_the_used_scan_and_pages_by_the_use_case_s_size(staff: Console) -> None:
    """It shows no list, so it asks no `is_item_used`; and "50 a page" is one constant."""
    assert page.HISTORY_PAGE is use_case.HISTORY_PAGE == 50
    staff.world.records.reads.clear()
    assert staff.get(f"{SETTINGS}/history").status_code == 200
    assert "is_item_used" not in staff.world.records.reads
    assert "history" in staff.world.records.reads


# --- cones and clay bodies (#42, #17) ---------------------------------------------------------


def test_cones_and_clay_bodies_listed(staff: Console) -> None:
    cones = text(staff.get(f"{SETTINGS}/cones")).split("<tbody>")[1]
    for name in ("^06", "^5", "^6"):
        assert name in cones
    clays = text(staff.get(f"{SETTINGS}/clay-bodies")).split("<tbody>")[1]
    for name in ("Buffalo Wallow", "Cinco Blanco", "Cone 5 Porcelain"):
        assert name in clays
    # ^6 is named by Glaze's default program: used, so it can only be retired.
    assert "In use" in cones.split("<td>^6</td>")[1].split("</tr>")[0]


def test_add_cone(staff: Console, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    answer = list_post(staff, "cones", "add", name="^04")
    assert answer.status_code == 303
    assert answer.headers["location"] == "/console/settings/cones?done=added"
    assert staff.world.studio().item(CatalogList.CONES, ItemId("item-04")).name == "^04"
    assert "Added." in text(staff.get(answer.headers["location"]))
    assert "Added cone ^04" in text(staff.get(HISTORY))
    [event] = [vars(r) for r in caplog.records if r.getMessage() == "settings_changed"]
    assert (event["list"], event["item"], event["user"]) == ("cones", "item-04", STAFF)


def test_add_retire_restore_delete_clay_body(staff: Console) -> None:
    added = list_post(staff, "clay-bodies", "add", name="Speckled Buff", approval="not_approved")
    assert added.status_code == 303
    clay = ItemId("speckled-buff")
    assert list_post(staff, "clay-bodies", "retire", item=clay).status_code == 303
    assert staff.world.studio().item(CatalogList.CLAY_BODIES, clay).status is ItemStatus.RETIRED
    assert list_post(staff, "clay-bodies", "restore", item=clay).status_code == 303
    list_post(staff, "clay-bodies", "retire", item=clay)
    answer = list_post(staff, "clay-bodies", "delete", item=clay)
    assert answer.headers["location"] == "/console/settings/clay-bodies?view=retired&done=deleted"
    assert "Deleted clay body Speckled Buff" in text(staff.get(HISTORY))
    unnamed = list_post(staff, "clay-bodies", "add", name="", approval="approved")
    assert unnamed.status_code == 400
    assert 'id="add-clay-bodies-error">Enter a name.' in unnamed.text
    assert 'id="add-clay-bodies-approval-approved" name="approval" value="approved" checked' in unnamed.text


def test_a_cone_named_by_a_default_program_cannot_be_deleted(staff: Console) -> None:
    assert list_post(staff, "cones", "retire", item="item-6").status_code == 303
    answer = list_post(staff, "cones", "delete", item="item-6")
    assert answer.status_code == 400
    assert "^6 is in use by" in text(answer)
    assert staff.world.studio().item(CatalogList.CONES, ItemId("item-6")).retired


def test_a_cone_used_by_a_load_cannot_be_deleted(staff: Console) -> None:
    fired(staff.world, staff.drop_off(1))  # a bisque load: its program names ^06
    staff.world.set_default_program(ItemId("bisque"), {}, staff.world.studio().version, STAFF_MEMBER)
    list_post(staff, "cones", "retire", item="item-06")
    answer = list_post(staff, "cones", "delete", item="item-06")
    assert answer.status_code == 400
    assert "^06 is in use by" in text(answer)


def test_the_cone_and_clay_lists_need_the_ceramics_group(console: Console) -> None:
    console.sign_in(groups=())
    answer = list_post(console, "cones", "add", name="^04")
    assert answer.status_code == 403
    assert all(item.name != "^04" for item in console.world.studio().cones)


# --- default programs, kiln counts and new elements (#42) ----------------------------------

PROGRAM = f"{SETTINGS}/firing-types/glaze/program"
COUNTS = f"{SETTINGS}/kilns/helios/counts"
ELEMENTS = f"{SETTINGS}/kilns/helios/new-elements"
HELIOS = ItemId("helios")


def program_post(console: Console, path: str = PROGRAM, **fields: str) -> httpx2.Response:
    blank = dict.fromkeys(("cone", "speed", "preheat_hours", "hold_minutes"), "")
    return console.post(path, {"version": version(console)} | blank | fields)


def counts_post(console: Console, path: str = COUNTS, **fields: str) -> httpx2.Response:
    return console.post(path, {"version": version(console)} | fields)


def row_of(page: str, item: str) -> str:
    """One item's row in a section's table: its read row, or its edit row when open."""
    return page.split(f'id="item-{item}"')[1].split("</tr>")[0]


def test_settings_sections_show_programs_and_counts(staff: Console) -> None:
    firing_types = staff.get(FIRING_TYPES).text
    assert "<td>^6, medium, preheat 0 h, hold 7 min</td>" in row_of(firing_types, "glaze")
    assert 'action="/console/settings/firing-types/glaze/program"' not in firing_types  # behind Edit
    opened = staff.get(f"{FIRING_TYPES}?edit=glaze").text
    assert 'action="/console/settings/firing-types/glaze/program"' in row_of(opened, "glaze")
    kilns = staff.get(KILNS).text
    assert '<td class="muted" colspan="2">Not set</td>' in row_of(kilns, "helios")
    assert "/new-elements" not in kilns
    confirm = text(staff.get(f"{KILNS}?edit=helios&confirm=elements"))
    assert "Firing # for Helios restarts at 1 from its next firing. The all-time count carries on." in confirm
    assert 'action="/console/settings/kilns/helios/new-elements"' in confirm


def test_kilns_table_shows_counts_and_their_date(staff: Console) -> None:
    counts_post(staff, since_elements="41", all_time="1208")
    page = staff.get(KILNS).text
    head = page.split("<thead>")[1].split("</thead>")[0]
    assert '<th scope="col" class="num">Since new elements</th>' in head
    assert '<th scope="col" class="num">All time</th>' in head
    helios = row_of(page, "helios")
    assert '<td class="num">41<span class="cell-note">Set Fri Nov 13, 2026</span></td>' in helios
    assert '<td class="num">1,208</td>' in helios


def test_kilns_without_counts_say_not_set(staff: Console) -> None:
    page = staff.get(KILNS).text
    for kiln in ("athena", "helios", "vulcan"):
        assert '<td class="muted" colspan="2">Not set</td>' in row_of(page, kiln)
    assert "cell-note" not in page


def test_an_open_kiln_shows_its_counts_above_the_blank_form(staff: Console) -> None:
    """The counts form starts blank (each count is as of its own day), so the open row
    shows the stored counts and their day, as the read row does, and in the confirm."""
    counts_post(staff, since_elements="41", all_time="1208")
    for query in ("", "&confirm=elements"):
        opened = row_of(staff.get(f"{KILNS}?edit=helios{query}").text, "helios")
        now = '<p>Now: 41 since new elements, 1,208 all time <span class="cell-note">Set Fri Nov 13, 2026'
        assert now + "</span></p>" in opened
        assert 'name="since_elements" value=""' in opened  # still blank
        assert 'name="all_time" value=""' in opened


def test_an_open_kiln_without_counts_says_not_set(staff: Console) -> None:
    opened = row_of(staff.get(f"{KILNS}?edit=helios").text, "helios")
    assert "<p>Now: not set</p>" in opened
    assert "cell-note" not in opened


def test_firing_types_table_shows_the_program_or_none(staff: Console) -> None:
    program_post(staff, cone="item-5", speed="slow", preheat_hours="2", hold_minutes="15")
    page = staff.get(FIRING_TYPES).text
    assert '<th scope="col">Default program</th>' in page
    assert "<td>^5, slow, preheat 2 h, hold 15 min</td>" in row_of(page, "glaze")
    program_post(staff)  # cleared
    assert '<td class="muted">None</td>' in row_of(staff.get(FIRING_TYPES).text, "glaze")


@pytest.mark.parametrize(
    ("slug", "item", "form", "first"),
    [
        ("kilns", "helios", "counts", "counts-helios-since_elements"),
        ("firing-types", "glaze", "program", "prog-glaze-cone"),
        ("clay-bodies", "cinco-blanco", "approval", "approval-cinco-blanco-approved"),
    ],
)
def test_edit_opens_one_row(staff: Console, slug: str, item: str, form: str, first: str) -> None:
    closed = staff.get(f"{SETTINGS}/{slug}").text
    # The fragment is the open row's first field: the browser focuses it (autofocus is
    # skipped when the address has a fragment).
    edit = f'<a class="button button-quiet" href="/console/settings/{slug}?edit={item}#{first}">Edit'
    assert edit in closed
    assert closed.count(">Edit<span") == len(re.findall(r'<tr id="item-', closed))  # one per row
    assert 'class="edit-row"' not in closed
    assert f'action="/console/settings/{slug}/{item}/{form}"' not in closed

    opened = staff.get(f"{SETTINGS}/{slug}?edit={item}").text
    assert opened.count('class="edit-row"') == 1
    row = row_of(opened, item)
    assert f'action="/console/settings/{slug}/{item}/{form}"' in row
    assert '<section class="edit-panel"' in row
    assert f'action="/console/settings/{slug}/retire"' in row
    assert f'<a class="cancel" href="/console/settings/{slug}#item-{item}">Cancel</a>' in row
    assert edit not in opened  # the open row is swapped, not repeated
    assert opened.count(">Edit<span") == closed.count(">Edit<span") - 1
    assert f'<tr class="edit-row" id="item-{item}">' in opened
    first_field = re.search(r'<input [^>]*id="([^"]+)"', row.split('name="version"')[1])
    assert first_field is not None
    assert first_field.group(1) == first  # the Edit link's fragment is the row's first field


def test_cancel_returns_to_read(staff: Console) -> None:
    opened = staff.get(f"{KILNS}?edit=helios").text
    cancel = re.findall(r'<a class="cancel" href="([^"]+)">Cancel</a>', row_of(opened, "helios"))[-1]
    assert cancel == f"{KILNS}#item-helios"
    back = staff.get(cancel.split("#")[0]).text
    assert 'class="edit-row"' not in back
    assert '<tr id="item-helios">' in back


@pytest.mark.parametrize(
    "edit",
    [
        "<script>alert(1)</script>",
        "glaze",  # a firing type, on the kilns section
        "item-5",  # a cone
        "no-such-kiln",
        "",
    ],
)
def test_unknown_edit_is_ignored_and_not_echoed(staff: Console, edit: str) -> None:
    answer = staff.client.get(KILNS, params={"edit": edit, "confirm": "elements"}, follow_redirects=False)
    assert answer.status_code == 200
    assert 'class="edit-row"' not in answer.text
    assert "<script>alert(1)</script>" not in answer.text
    assert "&lt;script&gt;" not in answer.text
    assert "edit=glaze" not in answer.text
    assert "/new-elements" not in answer.text


def test_edit_is_ignored_on_a_list_without_forms_and_for_an_item_of_the_other_view(staff: Console) -> None:
    assert 'class="edit-row"' not in staff.get(f"{SETTINGS}/cones?edit=item-5").text
    list_post(staff, "kilns", "retire", item="vulcan")
    assert 'class="edit-row"' not in staff.get(f"{KILNS}?edit=vulcan").text  # listed only when retired
    assert 'class="edit-row"' not in staff.get(f"{KILNS}?view=retired&edit=helios").text  # active


def test_a_refused_counts_save_reopens_its_row_with_the_error(staff: Console) -> None:
    answer = counts_post(staff, since_elements="11", all_time="10")
    assert answer.status_code == 400
    assert answer.text.count('class="edit-row"') == 1
    row = row_of(answer.text, "helios")
    assert '<div class="field field-invalid">' in row
    assert 'id="counts-helios-since_elements-error"' in row
    assert 'aria-describedby="counts-helios-since_elements-error"' in row
    assert 'name="since_elements" value="11"' in row


def test_a_refused_program_save_reopens_its_row_with_the_error(staff: Console) -> None:
    answer = program_post(staff, speed="warp", hold_minutes="15")
    assert answer.status_code == 400
    assert answer.text.count('class="edit-row"') == 1
    row = row_of(answer.text, "glaze")
    assert 'id="prog-glaze-speed-error"' in row
    assert 'name="hold_minutes" value="15"' in row


def test_a_refused_program_marks_each_field(staff: Console) -> None:
    answer = program_post(staff, cone="no-such-cone", speed="warp", preheat_hours="99", hold_minutes="7")
    assert answer.status_code == 400
    row = row_of(answer.text, "glaze")
    for name in ("cone", "speed"):
        assert re.search(
            rf'<div class="sheet-row field-invalid" role="radiogroup" '
            rf'aria-labelledby="prog-glaze-{name}-label" aria-describedby="prog-glaze-{name}-error">',
            row,
        ), name
        assert f'<p class="field-error" id="prog-glaze-{name}-error">' in row
    assert re.search(r'<div class="sheet-row field-invalid">\s*<label for="prog-glaze-preheat_hours">', row)
    assert re.search(
        r'id="prog-glaze-preheat_hours"[^>]* aria-describedby="prog-glaze-preheat_hours-error"', row
    )
    assert re.search(r'<div class="sheet-row">\s*<label for="prog-glaze-hold_minutes">', row)
    assert 'aria-describedby="prog-glaze-hold_minutes-error"' not in row


def test_program_uses_one_tap_choices_and_joined_units(staff: Console) -> None:
    """#47: the default program is edited with the firing record's controls."""
    row = row_of(staff.get(f"{FIRING_TYPES}?edit=glaze").text, "glaze")
    assert "<select" not in row
    assert "<option" not in row
    assert (
        '<input type="radio" class="visually-hidden" id="prog-glaze-cone" name="cone" value="">'
        '<label for="prog-glaze-cone">—<span class="visually-hidden"> not set</span></label>'
    ) in row
    assert '<input type="radio" class="visually-hidden" id="prog-glaze-speed" name="speed" value="">' in row
    assert re.search(r'id="prog-glaze-speed-\d+" name="speed" value="medium" checked><label', row)
    assert re.search(
        r'id="prog-glaze-cone-\d+" name="cone" value="item-6" checked><label[^>]*>\^6</label>', row
    )
    for name, unit in (("preheat_hours", "hours"), ("hold_minutes", "min")):
        assert re.search(
            rf'<div class="unit-row unit-row-joined">\s*<input type="number" id="prog-glaze-{name}" '
            rf'name="{name}"[^>]*>\s*<span class="unit">{unit}</span>',
            row,
        ), name
    assert 'role="radiogroup" aria-labelledby="prog-glaze-cone-label"' in row


def test_retire_from_the_edit_row(staff: Console) -> None:
    row = row_of(staff.get(f"{KILNS}?edit=helios").text, "helios")
    assert re.search(
        r'action="/console/settings/kilns/retire" class="inline-form">.*?'
        r'name="item" value="helios">\s*<button type="submit" class="button-quiet">Retire</button>',
        row,
        flags=re.DOTALL,
    )
    answer = list_post(staff, "kilns", "retire", item="helios")
    assert answer.headers["location"] == f"{KILNS}?done=retired"
    assert staff.world.studio().item(CatalogList.KILNS, HELIOS).retired
    retired = staff.get(f"{KILNS}?view=retired&edit=helios").text
    assert "Retire</button>" not in row_of(retired, "helios")  # a retired row's panel has no Retire


def alert_of(answer: httpx2.Response) -> str:
    """The section's problem banner."""
    return answer.text.split('role="alert">')[1].split("</div>")[0]


@pytest.mark.parametrize(
    ("slug", "item", "name", "fields", "status"),
    [
        ("kilns", "athena", "Athena", {}, 400),  # the last active kiln
        ("kilns", "helios", "Helios", {"version": "0"}, 409),
        ("firing-types", "glaze", "Glaze", {"version": "0"}, 409),
        ("clay-bodies", "cinco-blanco", "Cinco Blanco", {"version": "0"}, 409),
    ],
)
def test_a_refused_or_conflicted_retire_reopens_its_edit_row(
    staff: Console, slug: str, item: str, name: str, fields: dict[str, str], status: int
) -> None:
    if status == 400:
        list_post(staff, "kilns", "retire", item="helios")
        list_post(staff, "kilns", "retire", item="vulcan")
    answer = list_post(staff, slug, "retire", item=item, **fields)
    assert answer.status_code == status
    assert answer.text.count('class="edit-row"') == 1
    assert f'<tr class="edit-row" id="item-{item}">' in answer.text
    assert "Retire</button>" in row_of(answer.text, item)  # Retire is offered again
    assert f'<a href="#item-{item}">Go to {name}</a>' in alert_of(answer)


def test_a_refused_change_on_a_list_without_edit_rows_opens_none_and_links_none(staff: Console) -> None:
    answer = list_post(staff, "cones", "retire", item="item-6", version="0")
    assert answer.status_code == 409
    assert 'class="edit-row"' not in answer.text
    assert "Go to" not in alert_of(answer)


def test_no_details_anywhere_in_the_console() -> None:
    """Every console card reads, then edits in place (`?edit=`): no drop-down is left."""
    templates = Path(page.__file__).parents[1] / "templates" / "console"
    found = sorted(path.name for path in templates.rglob("*.html") if "<details" in path.read_text())
    assert found == []
    assert len(list(templates.rglob("*.html"))) > 20  # the folder was found


def test_set_default_program(staff: Console, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    answer = program_post(staff, cone="item-5", speed="slow", preheat_hours="2", hold_minutes="15")
    assert answer.status_code == 303
    assert answer.headers["location"] == "/console/settings/firing-types?done=program"
    program = staff.world.studio().item(CatalogList.FIRING_TYPES, ItemId("glaze")).default_program
    assert program is not None
    assert (program.cone, program.speed, program.preheat_hours, program.hold_minutes) == (
        "item-5",
        "slow",
        2,
        15,
    )
    assert "Default program saved." in text(staff.get(answer.headers["location"]))
    assert "Default program for Glaze: ^5, slow, preheat 2 h, hold 15 min" in text(staff.get(HISTORY))
    assert all(STAFF_EMAIL not in r.getMessage() for r in caplog.records)


def test_clear_default_program(staff: Console) -> None:
    answer = program_post(staff)
    assert answer.status_code == 303
    assert staff.world.studio().item(CatalogList.FIRING_TYPES, ItemId("glaze")).default_program is None
    assert '<td class="muted">None</td>' in row_of(staff.get(FIRING_TYPES).text, "glaze")
    assert "Cleared the default program for Glaze" in text(staff.get(HISTORY))


def test_default_program_invalid_fields(staff: Console) -> None:
    before = staff.world.studio()
    answer = program_post(staff, cone="no-such-cone", speed="warp", preheat_hours="99", hold_minutes="7")
    assert answer.status_code == 400
    assert staff.world.studio() == before
    shown = text(answer)
    assert "Check the default program: the fields marked need fixing." in shown
    for field in ("cone", "speed", "preheat_hours"):
        assert f'id="prog-glaze-{field}-error"' in answer.text
    assert 'id="prog-glaze-hold_minutes-error"' not in answer.text
    assert 'name="hold_minutes" value="7"' in answer.text  # the typed value kept
    assert "warp" not in shown  # never echoed back


def test_set_kiln_counts(staff: Console) -> None:
    answer = counts_post(staff, since_elements="40", all_time="1200")
    assert answer.status_code == 303
    assert answer.headers["location"] == "/console/settings/kilns?done=counts"
    counts = staff.world.studio().item(CatalogList.KILNS, HELIOS).counts
    assert counts is not None
    assert (counts.since_elements, counts.all_time) == (40, 1200)
    page = staff.get(answer.headers["location"])
    assert "Firing counts saved." in text(page)
    helios = row_of(page.text, "helios")
    assert '<td class="num">40<span class="cell-note">Set Fri Nov 13, 2026</span></td>' in helios
    assert '<td class="num">1,200</td>' in helios
    assert 'class="edit-row"' not in page.text  # back in read mode
    assert "Helios counts: 40 since elements, 1,200 all time" in text(staff.get(HISTORY))


@pytest.mark.parametrize(
    ("since", "total", "field"),
    [("x", "10", "since_elements"), ("5", "-1", "all_time"), ("11", "10", "since_elements")],
)
def test_kiln_counts_invalid(staff: Console, since: str, total: str, field: str) -> None:
    answer = counts_post(staff, since_elements=since, all_time=total)
    assert answer.status_code == 400
    assert staff.world.studio().item(CatalogList.KILNS, HELIOS).counts is None
    assert f'id="counts-helios-{field}-error"' in answer.text


def test_new_elements_asks_first(staff: Console) -> None:
    counts_post(staff, since_elements="40", all_time="1200")
    opened = row_of(staff.get(f"{KILNS}?edit=helios").text, "helios")
    assert (
        f'<a class="button button-quiet" href="{KILNS}?edit=helios&amp;confirm=elements#item-helios">'
        "New elements fitted…</a>"
    ) in opened
    assert "/new-elements" not in opened  # a link to the confirm, not a POST

    confirm = row_of(staff.get(f"{KILNS}?edit=helios&confirm=elements").text, "helios")
    assert "Firing # for Helios restarts at 1 from its next firing. The all-time count carries on." in confirm
    assert '<input type="hidden" name="confirm" value="1">' in confirm
    assert "Yes, new elements</button>" in confirm
    assert f'<a class="cancel" href="{KILNS}?edit=helios#counts-helios-since_elements">Cancel</a>' in confirm
    assert "New elements fitted…" not in confirm

    before = staff.world.studio()
    for sent in ({}, {"confirm": "yes"}, {"confirm": ""}):  # a stale or crafted post: the confirm
        unconfirmed = counts_post(staff, ELEMENTS, **sent)
        assert unconfirmed.status_code == 303
        assert unconfirmed.headers["location"] == f"{KILNS}?edit=helios&confirm=elements#item-helios"
        assert staff.world.studio() == before

    answer = counts_post(staff, ELEMENTS, confirm="1")

    assert answer.status_code == 303
    assert answer.headers["location"] == "/console/settings/kilns?done=elements"
    counts = staff.world.studio().item(CatalogList.KILNS, HELIOS).counts
    assert counts is not None
    assert (counts.since_elements, counts.all_time) == (0, 1200)
    assert "New elements recorded. The next firing is number 1." in text(
        staff.get(answer.headers["location"])
    )
    assert "New elements in Helios" in text(staff.get(HISTORY))
    start = staff.post("/console/loads", {"kiln": "helios", "firing_type": "bisque", "date": "2026-11-13"})
    assert start.status_code == 303
    assert 'name="firing_number" value="1"' in staff.get(start.headers["location"]).text  # the next is 1


@pytest.mark.parametrize("path", [PROGRAM, COUNTS, ELEMENTS])
def test_each_needs_csrf(staff: Console, path: str) -> None:
    before = staff.world.studio()
    fields = {"version": version(staff), "since_elements": "1", "all_time": "2"}
    assert staff.post(path, fields, csrf=False).status_code == 403
    assert staff.post(path, fields | {"csrf": "forged"}, csrf=False).status_code == 403
    assert staff.world.studio() == before


@pytest.mark.parametrize("path", [PROGRAM, COUNTS, ELEMENTS])
def test_each_conflict(staff: Console, path: str) -> None:
    before = staff.world.studio()
    answer = counts_post(
        staff, path, version="0", since_elements="1", all_time="2", cone="item-5", confirm="1"
    )
    assert answer.status_code == 409
    assert "The settings changed while you were working. Here they are now; try again." in text(answer)
    assert staff.world.studio() == before


@pytest.mark.parametrize("path", [PROGRAM, COUNTS, ELEMENTS])
def test_each_outcome_unknown_says_to_check(staff: Console, path: str) -> None:
    staff.world.studio()
    staff.world.records.fail_next_commit_with = CommitOutcomeUnknown("RequestTimeout")
    answer = counts_post(staff, path, since_elements="1", all_time="2", cone="item-5", confirm="1")
    assert answer.status_code == 503
    assert "may or may not have been saved" in answer.text


@pytest.mark.parametrize(
    "path",
    [
        f"{SETTINGS}/firing-types/no-such-type/program",
        f"{SETTINGS}/firing-types/helios/program",  # a kiln isn't a firing type
        f"{SETTINGS}/kilns/no-such-kiln/counts",
        f"{SETTINGS}/kilns/glaze/new-elements",
        f"{SETTINGS}/kilns/NOT_AN_ID/counts",
        f"{SETTINGS}/clay-bodies/no-such-clay/approval",
        f"{SETTINGS}/clay-bodies/helios/approval",
        f"{SETTINGS}/clay-bodies/NOT_AN_ID/approval",
        f"{SETTINGS}/cones/item-5/approval",  # no other list has a status
        f"{SETTINGS}/kilns/helios/approval",
    ],
)
def test_unknown_item_404(staff: Console, path: str) -> None:
    before = staff.world.studio()
    assert counts_post(staff, path, since_elements="1", all_time="2").status_code == 404
    assert counts_post(staff, path, since_elements="1", all_time="2", confirm="1").status_code == 404
    assert staff.world.studio() == before


@pytest.mark.parametrize("path", [PROGRAM, COUNTS, ELEMENTS])
def test_new_settings_need_the_ceramics_group(console: Console, path: str) -> None:
    console.sign_in(groups=("front-desk",), username="front.desk")
    before = console.world.studio()
    answer = counts_post(console, path, since_elements="1", all_time="2")
    assert answer.status_code == 403
    assert console.world.studio() == before


def test_the_counts_form_starts_blank_so_saving_it_unchanged_cannot_redate_the_counts(staff: Console) -> None:
    """The stored counts are as of their own day: prefilled under "counts today" and saved
    unchanged, they would be dated now and lose the firings since. The fields start blank
    and the summary shows the counts with their day."""
    counts_post(staff, since_elements="40", all_time="1200")

    answer = staff.get(f"{KILNS}?edit=helios")

    assert 'id="counts-helios-since_elements" name="since_elements" value=""' in answer.text
    assert 'id="counts-helios-all_time" name="all_time" value=""' in answer.text
    assert "Set Fri Nov 13, 2026" in text(staff.get(KILNS))
    before = staff.world.studio()
    blank = counts_post(staff, since_elements="", all_time="")  # "Save counts" untouched
    assert blank.status_code == 400
    assert staff.world.studio() == before


def test_a_refused_counts_save_has_the_top_banner(staff: Console) -> None:
    answer = counts_post(staff, since_elements="11", all_time="10")
    assert answer.status_code == 400
    assert "Check the firing counts: the form shows what needs fixing." in text(answer)
    assert 'role="alert"' in answer.text
    assert 'name="since_elements" value="11"' in answer.text  # the typed values kept, the form open


@pytest.mark.parametrize(
    ("post", "fields", "item", "name"),
    [
        (counts_post, {"since_elements": "11", "all_time": "10"}, "helios", "Helios"),
        (program_post, {"speed": "warp"}, "glaze", "Glaze"),
        (program_post, {"speed": "fast", "version": "0"}, "glaze", "Glaze"),  # a conflict
    ],
)
def test_a_refused_program_or_counts_banner_links_to_the_reopened_row(
    staff: Console, post: Callable[..., httpx2.Response], fields: dict[str, str], item: str, name: str
) -> None:
    answer = post(staff, **fields)
    assert answer.status_code in (400, 409)
    assert f'<a href="#item-{item}">Go to {name}</a>' in alert_of(answer)
    assert f'<tr class="edit-row" id="item-{item}">' in answer.text  # the link's target


def test_a_conflict_keeps_the_typed_program_open(staff: Console) -> None:
    answer = program_post(
        staff, version="0", cone="item-5", speed="slow", preheat_hours="2", hold_minutes="15"
    )
    assert answer.status_code == 409
    assert "The settings changed while you were working." in text(answer)
    assert 'name="preheat_hours" value="2"' in answer.text
    assert 'name="hold_minutes" value="15"' in answer.text
    assert re.search(r'name="speed" value="slow" checked>', answer.text)
    assert re.search(r'name="cone" value="item-5" checked>', answer.text)
    assert f'name="version" value="{version(staff)}"' in answer.text  # resubmittable as is


def test_a_conflict_keeps_the_typed_counts_open(staff: Console) -> None:
    answer = counts_post(staff, version="0", since_elements="40", all_time="1200")
    assert answer.status_code == 409
    assert 'name="since_elements" value="40"' in answer.text
    assert 'name="all_time" value="1200"' in answer.text
    assert staff.world.studio().item(CatalogList.KILNS, HELIOS).counts is None


@pytest.mark.parametrize("field", ["preheat_hours", "hold_minutes"])
def test_markup_in_a_program_number_is_refused_and_escaped(staff: Console, field: str) -> None:
    sent = '"><script>alert(1)</script>'
    before = staff.world.studio()
    answer = program_post(staff, **{field: sent})
    assert answer.status_code == 400
    assert staff.world.studio() == before
    assert f'id="prog-glaze-{field}-error"' in answer.text
    assert "<script>alert(1)</script>" not in answer.text
    assert sent not in answer.text
    assert "&lt;script&gt;" in answer.text  # kept in the field, escaped


def cone_options(console: Console, firing_type: str) -> str:
    """The cone choices of one firing type's "Default program" form, opened."""
    page = console.get(f"{FIRING_TYPES}?edit={firing_type}").text
    return page.split(f'aria-labelledby="prog-{firing_type}-cone-label"')[1].split("</div>")[0]


def test_the_program_form_offers_the_retired_cone_its_program_names(staff: Console) -> None:
    assert list_post(staff, "cones", "retire", item="item-6").status_code == 303
    glaze = cone_options(staff, "glaze")
    bisque = cone_options(staff, "bisque")
    assert re.search(
        r'name="cone" value="item-6" checked><label for="prog-glaze-cone-\d+">\^6 \(retired\)</label>', glaze
    )
    assert 'value="item-6"' not in bisque
    answer = program_post(staff, cone="item-6", speed="medium", preheat_hours="0", hold_minutes="7")
    assert answer.status_code == 303
    program = staff.world.studio().item(CatalogList.FIRING_TYPES, ItemId("glaze")).default_program
    assert program is not None
    assert program.cone == "item-6"


# --- a clay body's status (#79) -------------------------------------------------------------

CLAYS = f"{SETTINGS}/clay-bodies"
CINCO = ItemId("cinco-blanco")
APPROVAL = f"{CLAYS}/{CINCO}/approval"


def approval_post(console: Console, path: str = APPROVAL, **fields: str) -> httpx2.Response:
    return console.post(path, {"version": version(console)} | fields)


def approval_of(console: Console, clay: ItemId = CINCO) -> Approval | None:
    return console.world.studio().item(CatalogList.CLAY_BODIES, clay).approval


def checked(row: str) -> list[str]:
    return re.findall(r'name="approval" value="([a-z_]+)" checked', row)


def test_clay_bodies_show_not_set_until_staff_choose(staff: Console) -> None:
    page = staff.get(CLAYS).text
    assert '<th scope="col">Status</th>' in page
    for clay in ("buffalo-wallow", "cinco-blanco", "cone-5-porcelain"):
        assert '<td class="muted">Not set</td>' in row_of(page, clay)
    opened = row_of(staff.get(f"{CLAYS}?edit={CINCO}").text, CINCO)
    assert "<p>Now: Not set</p>" in opened
    assert checked(opened) == []


@pytest.mark.parametrize("slug", ["kilns", "firing-types", "glaze-types", "reasons", "cones"])
def test_no_other_list_shows_or_asks_a_status(staff: Console, slug: str) -> None:
    page = staff.get(f"{SETTINGS}/{slug}?add=1").text
    assert '<th scope="col">Status</th>' not in page
    assert 'name="approval"' not in page
    assert list_post(staff, slug, "add", name="Made Up", approval="approved").status_code == 303  # ignored


def test_adding_a_clay_body_asks_for_its_status(staff: Console) -> None:
    form = staff.get(f"{CLAYS}?add=1").text.split('id="add"')[1].split("</section>")[0]
    assert "<legend>Status</legend>" in form
    assert re.findall(r'type="radio"[^>]* value="([a-z_]+)"[^>]*> <span>([^<]+)</span>', form) == [
        ("approved", "Approved"),
        ("not_approved", "Not approved"),
    ]
    assert checked(form) == []
    assert form.count("autofocus") == 1


@pytest.mark.parametrize("fields", [{}, {"approval": ""}, {"approval": "<b>perhaps</b>"}])
def test_adding_a_clay_body_without_a_status_says_so_and_adds_nothing(
    staff: Console, fields: dict[str, str]
) -> None:
    before = staff.world.studio()
    answer = list_post(staff, "clay-bodies", "add", name="Speckled Buff", **fields)
    assert answer.status_code == 400
    assert staff.world.studio() == before
    form = answer.text.split('id="add"')[1].split("</section>")[0]
    assert 'id="add-clay-bodies-approval-error">Choose Approved or Not approved.</p>' in form
    assert 'aria-describedby="add-clay-bodies-approval-error"' in form
    assert 'value="Speckled Buff"' in form  # the typed name kept
    assert 'id="add-clay-bodies-error"' not in form  # not the name's fault
    assert form.count("autofocus") == 1
    assert re.search(r'id="add-clay-bodies-approval-approved"[^>]* autofocus', form)
    assert "perhaps" not in answer.text


def test_adding_a_clay_body_with_a_status(staff: Console) -> None:
    chosen = {"name": "Speckled Buff", "approval": "not_approved"}
    stale = list_post(staff, "clay-bodies", "add", version="0", **chosen)
    assert stale.status_code == 409
    assert checked(stale.text) == ["not_approved"]
    assert list_post(staff, "clay-bodies", "add", **chosen).status_code == 303
    assert approval_of(staff, ItemId("speckled-buff")) is Approval.NOT_APPROVED
    assert "<td>Not approved</td>" in row_of(staff.get(CLAYS).text, "speckled-buff")
    assert "Added clay body Speckled Buff: Not approved" in text(staff.get(HISTORY))


def test_a_clay_body_in_use_changes_status(staff: Console) -> None:
    load = staff.world.start_load(ATHENA, ItemId("bisque"), None, STAFF_MEMBER)
    staff.world.write_note(load.id, NoteInput(TEST_NOTE_TEXT, (), (CINCO,), None), STAFF_MEMBER)

    answer = approval_post(staff, approval="approved")

    assert answer.status_code == 303
    assert answer.headers["location"] == f"{CLAYS}?done=approval"
    assert approval_of(staff) is Approval.APPROVED
    page = staff.get(answer.headers["location"]).text
    assert "Status saved." in page
    row = row_of(page, CINCO)
    assert "<td>Approved</td>" in row
    assert "In use" in row
    assert 'class="edit-row"' not in page
    assert checked(row_of(staff.get(f"{CLAYS}?edit={CINCO}").text, CINCO)) == ["approved"]

    approval_post(staff, approval="not_approved")
    history = text(staff.get(HISTORY))
    assert "Clay body Cinco Blanco: Not set → Approved" in history
    changed = history.split("Clay body Cinco Blanco: Approved → Not approved")[1][:300]
    assert STAFF in changed
    assert "Nov 13" in changed


def test_a_retired_clay_body_keeps_its_status_and_can_change_it(staff: Console) -> None:
    approval_post(staff, approval="approved")
    list_post(staff, "clay-bodies", "retire", item=CINCO)
    row = row_of(staff.get(f"{CLAYS}?view=retired").text, CINCO)
    assert "<td>Approved</td>" in row
    edit = f'href="{CLAYS}?view=retired&amp;edit={CINCO}#approval-{CINCO}-approved">Edit'
    assert edit in row
    assert "Bring back</button>" in row
    assert "Delete</button>" in row
    opened = row_of(staff.get(f"{CLAYS}?view=retired&edit={CINCO}").text, CINCO)
    assert "Retire</button>" not in opened
    assert f'<a class="cancel" href="{CLAYS}?view=retired#item-{CINCO}">Cancel</a>' in opened

    refused = approval_post(staff)
    assert '<tr class="edit-row" id="item-cinco-blanco">' in refused.text  # in the retired view
    answer = approval_post(staff, approval="not_approved")
    assert answer.headers["location"] == f"{CLAYS}?view=retired&done=approval"
    assert staff.world.studio().item(CatalogList.CLAY_BODIES, CINCO).retired


@pytest.mark.parametrize("fields", [{}, {"approval": "<b>perhaps</b>"}])
def test_saving_no_status_reopens_the_row_with_the_message(staff: Console, fields: dict[str, str]) -> None:
    approval_post(staff, approval="approved")
    before = staff.world.studio()
    answer = approval_post(staff, **fields)
    assert answer.status_code == 400
    assert staff.world.studio() == before
    assert "Check the status: the form shows what needs fixing." in alert_of(answer)
    assert f'<a href="#item-{CINCO}">Go to Cinco Blanco</a>' in alert_of(answer)
    row = row_of(answer.text, CINCO)
    assert f'id="approval-{CINCO}-error">Choose Approved or Not approved.' in row
    assert "<p>Now: Approved</p>" in row
    assert checked(row) == []
    assert "perhaps" not in answer.text


def test_a_conflict_keeps_the_choice_beside_the_status_stored(staff: Console) -> None:
    approval_post(staff, approval="approved")
    before = staff.world.studio()
    answer = approval_post(staff, approval="not_approved", version="0")
    assert answer.status_code == 409
    assert staff.world.studio() == before
    assert "The settings changed while you were working." in alert_of(answer)
    row = row_of(answer.text, CINCO)
    assert "<p>Now: Approved</p>" in row
    assert checked(row) == ["not_approved"]
    assert f'name="version" value="{version(staff)}"' in row  # resubmittable as is


def test_a_status_needs_csrf_and_the_group_and_says_when_unsure(staff: Console) -> None:
    before = staff.world.studio()
    fields = {"version": version(staff), "approval": "approved"}
    assert staff.post(APPROVAL, fields, csrf=False).status_code == 403
    assert staff.world.studio() == before
    staff.world.records.fail_next_commit_with = CommitOutcomeUnknown("RequestTimeout")
    unsure = staff.post(APPROVAL, fields)
    assert unsure.status_code == 503
    assert "may or may not have been saved" in unsure.text
    staff.sign_in(groups=("front-desk",), username="front.desk")
    before = staff.world.studio()
    assert staff.post(APPROVAL, fields).status_code == 403
    assert staff.world.studio() == before


# --- the sections (settings A) -------------------------------------------------------------

LIST_SLUGS = ["kilns", "firing-types", "glaze-types", "reasons", "cones", "clay-bodies"]
SECTIONS = [*LIST_SLUGS, "emails", "history"]


def current_section(answer: httpx2.Response) -> str:
    """The section the nav marks as open."""
    nav = answer.text.split('<nav class="section-nav"')[1].split("</nav>")[0]
    marked: list[str] = re.findall(r'href="/console/settings/([a-z-]+)" aria-current="page"', nav)
    assert len(marked) == 1, marked
    return marked[0]


def current_view(answer: httpx2.Response) -> str:
    switch = answer.text.split('<nav class="view-switch"')[1].split("</nav>")[0]
    marked: list[str] = re.findall(r'aria-current="true">(Active|Retired) ·', switch)
    assert len(marked) == 1, marked
    return marked[0].lower()


def test_settings_redirects_to_kilns(staff: Console) -> None:
    answer = staff.get(SETTINGS)
    assert answer.status_code == 303
    assert answer.headers["location"] == KILNS
    assert current_section(staff.get(KILNS)) == "kilns"


@pytest.mark.parametrize(
    ("done", "location"), [("added", f"{KILNS}?done=added"), ("<b>x", KILNS), ("", KILNS)]
)
def test_settings_keeps_a_known_done_on_redirect(staff: Console, done: str, location: str) -> None:
    answer = staff.client.get(SETTINGS, params={"done": done}, follow_redirects=False)
    assert answer.headers["location"] == location


@pytest.mark.parametrize("path", [SETTINGS, f"{SETTINGS}/cones", f"{SETTINGS}/no-such-section"])
def test_settings_without_a_session_goes_to_sign_in_with_next(console: Console, path: str) -> None:
    """What `scripts/smoke.py`'s console-pages check asks of `/console/settings`; no section,
    known or not, is answered before the session is checked."""
    answer = console.get(path)
    assert answer.status_code == 302
    assert answer.headers["location"] == "/console/auth/sign-in?next=" + quote(path, safe="")


@pytest.mark.parametrize("path", [f"{SETTINGS}/cones", f"{SETTINGS}/emails", SETTINGS])
def test_every_section_needs_the_ceramics_group(console: Console, path: str) -> None:
    console.sign_in(groups=("front-desk",), username="front.desk")
    answer = console.get(path)
    assert answer.status_code == 403
    assert "You don't have access to the ceramics console." in text(answer)


@pytest.mark.parametrize("section", ["colours-xyz", "email", "test-email", "KILNS"])
def test_unknown_section_is_404_and_not_echoed(staff: Console, section: str) -> None:
    answer = staff.get(f"{SETTINGS}/{section}")
    assert answer.status_code == 404
    assert "No such settings section." in text(answer)
    assert section not in answer.text


@pytest.mark.parametrize("section", SECTIONS)
def test_each_section_marks_itself_in_the_nav(staff: Console, section: str) -> None:
    answer = staff.get(f"{SETTINGS}/{section}")
    assert answer.status_code == 200
    assert current_section(answer) == section
    assert 'href="/console/settings" aria-current="page">Settings' in answer.text  # the tab
    nav = text(answer).split('<nav class="section-nav"')[1].split("</nav>")[0]
    for heading in ("Studio lists", "Studio"):
        assert f">{heading}</h3>" in nav
    for title in ("Kilns", "Firing types", "Glaze types", "Rejection reasons", "Cones", "Clay bodies"):
        assert f">{title} <span" in nav
    for title in ("Emails and pickup", "Change history"):
        assert f">{title}</a>" in nav


def test_the_nav_shows_active_counts(staff: Console) -> None:
    assert '>Kilns <span class="nav-count">3</span>' in staff.get(EMAILS).text
    list_post(staff, "kilns", "retire", item="helios")
    nav = staff.get(EMAILS).text
    assert '>Kilns <span class="nav-count">2</span>' in nav
    cones = sum(not cone.retired for cone in staff.world.studio().cones)
    assert f'>Cones <span class="nav-count">{cones}</span>' in nav


@pytest.mark.parametrize("slug", LIST_SLUGS)
def test_active_and_retired_views(staff: Console, slug: str) -> None:
    which = page.LISTS[slug]
    items = staff.world.studio().items(which)
    gone, *kept = items
    assert list_post(staff, slug, "retire", item=gone.id).status_code == 303

    active = staff.get(f"{SETTINGS}/{slug}")
    retired = staff.get(f"{SETTINGS}/{slug}?view=retired")

    for answer in (active, retired):
        assert f"Active · {len(kept)}</a>" in answer.text
        assert "Retired · 1</a>" in answer.text
    assert current_view(active) == "active"
    assert current_view(retired) == "retired"
    assert f"<td>{html.escape(gone.name)}</td>" not in active.text
    assert all(f"<td>{html.escape(item.name)}</td>" in active.text for item in kept)
    assert f"<td>{html.escape(gone.name)}</td>" in retired.text
    assert all(f"<td>{html.escape(item.name)}</td>" not in retired.text for item in kept)
    if slug in ("kilns", "firing-types"):  # Retire is in each row's edit panel
        assert ">Edit<span" in active.text
        assert ">Edit<span" not in retired.text
    elif slug == "clay-bodies":  # a retired one's status can still be changed (#79)
        assert ">Edit<span" in active.text
        assert ">Edit<span" in retired.text
    else:
        assert "Retire</button>" in active.text
    assert "Retire</button>" not in retired.text
    assert "Bring back</button>" in retired.text
    assert "Bring back</button>" not in active.text


def test_an_empty_retired_view_says_so(staff: Console) -> None:
    """An active view is never empty: the domain keeps the last active item of each list."""
    shown = text(staff.get(f"{SETTINGS}/glaze-types?view=retired"))
    assert "Nothing retired." in shown
    assert "<tbody>" not in shown


@pytest.mark.parametrize("view", ["RETIRED", "both", "<b>", ""])
def test_unknown_view_is_active(staff: Console, view: str) -> None:
    answer = staff.client.get(KILNS, params={"view": view}, follow_redirects=False)
    assert answer.status_code == 200
    assert current_view(answer) == "active"
    assert ">Edit<span" in answer.text
    assert "<b>" not in answer.text


def test_add_opens_in_place_and_cancel_closes_it(staff: Console) -> None:
    closed = staff.get(f"{SETTINGS}/firing-types").text
    # The fragment is the Name field's id, so the browser focuses it (it skips autofocus
    # when the address has a fragment).
    assert (
        '<a class="button" href="/console/settings/firing-types?add=1#add-firing-types">Add firing type</a>'
    ) in closed
    assert 'id="add"' not in closed

    opened = staff.get(f"{SETTINGS}/firing-types?add=1").text
    panel = opened.split('<section class="edit-panel" id="add"')[1].split("</section>")[0]
    assert 'action="/console/settings/firing-types/add"' in panel
    assert "autofocus" in panel
    assert '<input type="text" id="add-firing-types" name="name"' in panel  # the Add link's fragment
    assert 'name="needs_glaze_type" value="1">' in panel
    assert "Add firing type</button>" in panel
    assert '<a class="cancel" href="/console/settings/firing-types">Cancel</a>' in panel
    assert 'class="button" href' not in opened  # one add form, no second Add
    assert opened.count('id="add"') == 1

    assert 'id="add"' not in staff.get(f"{SETTINGS}/firing-types?view=retired&add=1").text
    assert 'id="add"' not in staff.get(f"{SETTINGS}/firing-types?add=yes").text
    assert 'name="needs_message" value="1">' in staff.get(f"{SETTINGS}/reasons?add=1").text
    assert "needs_" not in staff.get(f"{SETTINGS}/cones?add=1").text


def test_a_refused_add_reopens_the_add_form_with_its_error_in_the_field(staff: Console) -> None:
    answer = list_post(staff, "kilns", "add", name="athena")
    assert answer.status_code == 400
    assert current_section(answer) == "kilns"
    panel = answer.text.split('<section class="edit-panel" id="add"')[1].split("</section>")[0]
    assert '<div class="field field-invalid">' in panel
    assert '<p class="field-error" id="add-kilns-error">There is already a kiln called athena.</p>' in panel
    assert 'value="athena"' in panel
    assert 'aria-describedby="add-kilns-error"' in panel

    blank = list_post(staff, "firing-types", "add", name="", needs_glaze_type="1")
    assert blank.status_code == 400
    assert 'name="needs_glaze_type" value="1" checked>' in blank.text  # the box kept

    stale = list_post(staff, "reasons", "add", name="<i>Cracked</i>", needs_message="1", version="0")
    assert stale.status_code == 409
    assert "The settings changed while you were working." in text(stale)
    assert 'value="&lt;i&gt;Cracked&lt;/i&gt;"' in stale.text  # kept, escaped, open
    assert "<i>Cracked</i>" not in stale.text
    assert 'name="needs_message" value="1" checked>' in stale.text
    assert f'name="version" value="{version(staff)}"' in stale.text


def test_delete_is_offered_only_for_unused_retired_items(staff: Console) -> None:
    fired(staff.world, staff.drop_off(1))  # Athena is used by a load
    list_post(staff, "kilns", "retire", item="athena")
    list_post(staff, "kilns", "retire", item="vulcan")

    retired = staff.get(f"{KILNS}?view=retired").text
    rows = dict(re.findall(r"<td>(Athena|Vulcan)</td>(.*?)</tr>", retired, flags=re.DOTALL))
    assert 'action="/console/settings/kilns/delete"' not in rows["Athena"]
    assert 'action="/console/settings/kilns/delete"' in rows["Vulcan"]
    assert '<button type="submit" class="button-danger-quiet">Delete</button>' in rows["Vulcan"]
    assert retired.count("button-danger") == 1  # the one red control
    assert "/delete" not in staff.get(KILNS).text


def test_history_section_pages_as_before(staff: Console) -> None:
    answer = staff.get(HISTORY)
    assert current_section(answer) == "history"
    shown = text(answer)
    assert "Starting settings" in shown
    assert "Back to settings" not in shown
    assert "<title>Change history · Settings · Asmbly Ceramics</title>" in shown


@pytest.mark.parametrize(
    ("path", "fields", "location"),
    [
        ("email", {}, f"{EMAILS}?done=email"),
        ("kilns/add", {"name": "Hestia"}, f"{KILNS}?done=added"),
        ("glaze-types/retire", {"item": "commercial-glaze"}, f"{SETTINGS}/glaze-types?done=retired"),
        ("firing-types/program", {}, f"{FIRING_TYPES}?done=program"),
        ("kilns/helios/counts", {"since_elements": "1", "all_time": "2"}, f"{KILNS}?done=counts"),
        ("kilns/helios/new-elements", {"confirm": "1"}, f"{KILNS}?done=elements"),
    ],
)
def test_every_post_redirects_to_its_section(
    staff: Console, path: str, fields: dict[str, str], location: str
) -> None:
    if path == "email":
        answer = save(staff)
    elif path == "firing-types/program":
        answer = program_post(staff, cone="item-5")
    else:
        answer = staff.post(f"{SETTINGS}/{path}", {"version": version(staff)} | fields)
    assert answer.status_code == 303, answer.text
    assert answer.headers["location"] == location
    assert current_section(staff.get(location)) == location.split("/")[3].split("?")[0]


def test_restore_and_delete_redirect_to_their_views(staff: Console) -> None:
    list_post(staff, "kilns", "retire", item="vulcan")
    restored = list_post(staff, "kilns", "restore", item="vulcan")
    assert restored.headers["location"] == f"{KILNS}?done=restored"
    assert "Brought back." in text(staff.get(restored.headers["location"]))
    list_post(staff, "kilns", "retire", item="vulcan")
    deleted = list_post(staff, "kilns", "delete", item="vulcan")
    assert deleted.headers["location"] == f"{KILNS}?view=retired&done=deleted"
    assert current_view(staff.get(deleted.headers["location"])) == "retired"


@pytest.mark.parametrize(
    ("action", "fields", "status", "view", "message"),
    [
        ("retire", {"item": "athena"}, 400, "active", "Athena is the last active kiln"),
        ("retire", {"item": "helios", "version": "0"}, 409, "active", "The settings changed"),
        ("restore", {"item": "nope"}, 400, "retired", "doesn"),
        ("restore", {"item": "vulcan", "version": "0"}, 409, "retired", "The settings changed"),
        ("delete", {"item": "athena"}, 400, "retired", "Retire Athena before deleting it."),
        ("delete", {"item": "vulcan", "version": "0"}, 409, "retired", "The settings changed"),
    ],
)
def test_a_refused_change_shows_its_section_and_view(
    staff: Console, action: str, fields: dict[str, str], status: int, view: str, message: str
) -> None:
    if action == "retire" and status == 400:  # Athena is left the last active kiln
        list_post(staff, "kilns", "retire", item="helios")
    if action != "retire" or status == 400:
        list_post(staff, "kilns", "retire", item="vulcan")
    before = staff.world.studio()
    answer = list_post(staff, "kilns", action, **fields)
    assert answer.status_code == status
    assert current_section(answer) == "kilns"
    assert current_view(answer) == view
    alert = text(answer).split('role="alert">')[1].split("</div>")[0]
    assert message in alert
    assert staff.world.studio() == before


@pytest.mark.parametrize(
    ("path", "fields", "section"),
    [
        ("email", {"pickup_window_days": "0"}, "emails"),
        ("test-email", {"sending_address": "x"}, "emails"),
        ("firing-types/glaze/program", {"speed": "warp"}, "firing-types"),
        ("kilns/helios/counts", {"since_elements": "x", "all_time": "1"}, "kilns"),
        ("kilns/helios/new-elements", {"version": "0", "confirm": "1"}, "kilns"),
    ],
)
def test_a_refused_setting_shows_its_section(
    staff: Console, path: str, fields: dict[str, str], section: str
) -> None:
    if path == "email":
        answer = save(staff, **fields)
    else:
        answer = staff.post(f"{SETTINGS}/{path}", {"version": version(staff)} | fields)
    assert answer.status_code in (400, 409)
    assert current_section(answer) == section


def test_a_refused_program_for_a_retired_firing_type_shows_the_retired_view(staff: Console) -> None:
    list_post(staff, "firing-types", "retire", item="glaze")
    answer = program_post(staff, speed="warp")
    assert answer.status_code == 400
    assert current_view(answer) == "retired"
    assert 'id="prog-glaze-speed-error"' in row_of(answer.text, "glaze")
    assert answer.text.count('class="edit-row"') == 1
    assert "Retire</button>" not in answer.text


@pytest.mark.parametrize(
    ("slug", "item", "path", "fields", "done"),
    [
        ("firing-types", "glaze", PROGRAM, {"cone": "item-5", "speed": "slow"}, "program"),
        ("kilns", "helios", COUNTS, {"since_elements": "40", "all_time": "1200"}, "counts"),
        ("kilns", "helios", ELEMENTS, {"confirm": "1"}, "elements"),
    ],
)
def test_a_retired_item_s_saved_setting_comes_back_to_the_retired_view(
    staff: Console, slug: str, item: str, path: str, fields: dict[str, str], done: str
) -> None:
    """A retired kiln's counts or a retired firing type's program can still be changed;
    the page it comes back to lists that item, not the active ones."""
    list_post(staff, slug, "retire", item=item)
    blank = dict.fromkeys(("cone", "speed", "preheat_hours", "hold_minutes"), "") if path == PROGRAM else {}
    answer = counts_post(staff, path, **(blank | fields))
    assert answer.status_code == 303
    assert answer.headers["location"] == f"{SETTINGS}/{slug}?view=retired&done={done}"
    page = staff.get(answer.headers["location"])
    assert current_view(page) == "retired"
    assert f'<tr id="item-{item}">' in page.text  # the item is listed, in read mode


def test_a_conflict_on_a_retired_kiln_s_new_elements_shows_the_retired_view(staff: Console) -> None:
    list_post(staff, "kilns", "retire", item="helios")
    answer = counts_post(staff, ELEMENTS, version="0", confirm="1")
    assert answer.status_code == 409
    assert current_view(answer) == "retired"
    row = row_of(answer.text, "helios")
    assert f'action="{ELEMENTS}"' in row  # the confirm again, under the new version
    assert f'name="version" value="{version(staff)}"' in row


def test_an_unconfirmed_new_elements_for_a_retired_kiln_asks_in_the_retired_view(staff: Console) -> None:
    list_post(staff, "kilns", "retire", item="helios")
    before = staff.world.studio()
    answer = counts_post(staff, ELEMENTS)
    assert answer.headers["location"] == f"{KILNS}?view=retired&edit=helios&confirm=elements#item-helios"
    assert staff.world.studio() == before
    page = staff.get(answer.headers["location"].split("#")[0])
    assert current_view(page) == "retired"
    row = row_of(page.text, "helios")
    assert f'action="{ELEMENTS}"' in row
    assert f'<a class="cancel" href="{KILNS}?view=retired#item-helios">Cancel</a>' in row


def test_a_section_page_reads_the_studio_once(staff: Console) -> None:
    """#32: one `view_studio` a page (one history read); emails and pickup and the history,
    which show no list, skip the per-item scan."""
    reads = staff.world.records.reads
    for path, scans in (
        (KILNS, True),
        (f"{KILNS}?view=retired&add=1", True),
        (EMAILS, False),
        (HISTORY, False),
    ):
        reads.clear()
        assert staff.get(path).status_code == 200
        assert reads.count("history") == 1, path
        assert ("is_item_used" in reads) is scans, path


@pytest.mark.parametrize(("action", "fields"), [("add", {"name": "Hestia"}), ("retire", {"item": "helios"})])
def test_a_list_change_whose_outcome_is_unknown_says_to_check(
    staff: Console, action: str, fields: dict[str, str]
) -> None:
    staff.world.studio()
    staff.world.records.fail_next_commit_with = CommitOutcomeUnknown("RequestTimeout")
    answer = list_post(staff, "kilns", action, **fields)
    assert answer.status_code == 503
    assert "may or may not have been saved" in answer.text
