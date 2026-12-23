"""Kiln loads in the console (#4): start, add three ways, refusals, change, remove, fire,
the ready emails and their retry, past loads, and who may do any of it."""

import html
import logging
import re
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from urllib.parse import quote, urlencode

import httpx2
import pytest

from asmbly_ceramics.domain.dropoff import DropOff, DropOffState
from asmbly_ceramics.domain.email import EmailKind, EmailStatus
from asmbly_ceramics.domain.firing import (
    CONE_READING_RANGE,
    CONE_READING_TEXT_MAX,
    COST_TEXT_MAX,
    FIRING_TIME_TEXT_MAX,
    NO_CONE,
    RECORD_FIELDS,
    RECORD_LABELS,
    WHOLE_RANGES,
    WITNESS_CONES,
    record_values,
)
from asmbly_ceramics.domain.ids import ITEM_ID_MAX, DropOffId, ItemId, LoadId
from asmbly_ceramics.domain.limits import (
    COST_CENTS_MAX,
    FIRING_MINUTES_MAX,
    LOAD_CAPACITY,
    STEP_TIME_YEAR_MIN,
    STUDIO_TZ,
)
from asmbly_ceramics.domain.load import Load, LoadStatus
from asmbly_ceramics.domain.studio import STARTING_CONES, CatalogList
from asmbly_ceramics.mail.compose import austin_time
from asmbly_ceramics.ports.records import CommitOutcomeUnknown, Conflict, Put, Update
from asmbly_ceramics.ports.staff import StaffMember
from asmbly_ceramics.use_cases.loads import NOTES_MOVED_MAX
from asmbly_ceramics.use_cases.reject import RejectRequest
from tests.domain.builders import (
    NOW,
    STAFF,
    TEST_DROP_OFF_NOTE,
    TEST_EMAIL,
    TEST_NAME,
    TEST_PHONE,
    a_drop_off,
    a_load,
    a_note,
    an_address,
)
from tests.use_cases.flows import ATHENA, HELIOS, STAFF_MEMBER, fired, loaded, send_all, version
from tests.web.console.conftest import OUTSIDER, TEST_TAG, Console, events
from tests.web.test_logging import holds

L_1 = LoadId(1)


@pytest.fixture
def staff(console: Console) -> Console:
    console.sign_in()
    return console


def text(answer: httpx2.Response) -> str:
    return html.unescape(answer.text)


def load_of(console: Console, id: LoadId = L_1) -> Load:
    load = console.world.records.load(id)
    assert load is not None
    return load


def start(
    console: Console, *, kiln: str = "athena", firing_type: str = "bisque", day: str = ""
) -> httpx2.Response:
    fields = {"kiln": kiln, "firing_type": firing_type, "date": day or "2026-11-13"}
    return console.post("/console/loads", fields)


def add(console: Console, typed: str, *, load: LoadId = L_1, confirm: bool = False) -> httpx2.Response:
    fields = {"drop_off": typed} | ({"confirm": "1"} if confirm else {})
    return console.post(f"/console/loads/{load}/add", fields)


def edit_fields(
    console: Console, kiln: str, firing_type: str, day: str, load: LoadId = L_1
) -> dict[str, str]:
    version = str(load_of(console, load).version)
    return {"kiln": kiln, "firing_type": firing_type, "date": day, "version": version}


def drop_off_of(console: Console, id: DropOffId) -> DropOff:
    drop_off = console.world.records.drop_off(id)
    assert drop_off is not None
    return drop_off


def state(console: Console, id: DropOffId) -> DropOffState:
    drop_off = console.world.records.drop_off(id)
    assert drop_off is not None
    return drop_off.state


def fire(console: Console, load: LoadId = L_1) -> None:
    v = str(load_of(console, load).version)
    assert console.post(f"/console/loads/{load}/start-firing", {"version": v}).status_code == 303
    v = str(load_of(console, load).version)
    assert console.post(f"/console/loads/{load}/fire", {"version": v, "confirm": "1"}).status_code == 303


# --- starting ------------------------------------------------------------------------------


def test_start_a_load_with_todays_austin_date_by_default(staff: Console) -> None:
    page = staff.get("/console/loads")
    assert page.status_code == 200
    # NOW is 12:30 on Friday 13 November in Austin.
    assert 'value="2026-11-13"' in page.text
    assert 'aria-current="page">Loads' in page.text

    answer = start(staff)

    assert answer.status_code == 303
    assert answer.headers["location"] == "/console/loads/L-1?done=started"
    load = load_of(staff)
    assert (load.kiln, load.firing_type, load.date, load.status) == (
        ATHENA,
        "bisque",
        date(2026, 11, 13),
        LoadStatus.LOADING,
    )
    shown = text(staff.get("/console/loads"))
    assert "Athena · Bisque · Fri Nov 13" in shown
    assert "Load started by" in text(staff.get("/console/loads/L-1"))


def test_a_retired_kiln_cannot_start_a_load(staff: Console) -> None:
    version = staff.world.studio().version
    staff.world.retire_item(CatalogList.KILNS, ATHENA, version, STAFF_MEMBER)
    assert "athena" not in staff.get("/console/loads").text.split("Firing type")[0]

    answer = start(staff)

    assert answer.status_code == 400
    assert "Pick a kiln from the list." in answer.text
    assert staff.world.records.load(L_1) is None


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"kiln": "nope"}, "Pick a kiln from the list."),
        ({"firing_type": "raku"}, "Pick a firing type from the list."),
        ({"firing_type": "<b>"}, "Pick a firing type from the list."),
        ({"day": "13/11/2026"}, "Enter a date like 2026-11-13."),
        ({"day": "2026-02-30"}, "Enter a date like 2026-11-13."),
    ],
)
def test_a_bad_start_is_refused_with_its_message(
    staff: Console, fields: dict[str, str], message: str
) -> None:
    answer = start(staff, **fields)
    assert answer.status_code == 400
    assert message in answer.text
    assert staff.world.records.load(L_1) is None


def test_start_a_load_from_a_drop_off_carries_its_id(staff: Console) -> None:
    id = staff.drop_off(1)
    assert f'href="/console/loads?add={id}"' in staff.get(f"/console/drop-offs/{id}").text
    page = staff.get(f"/console/loads?add={id}")
    assert f'name="add" value="{id}"' in page.text

    answer = staff.post(
        "/console/loads", {"kiln": "athena", "firing_type": "bisque", "date": "2026-11-13", "add": str(id)}
    )

    assert answer.headers["location"] == f"/console/loads/L-1?done=started&add={id}"
    assert f'name="drop_off" value="{id}"' in staff.get(answer.headers["location"]).text


def test_an_open_load_offers_add_here_from_a_drop_off(staff: Console) -> None:
    id = staff.drop_off(1)
    start(staff)
    page = text(staff.get(f"/console/loads?add={id}"))
    assert f"Add {id} here" in page
    assert "Add AC-2 here" not in text(staff.get("/console/loads?add=<script>"))


# --- adding --------------------------------------------------------------------------------


@pytest.mark.parametrize("typed", ["AC-1", "ac1", "1"])
def test_add_by_id(staff: Console, typed: str) -> None:
    id = staff.drop_off(1)
    start(staff)

    answer = add(staff, typed)

    assert answer.status_code == 303
    assert answer.headers["location"] == "/console/loads/L-1?done=added&id=AC-1"
    assert state(staff, id) is DropOffState.IN_LOAD
    page = staff.get(answer.headers["location"])
    assert "AC-1 added." in page.text
    assert 'id="drop_off" name="drop_off" value=""' in page.text  # cleared for the next scan
    assert "autofocus" in page.text


def test_add_by_name_lists_choices_and_adds_the_chosen_one(staff: Console) -> None:
    staff.drop_off(1, name="Robin Example")
    staff.drop_off(2, name="Robin Sample")
    staff.drop_off(3, name="Kim Other")
    start(staff)

    answer = add(staff, "robin")

    assert answer.status_code == 200
    page = text(answer)
    assert "Add AC-1" in page
    assert "Add AC-2" in page
    assert "Add AC-3" not in page
    assert state(staff, DropOffId(1)) is DropOffState.WAITING
    assert add(staff, "AC-2").status_code == 303
    assert load_of(staff).members == (DropOffId(2),)


def test_a_name_that_matches_nothing_says_so(staff: Console) -> None:
    staff.drop_off(1)
    start(staff)
    answer = add(staff, "nobody")
    assert answer.status_code == 400
    assert "No waiting drop-off matches that. Check the ID, or try part of the name." in answer.text
    assert "No waiting drop-off matches that" in add(staff, "AC-99").text
    assert "Scan a slip, or type an ID or name." in add(staff, "  ").text


def test_add_from_the_waiting_list_filtered_to_the_loads_firing_type(staff: Console) -> None:
    staff.drop_off(1, firing_type="bisque")
    staff.drop_off(2, firing_type="glaze", glaze_type="house-dip-glaze")
    start(staff)

    page = text(staff.get("/console/loads/L-1"))

    waiting = page.split("Waiting · not in a load yet")[1]
    assert "Bisque · 1" in waiting
    assert "AC-1" in waiting
    assert "AC-2" not in waiting
    assert add(staff, "AC-1").status_code == 303
    assert load_of(staff).members == (DropOffId(1),)


def test_show_all_firing_types_lifts_the_filter(staff: Console) -> None:
    staff.drop_off(1, firing_type="bisque")
    staff.drop_off(2, firing_type="glaze", glaze_type="house-dip-glaze")
    start(staff)
    page = text(staff.get("/console/loads/L-1?all=1"))
    waiting = page.split("Waiting · not in a load yet")[1]
    assert "All firing types · 2" in waiting
    assert "AC-1" in waiting
    assert "AC-2" in waiting


def test_adding_from_all_firing_types_comes_back_to_all_firing_types(staff: Console) -> None:
    """A mixed load: "Show all firing types" stays open after each Add, and after a refusal."""
    staff.drop_off(1, firing_type="bisque")
    staff.drop_off(2, firing_type="glaze", glaze_type="house-dip-glaze")
    staff.drop_off(3, firing_type="glaze", glaze_type="house-dip-glaze")
    start(staff)
    page = staff.get("/console/loads/L-1?all=1").text
    assert '<input type="hidden" name="all" value="1">' in page

    added = staff.post("/console/loads/L-1/add", {"drop_off": "AC-2", "confirm": "1", "all": "1"})

    assert added.status_code == 303
    assert added.headers["location"] == "/console/loads/L-1?done=added&id=AC-2&all=1"
    asked = text(staff.post("/console/loads/L-1/add", {"drop_off": "AC-3", "all": "1"}))
    assert "All firing types · " in asked
    plain = add(staff, "AC-1")
    assert plain.headers["location"] == "/console/loads/L-1?done=added&id=AC-1"
    assert '<input type="hidden" name="all"' not in staff.get("/console/loads/L-1").text


def test_add_selected_adds_every_ticked_drop_off(staff: Console) -> None:
    staff.drop_off(1)
    staff.drop_off(2)
    staff.drop_off(3)
    start(staff)
    page = staff.get("/console/loads/L-1").text
    assert 'action="/console/loads/L-1/add-many"' in page
    assert 'name="drop_off" value="AC-2" form="add-many"' in page

    answer = staff.post("/console/loads/L-1/add-many", {"drop_off": ["AC-1", "AC-3"]})

    assert answer.status_code == 303
    assert answer.headers["location"] == "/console/loads/L-1?done=added-many&count=2"
    assert load_of(staff).members == (DropOffId(1), DropOffId(3))
    assert "2 drop-offs added." in text(staff.get(answer.headers["location"]))


def test_add_selected_with_nothing_ticked_says_so(staff: Console) -> None:
    staff.drop_off(1)
    start(staff)

    answer = staff.post("/console/loads/L-1/add-many", {})

    assert answer.status_code == 400
    assert "Tick at least one drop-off in the waiting list." in text(answer)


def test_add_selected_refuses_the_lot_when_one_is_another_firing_type(staff: Console) -> None:
    staff.drop_off(1, firing_type="bisque")
    staff.drop_off(2, firing_type="glaze", glaze_type="house-dip-glaze")
    start(staff)

    answer = staff.post("/console/loads/L-1/add-many", {"drop_off": ["AC-1", "AC-2"], "all": "1"})

    assert answer.status_code == 409
    assert "Nothing was added." in text(answer)
    assert load_of(staff).members == ()
    assert re.search(r'value="AC-1" form="add-many" checked', answer.text)  # still ticked


def test_add_selected_refuses_one_already_in_another_load_and_adds_none(staff: Console) -> None:
    staff.drop_off(1)
    staff.drop_off(2)
    start(staff)
    start(staff)
    add(staff, "AC-2", load=LoadId(2))

    answer = staff.post("/console/loads/L-1/add-many", {"drop_off": ["AC-1", "AC-2"]})

    assert answer.status_code == 400
    assert "AC-2 is already in load L-2." in text(answer)
    assert load_of(staff).members == ()


def test_add_selected_is_refused_once_the_load_is_firing(staff: Console) -> None:
    staff.drop_off(1)
    staff.drop_off(2)
    start(staff)
    add(staff, "AC-1")
    v = str(load_of(staff).version)
    staff.post("/console/loads/L-1/start-firing", {"version": v})

    answer = staff.post("/console/loads/L-1/add-many", {"drop_off": "AC-2"})
    empty = staff.post("/console/loads/L-1/add-many", {})

    assert answer.status_code == empty.status_code == 400
    assert "Tick at least one" not in text(empty)  # no waiting list on a firing load
    assert load_of(staff).members == (DropOffId(1),)


def test_add_selected_to_a_missing_load_is_a_404(staff: Console) -> None:
    assert staff.post("/console/loads/L-9/add-many", {"drop_off": "AC-1"}).status_code == 404


def test_the_added_many_notice_ignores_an_absurd_count(staff: Console) -> None:
    start(staff)

    page = staff.get("/console/loads/L-1?done=added-many&count=" + "9" * 5000)

    assert page.status_code == 200
    assert "added." not in text(page).split("Waiting")[0]


def test_add_selected_that_clashes_keeps_the_ticks_and_adds_none(staff: Console) -> None:
    staff.drop_off(1)
    start(staff)
    staff.world.records.fail_next_commit_with = Conflict(["L-1"])

    answer = staff.post("/console/loads/L-1/add-many", {"drop_off": "AC-1", "all": "1"})

    assert answer.status_code == 409
    assert re.search(r'value="AC-1" form="add-many" checked', answer.text)
    assert "All firing types · " in text(answer)
    assert load_of(staff).members == ()


def test_add_selected_with_an_unknown_waiting_drop_off_is_refused(staff: Console) -> None:
    start(staff)

    answer = staff.post("/console/loads/L-1/add-many", {"drop_off": "AC-77"})

    assert answer.status_code == 400
    assert load_of(staff).members == ()


def test_add_selected_refuses_one_that_is_not_waiting(staff: Console) -> None:
    staff.drop_off(1)
    staff.drop_off(2)
    start(staff)
    staff.post("/console/loads/L-1/add", {"drop_off": "AC-2"})
    fire(staff)

    start(staff)
    answer = staff.post("/console/loads/L-2/add-many", {"drop_off": ["AC-1", "AC-2"]})

    assert answer.status_code == 400
    assert "Nothing was added." in text(answer)
    assert load_of(staff, LoadId(2)).members == ()


def test_add_selected_past_the_loads_capacity_says_nothing_was_added(staff: Console) -> None:
    ids = [DropOffId(n) for n in range(1, LOAD_CAPACITY + 2)]
    staff.world.records.commit([Put(a_drop_off(id.number)) for id in ids])
    start(staff)

    answer = staff.post("/console/loads/L-1/add-many", {"drop_off": [str(id) for id in ids]})

    assert answer.status_code == 400
    assert f"a load holds at most {LOAD_CAPACITY} drop-offs. Nothing was added." in text(answer)
    assert load_of(staff).members == ()


def test_add_selected_when_the_outcome_is_unknown_says_check_the_load(staff: Console) -> None:
    staff.drop_off(1)
    start(staff)
    staff.world.records.fail_next_commit_with = CommitOutcomeUnknown("RequestTimeout")

    answer = staff.post("/console/loads/L-1/add-many", {"drop_off": "AC-1"})

    assert answer.status_code == 503
    assert "may or may not have been saved" in text(answer)


def test_add_selected_refuses_a_made_up_id(staff: Console) -> None:
    start(staff)

    answer = staff.post("/console/loads/L-1/add-many", {"drop_off": "nonsense"})

    assert answer.status_code == 400


def test_mark_fired_button_warns_that_emails_go_out(staff: Console) -> None:
    staff.drop_off(1)
    staff.drop_off(2)
    start(staff)
    add(staff, "AC-1")
    add(staff, "AC-2")
    v = str(load_of(staff).version)
    staff.post("/console/loads/L-1/start-firing", {"version": v})

    page = text(staff.get("/console/loads/L-1"))
    assert "this emails 2 people “Ready for pickup”" in page
    v = str(load_of(staff).version)
    asked = text(staff.post("/console/loads/L-1/fire", {"version": v}))
    assert "Yes, mark fired and send 2 emails" in asked


def test_a_load_started_at_the_same_moment_as_another_is_refused_not_a_500(staff: Console) -> None:
    staff.world.studio()  # seeded, so the next commit is the load's
    staff.world.records.fail_next_commit_with = Conflict([])

    answer = start(staff, day="2026-11-14")

    assert answer.status_code == 409
    assert "Another load was started at the same moment, and this one wasn't saved. Try again." in text(
        answer
    )
    assert 'value="2026-11-14"' in answer.text  # what was picked stays picked
    assert staff.world.records.load(L_1) is None


def test_a_drop_off_that_isnt_waiting_is_refused_with_the_reason(staff: Console) -> None:
    world = staff.world
    in_other, done, refused = staff.drop_off(1), staff.drop_off(2), staff.drop_off(3)
    loaded(world, in_other)  # L-1
    fired(world, done)  # L-2, in Athena
    world.reject(RejectRequest(refused, ItemId("other"), "made-up words", version=1, staff=STAFF_MEMBER))
    start(staff)  # L-3

    other = add(staff, "AC-1", load=LoadId(3))
    assert "AC-1 is already in load L-1." in text(other)
    fired_answer = text(add(staff, "AC-2", load=LoadId(3)))
    assert "AC-2 isn't waiting: it is fired." in fired_answer
    assert "Fired in Athena on Nov 13." in fired_answer
    assert "AC-3 isn't waiting: it is rejected." in text(add(staff, "AC-3", load=LoadId(3)))
    assert load_of(staff, LoadId(3)).members == ()


def test_a_different_firing_type_asks_for_confirmation_then_adds_on_confirm(staff: Console) -> None:
    staff.drop_off(1, firing_type="bisque")
    start(staff, firing_type="glaze")

    asked = add(staff, "AC-1")

    assert asked.status_code == 409
    assert "AC-1 is Bisque. This load is Glaze." in text(asked)
    assert "Add anyway" in asked.text
    assert "Don't add" in asked.text
    assert "'s firing type is" not in text(asked)  # the slugs' message isn't for staff
    assert load_of(staff).members == ()

    assert add(staff, "AC-1", confirm=True).status_code == 303
    assert load_of(staff).members == (DropOffId(1),)


def test_dont_add_leaves_the_load_unchanged(staff: Console) -> None:
    staff.drop_off(1, firing_type="bisque")
    start(staff, firing_type="glaze")
    asked = add(staff, "AC-1")
    assert 'href="/console/loads/L-1">Don\'t add</a>' in asked.text
    staff.get("/console/loads/L-1")
    assert load_of(staff).members == ()
    assert state(staff, DropOffId(1)) is DropOffState.WAITING


def test_a_load_holds_at_most_48(staff: Console) -> None:
    ids = []
    for n in range(1, LOAD_CAPACITY + 2):
        if n % 20 == 0:
            staff.world.clock.advance(timedelta(minutes=11))  # past the form's rate limit
        ids.append(staff.drop_off(n))
    loaded(staff.world, *ids[:LOAD_CAPACITY])

    answer = add(staff, str(ids[-1]))

    assert "Load L-1 already holds 48 drop-offs." in text(answer)
    assert state(staff, ids[-1]) is DropOffState.WAITING


# --- the page, changing and removing --------------------------------------------------------


def test_the_load_page_shows_contents_and_totals(staff: Console) -> None:
    staff.drop_off(1)
    staff.drop_off(2)
    start(staff)
    add(staff, "AC-1")
    add(staff, "AC-2")

    page = text(staff.get("/console/loads/L-1"))

    assert "Athena · Bisque · Fri Nov 13" in page
    assert TEST_NAME in page
    assert "2 drop-offs · " in page
    assert "/console/drop-offs/AC-1/photos/1/thumb" in page
    assert '<li aria-current="step"><span class="step-label">1 Loading</span></li>' in page
    assert page.count(">Remove</button>") == 2
    assert TEST_EMAIL not in page
    assert TEST_PHONE not in page


def test_an_empty_load_says_how_to_add_and_cannot_start_firing(staff: Console) -> None:
    start(staff)
    page = text(staff.get("/console/loads/L-1"))
    assert "Nothing in this load yet. Scan a slip, search, or tap Add in the waiting list." in page
    assert "disabled" in page.split("Start firing")[0].rsplit("<button", 1)[1]
    assert "Add a drop-off first." in page


def test_start_firing_an_empty_load_is_refused(staff: Console) -> None:
    start(staff)
    answer = staff.post("/console/loads/L-1/start-firing", {"version": str(load_of(staff).version)})
    assert answer.status_code == 400
    assert "Load L-1 is empty: add a drop-off before firing." in answer.text
    assert load_of(staff).status is LoadStatus.LOADING


def test_change_kiln_and_date_of_a_load_with_drop_offs_in_it(staff: Console) -> None:
    staff.drop_off(1)
    start(staff)
    add(staff, "AC-1")
    fields = {
        "kiln": "helios",
        "firing_type": "bisque",
        "date": "2026-11-14",
        "version": str(load_of(staff).version),
    }

    answer = staff.post("/console/loads/L-1/edit", fields)

    assert answer.status_code == 303
    load = load_of(staff)
    assert (load.kiln, load.date) == (HELIOS, date(2026, 11, 14))
    assert "Load changed." in staff.get(answer.headers["location"]).text


def test_the_firing_type_is_read_only_once_the_load_has_drop_offs(staff: Console) -> None:
    staff.drop_off(1)
    start(staff)
    add(staff, "AC-1")
    page = text(staff.get("/console/loads/L-1?edit=details"))
    assert '<select id="edit-firing" disabled' in page
    assert "Remove its drop-offs to change the firing type." in page

    fields = {
        "kiln": "athena",
        "firing_type": "glaze",
        "date": "2026-11-13",
        "version": str(load_of(staff).version),
    }
    answer = staff.post("/console/loads/L-1/edit", fields)

    assert "Load L-1 has drop-offs in it: remove them before changing its firing type." in text(answer)
    assert load_of(staff).firing_type == "bisque"

    start(staff)  # L-2, empty
    fields["version"] = str(load_of(staff, LoadId(2)).version)
    assert staff.post("/console/loads/L-2/edit", fields).status_code == 303
    assert load_of(staff, LoadId(2)).firing_type == "glaze"


def test_a_kiln_change_with_too_many_notes_is_refused_not_a_500(staff: Console) -> None:
    start(staff)
    load = load_of(staff)
    studio = staff.world.studio()
    notes = [
        a_note(number, load, glaze_types=(), clay_bodies=(), studio=studio)
        for number in range(1, NOTES_MOVED_MAX + 2)
    ]
    staff.world.records.commit([Put(note) for note in notes])

    answer = staff.post("/console/loads/L-1/edit", edit_fields(staff, "helios", "bisque", "2026-11-13"))

    assert answer.status_code == 400
    assert f"Load L-1 has more than {NOTES_MOVED_MAX} notes, so its kiln can't be changed." in text(answer)
    assert load_of(staff).kiln == ATHENA


def test_the_edit_form_keeps_a_retired_kiln_selected(staff: Console) -> None:
    start(staff)
    staff.world.retire_item(CatalogList.KILNS, ATHENA, staff.world.studio().version, STAFF_MEMBER)
    page = text(staff.get("/console/loads/L-1?edit=details"))
    assert '<option value="athena" selected>Athena (retired)</option>' in page
    fields = {
        "kiln": "athena",
        "firing_type": "bisque",
        "date": "2026-11-20",
        "version": str(load_of(staff).version),
    }
    assert staff.post("/console/loads/L-1/edit", fields).status_code == 303
    assert (load_of(staff).kiln, load_of(staff).date) == (ATHENA, date(2026, 11, 20))
    fields = fields | {"kiln": "nope", "version": str(load_of(staff).version)}
    assert "Pick a kiln from the list." in staff.post("/console/loads/L-1/edit", fields).text


def test_remove_puts_it_back_in_the_waiting_list(staff: Console) -> None:
    id = staff.drop_off(1)
    start(staff)
    add(staff, "AC-1")

    answer = staff.post("/console/loads/L-1/remove", {"drop_off": "AC-1"})

    assert answer.status_code == 303
    assert "AC-1 is back in the waiting list." in staff.get(answer.headers["location"]).text
    assert state(staff, id) is DropOffState.WAITING
    assert load_of(staff).members == ()


def test_once_firing_the_page_offers_no_add_or_remove(staff: Console) -> None:
    staff.drop_off(1)
    staff.drop_off(2)
    start(staff)
    add(staff, "AC-1")
    staff.post("/console/loads/L-1/start-firing", {"version": str(load_of(staff).version)})
    assert load_of(staff).status is LoadStatus.FIRING
    page = text(staff.get("/console/loads/L-1"))
    assert ">Remove<" not in page
    assert "Add by ID or name" not in page

    added = add(staff, "AC-2")
    assert added.status_code == 409
    assert "Add AC-2 to L-1?" in text(added)
    removed = staff.post("/console/loads/L-1/remove", {"drop_off": "AC-1"})
    assert "Load L-1 is firing: that can only be done while it is loading." in text(removed)
    assert load_of(staff).members == (DropOffId(1),)


def test_adding_to_a_firing_load_from_a_stale_page_asks_first(staff: Console) -> None:
    """An "Add anyway" (`confirm=1`) from a page loaded before firing started is not the
    late add's yes: it asks "Add AC-2 to L-1?" and adds nothing."""
    staff.drop_off(1)
    staff.drop_off(2)
    start(staff)
    add(staff, "AC-1")
    staff.post("/console/loads/L-1/start-firing", {"version": str(load_of(staff).version)})
    before = load_of(staff)

    answer = add(staff, "AC-2", confirm=True)

    assert answer.status_code == 409
    assert "Add AC-2 to L-1?" in text(answer)
    assert "L-1 is already firing. Add AC-2 only if it went into the kiln." in text(answer)
    assert load_of(staff) == before
    assert state(staff, DropOffId(2)) is DropOffState.WAITING
    assert staff.world.records.load_events(LoadId(1))[-1].what == "Started firing"


# --- firing --------------------------------------------------------------------------------


def test_mark_fired_asks_first_and_fires_only_on_confirm(staff: Console) -> None:
    staff.drop_off(1)
    start(staff)
    add(staff, "AC-1")
    staff.post("/console/loads/L-1/start-firing", {"version": str(load_of(staff).version)})

    asked = staff.post("/console/loads/L-1/fire", {"version": str(load_of(staff).version)})

    assert asked.status_code == 200
    assert "Mark L-1 fired?" in asked.text
    assert "This emails 1 person" in text(asked)
    assert load_of(staff).status is LoadStatus.FIRING
    assert not [e for e in staff.world.records.emails_for(DropOffId(1)) if e.kind is EmailKind.READY]


def test_mark_fired_queues_one_ready_email_per_drop_off(staff: Console) -> None:
    for n in (1, 2, 3):
        staff.drop_off(n)
        start(staff) if n == 1 else None
        add(staff, f"AC-{n}")

    fire(staff)

    assert load_of(staff).status is LoadStatus.FIRED
    for n in (1, 2, 3):
        assert state(staff, DropOffId(n)) is DropOffState.FIRED
        ready = [e for e in staff.world.records.emails_for(DropOffId(n)) if e.kind is EmailKind.READY]
        assert [e.status for e in ready] == [EmailStatus.PENDING]
    assert "Marked fired." in staff.get("/console/loads/L-1?done=fired").text


def test_marking_fired_again_sends_nothing(staff: Console) -> None:
    staff.drop_off(1)
    start(staff)
    add(staff, "AC-1")
    fire(staff)
    send_all(staff.world)
    sent = len(staff.world.mailer.sent)

    again = staff.post("/console/loads/L-1/fire", {"version": "1", "confirm": "1"})
    asked = staff.post("/console/loads/L-1/fire", {"version": "1"})

    assert "Load L-1 is already fired; nothing was sent again." in again.text
    assert "Load L-1 is already fired; nothing was sent again." in asked.text
    send_all(staff.world)
    assert len(staff.world.mailer.sent) == sent


def test_a_fired_load_and_its_drop_offs_cannot_be_changed(staff: Console) -> None:
    staff.drop_off(1)
    staff.drop_off(2)
    start(staff)
    add(staff, "AC-1")
    fire(staff)

    edit = staff.post("/console/loads/L-1/edit", edit_fields(staff, "helios", "bisque", "2026-11-14"))
    assert "Load L-1 is fired: its drop-offs and details can't change now." in text(edit)
    assert "Load L-1 is fired" in text(add(staff, "AC-2"))
    assert "Load L-1 is fired" in text(staff.post("/console/loads/L-1/remove", {"drop_off": "AC-1"}))
    reject = staff.post(
        "/console/drop-offs/AC-1/reject",
        {"reason": "other", "message": "x", "version": staff.version(DropOffId(1))},
    )
    assert "AC-1 isn&#39;t waiting: it is fired." in reject.text
    assert load_of(staff).members == (DropOffId(1),)
    assert load_of(staff).kiln == ATHENA
    assert state(staff, DropOffId(1)) is DropOffState.FIRED


def test_a_failed_email_is_shown_by_id_and_retry_clears_it(staff: Console) -> None:
    world = staff.world
    for n in range(1, 13):
        staff.drop_off(n)
    send_all(world)  # the received emails
    start(staff)
    for n in range(1, 13):
        add(staff, f"AC-{n}")
    fire(staff)
    world.mailer.fail_with = "MessageRejected"
    world.send_email(DropOffId(5), EmailKind.READY, "")
    world.mailer.fail_with = None
    send_all(world)

    page = text(staff.get("/console/loads/L-1"))

    assert "11 of 12 emails sent" in page
    assert "AC-5: Sending failed (MessageRejected)" in " ".join(re.sub(r"<[^>]+>", "", page).split())
    assert page.count("Try sending again") == 1

    answer = staff.post("/console/loads/L-1/emails/AC-5/retry")
    assert answer.status_code == 303
    assert "The email to AC-5 will be sent again." in staff.get(answer.headers["location"]).text
    send_all(world)
    page = text(staff.get("/console/loads/L-1"))
    assert "12 of 12 emails sent" in page
    assert "Try sending again" not in page


def test_retry_from_the_load_sends_only_to_that_drop_off(staff: Console) -> None:
    world = staff.world
    staff.drop_off(1)
    staff.drop_off(2)
    send_all(world)
    start(staff)
    add(staff, "AC-1")
    add(staff, "AC-2")
    fire(staff)
    world.mailer.fail_with = "MessageRejected"
    send_all(world)
    world.mailer.fail_with = None
    sent = len(world.mailer.sent)

    staff.post("/console/loads/L-1/emails/AC-1/retry")
    send_all(world)

    assert len(world.mailer.sent) == sent + 1
    other = world.records.email(DropOffId(2), EmailKind.READY)
    assert other is not None
    assert other.status is EmailStatus.FAILED
    assert staff.post("/console/loads/L-1/emails/AC-9/retry").status_code == 404  # not in this load


def test_past_loads_stay_viewable_with_their_contents(staff: Console) -> None:
    staff.drop_off(1)
    start(staff)
    add(staff, "AC-1")
    fire(staff)
    listed = text(staff.get("/console/loads"))
    assert "Past loads" in listed
    assert "Athena · Bisque · Fri Nov 13" in listed.split("Past loads")[1]
    page = text(staff.get("/console/loads/L-1"))
    assert "AC-1" in page
    assert TEST_NAME in page
    assert "Fired" in page
    assert '<li aria-current="step"><span class="step-label">3 Fired</span></li>' in page


def test_a_past_load_whose_drop_offs_closed_shows_them_closed(staff: Console) -> None:
    world = staff.world
    staff.drop_off(1)
    start(staff)
    add(staff, "AC-1")
    fire(staff)
    send_all(world)
    world.clock.advance(timedelta(days=40))
    assert world.close().closed == (DropOffId(1),)

    page = text(staff.get("/console/loads/L-1"))

    assert page.count("Closed") >= 1
    assert TEST_NAME not in page
    assert "/photos/1/thumb" not in page


def test_a_conflicting_change_is_reported_and_nothing_is_stored(staff: Console) -> None:
    staff.drop_off(1)
    start(staff)
    before = load_of(staff)

    staff.world.records.fail_next_commit_with = Conflict(["L-1"])

    answer = add(staff, "AC-1")

    assert answer.status_code == 409
    assert "L-1 changed while you were working. Here it is now; try again." in answer.text
    assert load_of(staff) == before

    fields = {"kiln": "helios", "firing_type": "bisque", "date": "2026-11-14", "version": "99"}
    stale = staff.post("/console/loads/L-1/edit", fields)  # an older page's version
    assert stale.status_code == 409
    assert "L-1 changed while you were working." in stale.text
    assert load_of(staff).kiln == ATHENA


def test_an_unknown_load_or_a_malformed_id_is_404(staff: Console) -> None:
    assert staff.get("/console/loads/L-9").status_code == 404
    assert staff.get("/console/loads/L-0").status_code == 404
    assert staff.get("/console/loads/x").status_code == 404
    assert add(staff, "AC-1", load=LoadId(9)).status_code == 404
    assert staff.post("/console/loads/L-1/start-firing", {"version": "x"}).status_code in (400, 404)


def test_load_pages_log_ids_and_the_username_only(staff: Console, caplog: pytest.LogCaptureFixture) -> None:
    import logging

    caplog.set_level(logging.INFO)
    staff.drop_off(1)
    caplog.clear()
    start(staff)
    add(staff, "Test")  # a name search: never logged
    add(staff, "AC-1")
    fire(staff)

    assert ("load_started", STAFF) in events(caplog)
    assert ("added_to_load", STAFF) in events(caplog)
    assert ("load_fired", STAFF) in events(caplog)
    for record in caplog.records:
        line = repr(vars(record))
        for detail in (TEST_NAME, TEST_EMAIL, TEST_PHONE, "Test"):
            assert detail not in line


def test_markup_in_a_name_or_the_add_field_is_escaped(staff: Console) -> None:
    hostile = 'Robin "><script>x()</script>'
    staff.drop_off(1, name=hostile)
    start(staff)

    found = add(staff, '"><script>')
    page = staff.get("/console/loads/L-1")
    add(staff, "AC-1")
    loaded_page = staff.get("/console/loads/L-1")

    for answer in (found, page, loaded_page):
        assert "<script>" not in answer.text
        assert "&lt;script&gt;" in answer.text


def test_a_fire_whose_outcome_is_unknown_says_to_check_and_a_retry_sends_nothing_twice(
    staff: Console,
) -> None:
    from asmbly_ceramics.ports.records import CommitOutcomeUnknown

    staff.drop_off(1)
    start(staff)
    add(staff, "AC-1")
    staff.post("/console/loads/L-1/start-firing", {"version": str(load_of(staff).version)})
    version = str(load_of(staff).version)
    staff.world.records.fail_next_commit_with = CommitOutcomeUnknown("RequestTimeout")

    answer = staff.post("/console/loads/L-1/fire", {"version": version, "confirm": "1"})

    assert answer.status_code == 503
    assert "That may or may not have been saved. Reload the load to check before trying again." in text(
        answer
    )
    fire_again = staff.post("/console/loads/L-1/fire", {"version": version, "confirm": "1"})
    assert fire_again.status_code == 303  # nothing had landed: this one fires it
    again = staff.post("/console/loads/L-1/fire", {"version": version, "confirm": "1"})
    assert "Load L-1 is already fired; nothing was sent again." in again.text
    ready = [e for e in staff.world.records.emails_for(DropOffId(1)) if e.kind is EmailKind.READY]
    assert len(ready) == 1


def test_a_stale_page_s_name_search_or_fire_says_why_nothing_happened(staff: Console) -> None:
    staff.drop_off(1, name="Robin Example")
    staff.drop_off(2, name="Robin Sample")
    start(staff)
    early = staff.post("/console/loads/L-1/fire", {"version": str(load_of(staff).version)})
    assert "Load L-1 is loading, not firing." in early.text
    add(staff, "AC-1")
    staff.post("/console/loads/L-1/start-firing", {"version": str(load_of(staff).version)})

    staff.post("/console/loads/L-1/fire", {"version": str(load_of(staff).version), "confirm": "1"})

    answer = add(staff, "robin")

    assert answer.status_code == 400
    assert "Load L-1 is fired: its drop-offs and details can't change now." in text(answer)
    assert "Robin Sample" not in text(answer)
    assert load_of(staff).members == (DropOffId(1),)


def test_the_load_pages_build_no_refusal_of_their_own() -> None:
    """#4's status rules live in `domain/load.py` (`require_loading`, `require_firing`):
    the pages ask them, and never construct the domain's errors themselves."""
    import inspect

    from asmbly_ceramics.web.console import loads as page

    source = inspect.getsource(page)
    for error in (
        "LoadNotLoading(",
        "AddWhileFiring(",
        "AlreadyFired(",
        "WrongLoadStatus(",
        "NotWaiting(",
        "EmptyLoad(",
        "FiredLoadNotDeletable(",
    ):
        assert error not in source, error


# --- deleting a load started by mistake ----------------------------------------------------


def delete(console: Console, typed: str | None = None, *, version: int | None = None) -> httpx2.Response:
    fields = {"version": str(load_of(console).version if version is None else version)}
    if typed is not None:
        fields |= {"confirm": "1", "typed_id": typed}
    return console.post("/console/loads/L-1/delete", fields)


@pytest.mark.parametrize("firing", [False, True])
def test_a_live_load_offers_delete_at_the_top_by_its_title(staff: Console, firing: bool) -> None:
    staff.drop_off(1)
    start(staff)
    add(staff, "AC-1")
    if firing:
        staff.post("/console/loads/L-1/start-firing", {"version": str(load_of(staff).version)})
    page = text(staff.get("/console/loads/L-1"))
    head = page.split('class="page-head"')[1].split('class="steps')[0]
    assert 'action="/console/loads/L-1/delete"' in head  # above the steps, not among the panels
    assert 'class="button-danger-quiet"' in head
    assert "Delete L-1…" in head
    assert page.count('action="/console/loads/L-1/delete"') == 1
    assert 'name="typed_id"' not in page  # the confirmation comes only after asking


def test_delete_asks_first_and_names_what_goes_back_to_waiting(staff: Console) -> None:
    staff.drop_off(1)
    staff.drop_off(2)
    start(staff)
    add(staff, "AC-1")
    add(staff, "AC-2")

    asked = delete(staff)

    assert asked.status_code == 200
    page = text(asked)
    assert "Delete load L-1?" in page
    assert "This can't be undone." in page
    assert "its notes are removed with it" in page
    assert "2 drop-offs in it go back to the waiting list" in page
    assert "AC-1, AC-2" in page
    assert 'name="typed_id"' in page
    assert "Delete L-1 for good" in page
    assert "Delete L-1…" not in page  # the button that asked is gone while asking
    assert "never for a real test firing" in page
    assert load_of(staff).status is LoadStatus.LOADING
    assert state(staff, DropOffId(1)) is DropOffState.IN_LOAD


@pytest.mark.parametrize("typed", ["", "L-2", "AC-1", "yes", "L-11"])
def test_delete_refuses_unless_the_load_id_is_typed_exactly(staff: Console, typed: str) -> None:
    staff.drop_off(1)
    start(staff)
    add(staff, "AC-1")

    refused = delete(staff, typed)

    assert refused.status_code == 400
    assert "Type L-1 exactly to delete this load." in text(refused)
    assert "Delete load L-1?" in text(refused)  # still asking
    assert load_of(staff).status is LoadStatus.LOADING
    assert state(staff, DropOffId(1)) is DropOffState.IN_LOAD


@pytest.mark.parametrize("typed", ["L-1", " l-1 "])
def test_delete_with_the_id_typed_deletes_and_returns_to_the_list(
    staff: Console, typed: str, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    staff.drop_off(1)
    start(staff)
    add(staff, "AC-1")

    done = delete(staff, typed)

    assert done.status_code == 303
    assert done.headers["location"] == "/console/loads?done=deleted&load=L-1"
    assert load_of(staff).status is LoadStatus.DELETED
    assert state(staff, DropOffId(1)) is DropOffState.WAITING
    listed = text(staff.get(done.headers["location"]))
    assert "Load L-1 deleted. Its drop-offs are back in the waiting list." in listed
    assert "/console/loads/L-1" not in listed
    assert staff.get("/console/loads/L-1").status_code == 404
    assert delete(staff, "L-1").status_code == 404
    assert ("load_deleted", STAFF) in events(caplog)


def test_a_firing_load_can_be_deleted_with_a_warning(staff: Console) -> None:
    staff.drop_off(1)
    start(staff)
    add(staff, "AC-1")
    staff.post("/console/loads/L-1/start-firing", {"version": str(load_of(staff).version)})

    asked = text(delete(staff))
    assert "This load is firing. Delete it only if it was never really put in the kiln." in re.sub(
        r"</?strong>", "", asked
    )
    assert delete(staff, "L-1").status_code == 303
    assert state(staff, DropOffId(1)) is DropOffState.WAITING


def test_a_fired_load_cannot_be_deleted(staff: Console) -> None:
    staff.drop_off(1)
    start(staff)
    add(staff, "AC-1")
    fire(staff)
    assert "/console/loads/L-1/delete" not in text(staff.get("/console/loads/L-1"))

    for answer in (delete(staff), delete(staff, "L-1")):
        assert answer.status_code == 400
        assert "Load L-1 is fired: a fired load can't be deleted." in text(answer)
    assert load_of(staff).status is LoadStatus.FIRED


def test_delete_from_a_stale_page_is_a_conflict(staff: Console) -> None:
    staff.drop_off(1)
    start(staff)
    shown = load_of(staff).version
    add(staff, "AC-1")

    answer = delete(staff, "L-1", version=shown)

    assert answer.status_code == 409
    assert "L-1 changed while you were working" in text(answer)
    assert load_of(staff).status is LoadStatus.LOADING


def test_a_delete_with_too_many_notes_is_refused_not_a_500(staff: Console) -> None:
    start(staff)
    load = load_of(staff)
    studio = staff.world.studio()
    notes = [a_note(number, load, glaze_types=(), clay_bodies=(), studio=studio) for number in range(1, 100)]
    staff.world.records.commit([Put(note) for note in notes])

    answer = delete(staff, "L-1")

    assert answer.status_code == 400
    assert "Load L-1 has more than 98 notes, so it can't be deleted. Remove some of its notes first." in text(
        answer
    )
    assert load_of(staff).status is LoadStatus.LOADING


def test_the_deleted_notice_never_echoes_what_is_in_the_address(staff: Console) -> None:
    page = text(staff.get("/console/loads?done=deleted&load=<b>hi</b>"))
    assert "deleted" not in page.split("<h2>Loads</h2>", 1)[1].split("Start a load", 1)[0]
    assert "<b>hi</b>" not in page


def test_a_delete_that_may_not_have_landed_says_so(staff: Console) -> None:
    from asmbly_ceramics.ports.records import CommitOutcomeUnknown

    start(staff)
    staff.world.records.fail_next_commit_with = CommitOutcomeUnknown("RequestTimeout")

    answer = delete(staff, "L-1")

    assert answer.status_code == 503
    assert "That may or may not have been saved." in text(answer)


# --- test firings (#42) ----------------------------------------------------------------------


def test_start_test_load(staff: Console) -> None:
    form = text(staff.get("/console/loads"))
    assert 'name="test" value="1"' in form
    assert "This is a test firing" in form

    answer = staff.post(
        "/console/loads", {"kiln": "athena", "firing_type": "bisque", "date": "2026-11-13", "test": "1"}
    )

    assert answer.status_code == 303
    assert load_of(staff).test is True


@pytest.mark.parametrize("value", ["on", "true", "yes", "0", "", "1 "])
def test_test_checkbox_other_value_is_false(staff: Console, value: str) -> None:
    fields = {"kiln": "athena", "firing_type": "bisque", "date": "2026-11-13", "test": value}
    assert staff.post("/console/loads", fields).status_code == 303
    assert load_of(staff).test is False


def test_a_refused_start_keeps_the_test_box_ticked(staff: Console) -> None:
    answer = staff.post(
        "/console/loads", {"kiln": "athena", "firing_type": "bisque", "date": "x", "test": "1"}
    )
    assert answer.status_code == 400
    assert 'name="test" value="1" checked' in answer.text


def test_empty_test_load_can_start_firing(staff: Console) -> None:
    staff.post(
        "/console/loads", {"kiln": "athena", "firing_type": "bisque", "date": "2026-11-13", "test": "1"}
    )
    page = text(staff.get("/console/loads/L-1"))
    assert "disabled" not in page.split("Start firing")[0].rsplit("<button", 1)[1]
    assert "Add a drop-off first." not in page

    fire(staff)

    assert load_of(staff).status is LoadStatus.FIRED
    assert send_all(staff.world) == []  # no one is emailed


def test_empty_test_load_fire_confirm_says_no_one_emailed(staff: Console) -> None:
    staff.post(
        "/console/loads", {"kiln": "athena", "firing_type": "bisque", "date": "2026-11-13", "test": "1"}
    )
    v = str(load_of(staff).version)
    assert staff.post("/console/loads/L-1/start-firing", {"version": v}).status_code == 303
    asked = staff.post("/console/loads/L-1/fire", {"version": str(load_of(staff).version)})
    assert asked.status_code == 200
    assert "The load is empty. No one is emailed." in text(asked)
    assert "This emails" not in text(asked)


def test_test_tag_on_lists_and_page(staff: Console) -> None:
    staff.post(
        "/console/loads", {"kiln": "athena", "firing_type": "bisque", "date": "2026-11-13", "test": "1"}
    )
    start(staff)  # L-2, not a test
    listed = text(staff.get("/console/loads"))
    assert listed.count('<span class="tag">Test</span>') == 1
    assert 'L-1</span></a> <span class="tag">Test</span>' in listed
    assert '<span class="tag">Test</span>' in text(staff.get("/console/loads/L-1"))
    assert '<span class="tag">Test</span>' not in text(staff.get("/console/loads/L-2"))

    fire(staff)  # the fired list tags it too
    fired_list = text(staff.get("/console/loads")).split("Past loads")[1]
    assert 'L-1</span></a> <span class="tag">Test</span>' in fired_list


def test_change_load_marks_test(staff: Console) -> None:
    start(staff)
    page = text(staff.get("/console/loads/L-1?edit=details"))
    assert 'id="edit-test" name="test" value="1"' in page

    fields = edit_fields(staff, "athena", "bisque", "2026-11-13") | {"test": "1"}
    assert staff.post("/console/loads/L-1/edit", fields).status_code == 303
    assert load_of(staff).test is True
    assert 'id="edit-test" name="test" value="1" checked' in text(
        staff.get("/console/loads/L-1?edit=details")
    )

    fields = edit_fields(staff, "athena", "bisque", "2026-11-13")  # the box left unticked
    assert staff.post("/console/loads/L-1/edit", fields).status_code == 303
    assert load_of(staff).test is False


# --- test drop-offs (#77) ------------------------------------------------------------------

NOTE_LINES = f"{TEST_DROP_OFF_NOTE}\nAnd <b>slip</b> on one tile."
NOTE_SHOWN = html.escape(NOTE_LINES)


def contents_of(page: str) -> str:
    """The table of what is in the load, not the waiting tray or the add field."""
    return page.split('id="load"')[1].split("</section>")[0].split('id="add"')[0]


def test_a_test_drop_off_is_tagged_where_it_can_be_added(staff: Console) -> None:
    staff.drop_off(1, name="Robin Example", test=True, test_note=TEST_DROP_OFF_NOTE)
    staff.drop_off(2, name="Robin Sample")
    start(staff)

    tray = staff.get("/console/loads/L-1").text.split('id="waiting"')[1]
    assert f'class="mono tray-id">AC-1 {TEST_TAG}</td>' in tray
    assert 'class="mono tray-id">AC-2</td>' in tray

    found = add(staff, "robin").text.split("Waiting drop-offs matching")[1].split("</table>")[0]
    assert f'<td class="mono">AC-1 {TEST_TAG}</td>' in found
    assert '<td class="mono">AC-2</td>' in found
    assert TEST_DROP_OFF_NOTE not in tray + found


def test_a_load_shows_what_is_being_tested(staff: Console) -> None:
    """While loading, firing and fired, and after the close, which keeps both (decision 0011)."""
    staff.drop_off(1, test=True, test_note=NOTE_LINES)
    staff.drop_off(2, test=True)
    staff.drop_off(3)
    start(staff)
    for id in ("AC-1", "AC-2", "AC-3"):
        add(staff, id)

    def check(name: str) -> None:
        contents = contents_of(staff.get("/console/loads/L-1").text)
        assert f">AC-1</a> {TEST_TAG}</td>" in contents
        note_row = contents.split('<tr class="has-note">')[1].split("<tr>")[1].split("</tr>")[0]
        assert "What is being tested in AC-1:" in note_row  # for a screen reader: whose note
        assert f'<p class="note-text">{NOTE_SHOWN}</p></td>' in note_row
        columns = contents.split("</thead>")[0].count("<th ")
        assert f'<td colspan="{columns}" class="test-note">' in note_row  # the table's full width
        assert f">AC-2</a> {TEST_TAG}</td>" in contents
        assert ">AC-3</a></td>" in contents
        assert contents.count(f"<td>{name}</td>") == 3
        assert contents.count("test-note") == 1  # no note, no row

    check(TEST_NAME)
    version = str(load_of(staff).version)
    assert staff.post("/console/loads/L-1/start-firing", {"version": version}).status_code == 303
    check(TEST_NAME)
    version = str(load_of(staff).version)
    fired = staff.post("/console/loads/L-1/fire", {"version": version, "confirm": "1"})
    assert fired.status_code == 303
    check(TEST_NAME)
    send_all(staff.world)
    staff.world.clock.advance(timedelta(days=40))
    assert len(staff.world.close().closed) == 3
    check("Closed")


@pytest.mark.parametrize("test_firing", [True, False])
@pytest.mark.parametrize("test_piece", [True, False])
def test_a_test_drop_off_goes_in_any_load(staff: Console, test_firing: bool, test_piece: bool) -> None:
    """The drop-off's tick and the load's "test firing" never set or block each other (#77)."""
    fields = {"kiln": "athena", "firing_type": "bisque", "date": "2026-11-13"}
    staff.post("/console/loads", fields | ({"test": "1"} if test_firing else {}))
    id = staff.drop_off(1, test=test_piece)

    assert add(staff, str(id)).headers["location"].startswith("/console/loads/L-1")
    fire(staff)

    assert load_of(staff).members == (id,)
    assert load_of(staff).test is test_firing
    assert drop_off_of(staff, id).test is test_piece
    assert drop_off_of(staff, id).state is DropOffState.FIRED


# --- the firing record (#42) ---------------------------------------------------------------

CONE_6 = STARTING_CONES[2].id


def save_record(
    console: Console, fields: dict[str, str], *, load: LoadId = L_1, version: str = ""
) -> httpx2.Response:
    """As the form posts it: every field, the stored ones kept unless `fields` changes them."""
    stored = console.world.records.load(load)
    kept = record_values(stored.record) if stored is not None else {}
    kept = {name: value for name, value in kept.items() if value != "none"}  # sent by a box
    v = version or str(load_of(console, load).version)
    return console.post(f"/console/loads/{load}/record", {"version": v} | kept | fields)


def test_record_saved_redirects_and_shows(staff: Console) -> None:
    staff.drop_off(1)
    start(staff)
    add(staff, "AC-1")
    fields = {
        "percent_full": "80",
        "cone": CONE_6,
        "speed": "slow",
        "firing_time": "11:38",
        "max_temp_f": "2236",
        "cost": "8.19",
    }

    answer = save_record(staff, fields)

    assert answer.status_code == 303
    assert answer.headers["location"] == "/console/loads/L-1?done=record"
    record = load_of(staff).record
    assert (record.percent_full, record.max_temp_f, record.cost_cents, record.firing_minutes) == (
        80,
        2236,
        819,
        698,
    )
    assert load_of(staff).members == (DropOffId(1),)  # nothing else changed
    page = text(staff.get(answer.headers["location"]))
    assert "Firing record saved." in page
    assert 'name="percent_full" value="80"' in page
    assert 'name="cost" value="8.19"' in page
    assert re.search(
        rf'<input type="radio" class="visually-hidden" id="rec-cone-\d+" name="cone" '
        rf'value="{CONE_6}" checked>',
        page,
    )
    assert (
        '<input type="radio" class="visually-hidden" id="rec-speed-1" name="speed" value="slow" checked>'
        in page
    )
    assert "Firing record: % full: 80%" in page  # the history line


FULL_FIELDS = {
    "percent_full": "80",
    "firing_number": "142",
    "all_time_number": "1318",
    "cone": CONE_6,
    "speed": "slow",
    "preheat_hours": "8",
    "hold_minutes": "10",
    "firing_time": "11:38",
    "cost": "8.19",
    "max_temp_f": "2236",
    "board_temp_f": "98",
    "cone_top": "90",
    "cone_center": "100",
    "cone_bottom_none": "1",
}


def fired_with(console: Console, fields: dict[str, str]) -> str:
    """A fired load with `fields` saved in its record: the load page's text."""
    console.drop_off(1)
    start(console)
    add(console, "AC-1")
    fire(console)
    assert save_record(console, fields).status_code == 303
    return text(console.get("/console/loads/L-1"))


EDIT_RECORD = (
    '<a class="button button-quiet" href="/console/loads/L-1?edit=record#rec-percent_full">'
    "Edit firing record</a>"
)
RECORD_CANCEL = '<a class="cancel" href="/console/loads/L-1#record">Cancel</a>'


def readout_of(page: str) -> str:
    return page[page.index('class="readout"') : page.index(EDIT_RECORD)]


def test_the_form_stays_open_until_the_load_is_fired(staff: Console) -> None:
    start(staff)  # the firing type's default program is recorded already
    assert save_record(staff, {"max_temp_f": "2236"}).status_code == 303

    page = text(staff.get("/console/loads/L-1"))

    assert 'class="readout"' not in page
    assert "Edit firing record" not in page
    assert RECORD_CANCEL not in page
    assert 'name="max_temp_f" value="2236"' in page


def test_a_fired_load_shows_its_record_as_a_readout_with_the_form_behind_edit(staff: Console) -> None:
    page = fired_with(
        staff,
        {"cone": CONE_6, "max_temp_f": "2236", "cost": "8.19", "cone_top": "90", "cone_bottom_none": "1"},
    )

    readout = readout_of(page)
    assert '<dt>Cone</dt><dd class="card-number">^6</dd>' in readout
    assert '<dt>Max temp</dt><dd class="card-number">2,236 °F</dd>' in readout
    assert '<dt>Cost</dt><dd class="card-number">$8.19</dd>' in readout
    assert '<dt>Speed</dt><dd class="card-number">Slow</dd>' in readout  # the default program
    not_recorded = '—<span class="visually-hidden"> not recorded</span>'
    assert f'<dt>Firing time</dt><dd class="card-number">{not_recorded}</dd>' in readout
    low, high = CONE_READING_RANGE
    assert f'<meter min="{low}" max="{high}" value="90" aria-hidden="true">' in readout
    assert "<dt>Bottom cone</dt>\n        <dd>no cone<span" in readout
    assert f"<dt>Center cone</dt>\n        <dd>{not_recorded}<span" in readout
    assert EDIT_RECORD in page  # read first: one tap opens the form
    assert 'action="/console/loads/L-1/record"' not in page


def test_the_readout_shows_every_recorded_field(staff: Console) -> None:
    readout = readout_of(fired_with(staff, FULL_FIELDS))
    for name in RECORD_FIELDS:
        assert f"<dt>{RECORD_LABELS[name]}</dt>" in readout, name
    assert "<dt>All-time number</dt><dd>1,318</dd>" in readout  # the line under the tiles


def test_a_fired_load_with_nothing_recorded_shows_the_form(staff: Console) -> None:
    page = fired_with(staff, dict.fromkeys(RECORD_FIELDS, ""))
    assert 'class="readout"' not in page
    assert "Edit firing record" not in page
    assert '<input type="radio" class="visually-hidden" id="rec-cone" name="cone" value="" checked>' in page


def test_a_refused_save_opens_the_form_behind_edit(staff: Console) -> None:
    fired_with(staff, {"cost": "8.19"})
    page = text(save_record(staff, {"cost": "lots"}))
    assert 'name="cost" value="lots"' in page
    assert RECORD_CANCEL in page
    assert EDIT_RECORD not in page


def test_the_form_stays_open_while_firing(staff: Console) -> None:
    staff.drop_off(1)
    start(staff)
    add(staff, "AC-1")
    v = str(load_of(staff).version)
    assert staff.post("/console/loads/L-1/start-firing", {"version": v}).status_code == 303
    assert load_of(staff).status is LoadStatus.FIRING
    page = text(staff.get("/console/loads/L-1"))
    assert 'class="readout"' not in page
    assert "Edit firing record" not in page


def test_a_conflict_on_a_fired_load_shows_the_stored_readout_once_and_opens_the_form(staff: Console) -> None:
    fired_with(staff, {"max_temp_f": "2236"})
    page = text(save_record(staff, {"percent_full": "70"}, version="99"))
    stored_now = page[page.index('id="record-now"') : page.index("The form below still holds")]
    assert '<dt>Max temp</dt><dd class="card-number">2,236 °F</dd>' in stored_now
    assert page.count('class="readout"') == 1
    assert RECORD_CANCEL in page  # the form is open beside the stored record
    assert 'name="percent_full" value="70"' in page


def test_a_cone_not_in_the_list_checks_no_choice_and_marks_the_group(staff: Console) -> None:
    start(staff)
    page = text(save_record(staff, {"cone": "item-99"}))
    cone_inputs = re.findall(r'<input type="radio"[^>]* name="cone"[^>]*>', page)
    assert cone_inputs
    assert not any(" checked" in tag for tag in cone_inputs)
    assert re.search(
        r'role="radiogroup" aria-labelledby="rec-cone-label" aria-describedby="rec-cone-error"', page
    )


def test_a_suggested_firing_number_keeps_the_fired_form_open_until_saved(staff: Console) -> None:
    start(staff)
    empty = staff.post(
        "/console/loads/L-1/edit", edit_fields(staff, "athena", "bisque", "2026-11-13") | {"test": "1"}
    )
    assert empty.status_code == 303
    assert save_record(staff, {"firing_number": "41", "all_time_number": "300"}).status_code == 303
    fire(staff)
    staff.world.clock.advance(timedelta(hours=1))
    staff.drop_off(1)
    start(staff)  # L-2 on the same kiln: its numbers are suggested, not saved
    add(staff, "AC-1", load=LoadId(2))
    fire(staff, LoadId(2))

    page = text(staff.get("/console/loads/L-2"))

    assert 'name="firing_number" value="42"' in page
    assert "Suggested from Athena's firing count." in page
    # The hint is the block-set string `_record.html` passes to `_controls.html`: it keeps
    # its id, and the field is described by it.
    assert '<p class="hint" id="rec-firing_number-hint">Suggested from Athena' in page
    assert 'id="rec-firing_number" name="firing_number" value="42"' in page
    assert 'aria-describedby="rec-firing_number-hint"' in page
    assert "Edit firing record" not in page  # open, so the suggestion is seen and saved
    assert (
        save_record(staff, {"firing_number": "42", "all_time_number": "301"}, load=LoadId(2)).status_code
        == 303
    )
    assert 'href="/console/loads/L-2?edit=record#rec-percent_full">Edit firing record</a>' in text(
        staff.get("/console/loads/L-2")
    )


def test_the_dash_choice_clears_the_cone_and_speed(staff: Console) -> None:
    start(staff)
    assert save_record(staff, {"cone": CONE_6, "speed": "fast"}).status_code == 303
    assert save_record(staff, {"cone": "", "speed": ""}).status_code == 303
    program = load_of(staff).record.program
    assert (program.cone, program.speed) == (None, None)


def test_record_invalid_fields_shown_and_kept(staff: Console) -> None:
    start(staff)
    before = load_of(staff)

    answer = save_record(staff, {"percent_full": "101", "cost": "lots", "max_temp_f": "2236"})

    assert answer.status_code == 422
    page = text(answer)
    assert "Check the firing record: 2 fields need fixing." in page
    assert "Enter a whole number from 0 to 100." in page
    assert "Enter the cost in dollars, like 8.19, up to $100.00." in page
    assert 'name="max_temp_f" value="2236"' in page  # what was typed stays
    assert 'name="cost" value="lots"' in page
    assert 'aria-describedby="rec-cost-error"' in page
    assert '<a href="#rec-percent_full">% full: ' in page
    assert load_of(staff) == before


def test_markup_typed_in_the_record_or_a_step_time_is_escaped(staff: Console) -> None:
    start(staff)
    markup = '"><script>x()</script>'

    record = save_record(staff, {"cost": markup})
    step = correct(staff, "started", markup)

    for answer in (record, step):
        assert answer.status_code == 422
        assert "<script>" not in answer.text
        assert "&lt;script&gt;" in answer.text
    assert 'name="cost" value="&#34;&gt;&lt;script&gt;' in record.text
    assert 'name="at" value="&#34;&gt;&lt;script&gt;' in step.text


def test_a_refused_record_takes_the_focus_from_the_add_field(staff: Console) -> None:
    start(staff)  # loading: the add field has the focus on an ordinary page
    assert re.search(r'<input type="text" id="drop_off"[^>]* autofocus', staff.get("/console/loads/L-1").text)

    for answer in (save_record(staff, {"cost": "lots"}), save_record(staff, {"cost": "1"}, version="99")):
        page = answer.text
        assert answer.status_code in (409, 422)
        assert 'id="record-summary" autofocus' in page
        assert page.count("autofocus") == 1


def test_record_conflict_message(staff: Console) -> None:
    start(staff)
    before = load_of(staff)
    answer = save_record(staff, {"percent_full": "70"}, version="99")
    assert answer.status_code == 409
    assert "Someone else changed this load. Check it and save again." in text(answer)
    assert 'name="percent_full" value="70"' in answer.text
    assert load_of(staff) == before


def test_record_conflict_shows_the_stored_record_beside_the_typed_one(staff: Console) -> None:
    start(staff)
    stale = str(load_of(staff).version)
    assert save_record(staff, {"max_temp_f": "2236", "cone": CONE_6}).status_code == 303  # someone else

    typed = {"version": stale, "percent_full": "70"}  # the form as the stale page sent it
    answer = staff.post("/console/loads/L-1/record", typed)

    assert answer.status_code == 409
    page = text(answer)
    stored_now = page[page.index('id="record-now"') : page.index("The form below still holds")]
    assert "The record as it is saved now" in stored_now
    assert '<dt>Max temp</dt><dd class="card-number">2,236 °F</dd>' in stored_now
    assert '<dt>Cone</dt><dd class="card-number">^6</dd>' in stored_now
    assert page.count('class="readout"') == 1  # shown once, as the record stored now
    assert "Edit firing record" not in page  # loading: the form stays open
    assert 'name="percent_full" value="70"' in page  # what was typed stays in the form
    assert 'name="max_temp_f" value=""' in page  # the typed form didn't hold it
    assert f'name="version" value="{load_of(staff).version}"' in page
    assert load_of(staff).record.max_temp_f == 2236


def test_record_conflict_on_an_empty_record_says_nothing_is_recorded(staff: Console) -> None:
    start(staff)
    cleared = dict.fromkeys(RECORD_FIELDS, "")
    assert save_record(staff, cleared).status_code == 303  # the default program cleared
    answer = save_record(staff, {"percent_full": "70"}, version="99")
    assert answer.status_code == 409
    assert "Nothing is recorded." in text(answer)


def test_a_refused_record_without_a_conflict_shows_no_stored_record(staff: Console) -> None:
    start(staff)
    answer = save_record(staff, {"cost": "lots"})
    assert answer.status_code == 422
    assert "The record as it is saved now" not in text(answer)


def test_record_on_fired_load(staff: Console) -> None:
    staff.drop_off(1)
    start(staff)
    add(staff, "AC-1")
    fire(staff)
    send_all(staff.world)  # the received and ready emails

    answer = save_record(staff, {"board_temp_f": "212"})

    assert answer.status_code == 303
    assert load_of(staff).status is LoadStatus.FIRED
    assert load_of(staff).record.board_temp_f == 212
    assert send_all(staff.world) == []  # no email queued by the save
    assert 'id="record"' in text(staff.get("/console/loads/L-1"))


def test_record_needs_csrf(staff: Console) -> None:
    start(staff)
    before = load_of(staff)
    v = str(before.version)
    answer = staff.post("/console/loads/L-1/record", {"version": v, "percent_full": "50"}, csrf=False)
    assert answer.status_code == 403
    assert load_of(staff) == before


def test_record_not_in_group_not_allowed(console: Console) -> None:
    console.world.start_load(ATHENA, ItemId("bisque"), None, STAFF_MEMBER)
    console.sign_in(groups=("front-desk",), username=OUTSIDER)
    answer = console.post("/console/loads/L-1/record", {"version": "1", "percent_full": "50"})
    assert answer.status_code == 403
    assert "You don't have access to the ceramics console." in text(answer)
    assert load_of(console).record.percent_full is None


def test_record_signed_out_says_to_sign_in(console: Console) -> None:
    console.world.start_load(ATHENA, ItemId("bisque"), None, STAFF_MEMBER)
    answer = console.post("/console/loads/L-1/record", {"version": "1", "percent_full": "50"}, csrf=False)
    assert answer.status_code == 401
    assert "Sign in and try again." in text(answer)
    assert load_of(console).record.percent_full is None


def test_record_unknown_load_404(staff: Console) -> None:
    assert save_record(staff, {"percent_full": "50"}, load=LoadId(9), version="1").status_code == 404
    assert staff.post("/console/loads/x/record", {"version": "1"}).status_code == 404


def test_record_full_form_accepted(staff: Console) -> None:
    start(staff)
    fields = dict.fromkeys(RECORD_FIELDS, "") | {
        "percent_full": "90",
        "cone_top": "100",
        "cone_top_none": "1",
        "cone_center_none": "1",
        "cone_bottom_none": "1",
    }
    assert len(fields) + 2 == 19  # with version and csrf

    answer = save_record(staff, fields)

    assert answer.status_code == 303
    record = load_of(staff).record
    assert record.percent_full == 90
    assert (record.cone_top, record.cone_center, record.cone_bottom) == (NO_CONE, NO_CONE, NO_CONE)


def test_record_no_cone_checkbox(staff: Console) -> None:
    start(staff)
    assert save_record(staff, {"cone_top": "", "cone_top_none": "1", "cone_center": "75"}).status_code == 303
    record = load_of(staff).record
    assert (record.cone_top, record.cone_center, record.cone_bottom) == (NO_CONE, 75, None)
    page = staff.get("/console/loads/L-1").text
    assert 'id="rec-cone_top-none" name="cone_top_none" value="1" checked' in page
    assert 'name="cone_top" value=""' in page
    assert 'id="rec-cone_center-none" name="cone_center_none" value="1">' in page
    assert save_record(staff, {"cone_top_none": "yes"}).status_code == 303  # not "1": not ticked
    assert load_of(staff).record.cone_top is None


def test_record_limits_match_domain(staff: Console) -> None:
    start(staff)
    page = staff.get("/console/loads/L-1").text
    for name, (low, high) in WHOLE_RANGES.items():
        tag = re.search(rf'<input type="number" id="rec-{name}"[^>]*>', page)
        assert tag is not None, name
        assert f'min="{low}" max="{high}"' in tag.group(0), name
        assert "maxlength" not in tag.group(0), name  # does nothing on a number field
        assert 'inputmode="numeric"' in tag.group(0), name
    for name in WITNESS_CONES:  # text: a stray number never blocks a ticked "No cone"
        tag = re.search(rf'<input type="text" id="rec-{name}"[^>]*>', page)
        assert tag is not None, name
        assert f'maxlength="{CONE_READING_TEXT_MAX}"' in tag.group(0), name
        assert 'inputmode="numeric"' in tag.group(0), name
        assert " max=" not in tag.group(0), name
    firing_time = re.search(r'<input type="text" id="rec-firing_time"[^>]*>', page)
    cost = re.search(r'<input type="text" id="rec-cost"[^>]*>', page)
    assert firing_time is not None
    assert cost is not None
    assert f'maxlength="{FIRING_TIME_TEXT_MAX}"' in firing_time.group(0)
    assert len(f"{FIRING_MINUTES_MAX // 60}:00") == FIRING_TIME_TEXT_MAX
    assert f'maxlength="{COST_TEXT_MAX}"' in cost.group(0)
    assert 'inputmode="decimal"' in cost.group(0)
    assert len(f"${COST_CENTS_MAX // 100}.00") == COST_TEXT_MAX


def test_record_suggests_firing_numbers(staff: Console) -> None:
    start(staff)
    fire_empty = staff.post(
        "/console/loads/L-1/edit", edit_fields(staff, "athena", "bisque", "2026-11-13") | {"test": "1"}
    )
    assert fire_empty.status_code == 303
    assert save_record(staff, {"firing_number": "41", "all_time_number": "300"}).status_code == 303
    fire(staff)
    start(staff)  # L-2 on the same kiln

    page = text(staff.get("/console/loads/L-2"))

    assert 'name="firing_number" value="42"' in page
    assert 'name="all_time_number" value="301"' in page
    assert "Suggested from Athena's firing count." in page
    assert load_of(staff, LoadId(2)).record.firing_number is None  # only a suggestion


# --- the steps and correcting their times (#42) ----------------------------------------------


def correct(console: Console, step: str, at: str, *, version: str = "") -> httpx2.Response:
    v = version or str(load_of(console).version)
    return console.post(f"/console/loads/L-1/steps/{step}/time", {"version": v, "at": at})


def empty_test_fired(console: Console) -> None:
    console.post(
        "/console/loads", {"kiln": "athena", "firing_type": "bisque", "date": "2026-11-13", "test": "1"}
    )
    fire(console)


def timeline_of(page: str) -> str:
    """The Timeline card: one line per reached step."""
    return page[page.index('id="timeline"') : page.index("</section>", page.index('id="timeline"'))]


def timeline_lines(page: str) -> list[str]:
    """Each line of the Timeline, as plain text."""
    card = timeline_of(page)
    lines = re.findall(r"<li[^>]*>(.*?)</li>", card, flags=re.DOTALL)
    return [" ".join(html.unescape(re.sub(r"<[^>]+>", " ", line)).split()) for line in lines]


def test_steps_show_who_and_when(staff: Console) -> None:
    start(staff)
    page = text(staff.get("/console/loads/L-1"))
    assert timeline_lines(page) == [f"Loading · {STAFF} · {austin_time(NOW)} Edit when and who for Loading"]
    assert 'action="/console/loads/L-1/steps/started/time"' not in page  # read first: Edit opens it

    staff.world.clock.advance(timedelta(minutes=5))
    empty = staff.post(
        "/console/loads/L-1/edit", edit_fields(staff, "athena", "bisque", "2026-11-13") | {"test": "1"}
    )
    assert empty.status_code == 303
    fire(staff)
    page = text(staff.get("/console/loads/L-1"))
    assert [line.split(" · ")[:2] for line in timeline_lines(page)] == [
        ["Loading", STAFF],
        ["Firing", STAFF],
        ["Fired", STAFF],
    ]
    assert "When it started firing, Austin time" in text(staff.get("/console/loads/L-1?edit=step-firing"))
    fired_form = text(staff.get("/console/loads/L-1?edit=step-fired"))
    assert "Changes the load's time only. Its drop-offs keep theirs." in fired_form
    assert '<li aria-current="step"><span class="step-label">3 Fired</span></li>' in page


def test_old_load_firing_not_recorded(staff: Console) -> None:
    staff.drop_off(1)
    start(staff)
    add(staff, "AC-1")
    fire(staff)
    old = replace(load_of(staff), fired_by=None, firing_started_by=None, firing_started_at=None)
    staff.world.records.commit([Update(old)])  # a load made before #42

    page = text(staff.get("/console/loads/L-1"))

    assert timeline_lines(page)[1] == "Firing · not recorded · not recorded Edit when and who for Firing"
    assert timeline_lines(page)[2].startswith("Fired · not recorded · ")


def test_step_time_corrected(staff: Console) -> None:
    empty_test_fired(staff)
    staff.world.clock.advance(timedelta(hours=3))
    fired_at = load_of(staff).fired_at
    assert fired_at is not None
    local = (fired_at + timedelta(hours=1)).astimezone(STUDIO_TZ).strftime("%Y-%m-%dT%H:%M")

    answer = correct(staff, "fired", local)

    assert answer.status_code == 303
    assert answer.headers["location"] == "/console/loads/L-1?done=time"
    assert load_of(staff).fired_at == fired_at + timedelta(hours=1)
    assert load_of(staff).fired_by == STAFF  # a time correction leaves who as it was
    page = text(staff.get(answer.headers["location"]))
    assert "Time corrected." in page
    assert "Corrected when it was fired:" in page  # the history keeps the old time
    assert timeline_lines(page)[2] == (
        f"Fired · {STAFF} · {austin_time(fired_at + timedelta(hours=1))} Edit when and who for Fired"
    )
    assert 'action="/console/loads/L-1/steps/fired/time"' not in page  # back in read mode


@pytest.mark.parametrize(
    "typed",
    [
        "",
        "yesterday",
        "2026-11-13 12:30",
        "2026-13-40T25:00",
        "9999-12-31T23:59",
        "x" * 40,
    ],
)
def test_step_time_malformed(staff: Console, typed: str) -> None:
    start(staff)
    before = load_of(staff)
    answer = correct(staff, "started", typed)
    assert answer.status_code == 422
    page = text(answer)
    assert "Enter a date and time." in page
    assert 'aria-describedby="step-started-error"' in page
    assert 'class="edit-panel"' in timeline_of(page)  # its line stays open, with the error
    assert re.search(r'id="step-started-at"[^>]* autofocus', page)
    assert load_of(staff) == before


@pytest.mark.parametrize("typed", ["0001-01-01T00:00", f"{STEP_TIME_YEAR_MIN - 1}-12-31T23:59"])
def test_step_time_before_the_earliest_year_is_refused_by_the_domain(staff: Console, typed: str) -> None:
    start(staff)
    before = load_of(staff)
    answer = correct(staff, "started", typed)
    assert answer.status_code == 422
    assert f"Enter a time from {STEP_TIME_YEAR_MIN} on." in text(answer)
    assert f'value="{typed}"' in answer.text  # kept
    assert load_of(staff) == before


def test_a_malformed_time_for_a_step_with_no_form_says_why_above(staff: Console) -> None:
    start(staff)  # loading: "fired" has no "Correct time" field to show a refusal by
    before = load_of(staff)
    answer = correct(staff, "fired", "yesterday")
    assert answer.status_code == 422
    page = text(answer)
    assert "hasn't reached fired" in page
    assert 'class="notice notice-error" role="alert"' in page
    assert "Enter a date and time." not in page
    assert load_of(staff) == before


def _stored_at(console: Console, at: datetime) -> None:
    load = load_of(console)
    console.world.records.commit([Update(replace(load, started_at=at))])


def test_saving_an_unchanged_time_in_the_repeated_hour_keeps_the_stored_one(staff: Console) -> None:
    start(staff)
    second = datetime(2026, 11, 1, 1, 30, tzinfo=STUDIO_TZ, fold=1)  # 1:30 am CST, the second time
    _stored_at(staff, second)
    before = load_of(staff)
    page = staff.get("/console/loads/L-1?edit=step-started").text
    shown = re.search(r'id="step-started-at" name="at" value="([^"]*)"', page)
    assert shown is not None
    assert shown.group(1) == "2026-11-01T01:30"

    answer = correct(staff, "started", shown.group(1))

    assert answer.status_code == 303
    assert load_of(staff) == before  # not moved an hour earlier, and no history line
    assert load_of(staff).started_at == second


def test_a_changed_time_in_the_repeated_hour_is_read_as_the_first(staff: Console) -> None:
    start(staff)
    _stored_at(staff, datetime(2026, 11, 1, 0, 30, tzinfo=STUDIO_TZ))
    answer = correct(staff, "started", "2026-11-01T01:15")
    assert answer.status_code == 303
    assert load_of(staff).started_at == datetime(2026, 11, 1, 6, 15, tzinfo=UTC)  # 1:15 am CDT


def test_a_time_the_clocks_skip_is_refused(staff: Console) -> None:
    start(staff)
    _stored_at(staff, datetime(2026, 3, 8, 1, 0, tzinfo=STUDIO_TZ))
    before = load_of(staff)
    answer = correct(staff, "started", "2026-03-08T02:30")
    assert answer.status_code == 422
    assert "The clocks went forward an hour then, so that time didn't happen." in text(answer)
    assert 'value="2026-03-08T02:30"' in answer.text  # kept
    assert load_of(staff) == before
    assert correct(staff, "started", "2026-03-08T03:30").status_code == 303


def test_step_time_in_future(staff: Console) -> None:
    start(staff)
    before = load_of(staff)
    later = (NOW + timedelta(days=1)).astimezone(STUDIO_TZ).strftime("%Y-%m-%dT%H:%M")
    answer = correct(staff, "started", later)
    assert answer.status_code == 422
    assert "That time is in the future." in text(answer)
    assert f'value="{later}"' in answer.text  # kept
    assert load_of(staff) == before


def test_step_time_out_of_order(staff: Console) -> None:
    empty_test_fired(staff)
    before = load_of(staff)
    earlier = (NOW - timedelta(days=1)).astimezone(STUDIO_TZ).strftime("%Y-%m-%dT%H:%M")
    answer = correct(staff, "fired", earlier)
    assert answer.status_code == 422
    assert "can't have started firing before it was started" in text(answer)
    assert load_of(staff) == before


def test_step_not_reached_is_refused(staff: Console) -> None:
    start(staff)
    answer = correct(staff, "fired", "2026-11-13T10:00")
    assert answer.status_code == 422
    assert "hasn't reached fired" in text(answer)


def test_step_time_conflict(staff: Console) -> None:
    start(staff)
    answer = correct(staff, "started", "2026-11-13T10:00", version="99")
    assert answer.status_code == 409
    assert "Someone else changed this load. Check it and save again." in text(answer)


def test_step_unknown_404(staff: Console) -> None:
    start(staff)
    assert correct(staff, "loading", "2026-11-13T10:00").status_code == 404
    assert correct(staff, "STARTED", "2026-11-13T10:00").status_code == 404


def test_step_needs_csrf(staff: Console) -> None:
    start(staff)
    before = load_of(staff)
    fields = {"version": str(before.version), "at": "2026-11-13T10:00"}
    assert staff.post("/console/loads/L-1/steps/started/time", fields, csrf=False).status_code == 403
    assert load_of(staff) == before


def test_step_not_in_group_not_allowed(console: Console) -> None:
    console.world.start_load(ATHENA, ItemId("bisque"), None, STAFF_MEMBER)
    before = load_of(console)
    console.sign_in(groups=("front-desk",), username=OUTSIDER)
    answer = console.post("/console/loads/L-1/steps/started/time", {"version": "1", "at": "2026-11-13T10:00"})
    assert answer.status_code == 403
    assert load_of(console) == before


# --- changing who did a step -----------------------------------------------------------------


def change_who(console: Console, step: str, by: str, *, version: str = "") -> httpx2.Response:
    v = version or str(load_of(console).version)
    return console.post(f"/console/loads/L-1/steps/{step}/by", {"version": v, "by": by})


def moved_a_load(console: Console, username: str) -> None:
    """`username` starts a load (the next ID), so it is on the "Change who" list."""
    console.world.start_load(ATHENA, ItemId("bisque"), None, StaffMember(username, None), test=True)


def who_options(page: str, step: str) -> list[str]:
    select = page.split(f'<select id="step-{step}-by"')[1].split("</select>")[0]
    return re.findall(r'<option value="([^"]*)"', select)


def test_each_reached_step_offers_change_who_from_a_list(staff: Console) -> None:
    start(staff)
    moved_a_load(staff, "Bea")
    page = text(staff.get("/console/loads/L-1?edit=step-started"))
    assert page.count('<button type="submit" class="button-quiet">Save who</button>') == 1
    assert 'action="/console/loads/L-1/steps/started/by"' in page
    assert who_options(page, "started") == ["Bea", STAFF]  # sorted, the viewer included
    assert f'<option value="{STAFF}" selected>' in page
    assert "Staff on the open loads and the loads of the last 8 weeks, and you." in page
    assert '<input type="text" id="step-started-by"' not in page  # nothing to type a name into

    edited = staff.post(
        "/console/loads/L-1/edit", edit_fields(staff, "athena", "bisque", "2026-11-13") | {"test": "1"}
    )
    assert edited.status_code == 303
    fire(staff)
    for step in ("started", "firing", "fired"):
        page = text(staff.get(f"/console/loads/L-1?edit=step-{step}"))
        assert f'action="/console/loads/L-1/steps/{step}/by"' in page, step
        assert page.count("Save who</button>") == 1, step  # one line open at a time


def test_who_started_firing_changed(staff: Console) -> None:
    staff.drop_off(1)
    start(staff)
    add(staff, "AC-1")
    staff.post("/console/loads/L-1/start-firing", {"version": str(load_of(staff).version)})
    moved_a_load(staff, "sam.k")
    before = load_of(staff)

    answer = change_who(staff, "firing", "sam.k")

    assert answer.status_code == 303
    assert answer.headers["location"] == "/console/loads/L-1?done=by"
    after = load_of(staff)
    assert after.firing_started_by == "sam.k"
    assert (after.started_by, after.firing_started_at, after.status) == (
        before.started_by,
        before.firing_started_at,
        before.status,
    )
    page = text(staff.get(answer.headers["location"]))
    assert "Saved who did that step." in page
    assert timeline_lines(page)[1].startswith("Firing · sam.k · ")
    assert f"Changed who started firing: {STAFF} → sam.k" in page  # the history keeps the old name


def test_every_name_offered_is_accepted(staff: Console) -> None:
    """The page and the server use one list: each name the page offers saves."""
    start(staff)
    for name in ("Bea", "sam.k"):
        moved_a_load(staff, name)
    offered = who_options(text(staff.get("/console/loads/L-1?edit=step-started")), "started")
    assert offered == ["Bea", STAFF, "sam.k"]
    for name in offered:
        assert change_who(staff, "started", name).status_code == 303
        assert load_of(staff).started_by == name


def test_an_old_loads_unrecorded_step_can_be_filled_in(staff: Console) -> None:
    staff.drop_off(1)
    start(staff)
    add(staff, "AC-1")
    fire(staff)
    old = replace(load_of(staff), fired_by=None, firing_started_by=None, firing_started_at=None)
    staff.world.records.commit([Update(old)])  # a load made before #42
    page = text(staff.get("/console/loads/L-1?edit=step-firing"))
    assert 'action="/console/loads/L-1/steps/firing/by"' in page
    select = page.split('<select id="step-firing-by"')[1].split("</select>")[0]
    assert '<option value="" disabled selected>Pick who did it</option>' in select

    assert change_who(staff, "firing", STAFF).status_code == 303
    assert load_of(staff).firing_started_by == STAFF
    assert load_of(staff).firing_started_at is None


@pytest.mark.parametrize(
    "sent", ["", "sam", "sam smith", an_address("sam"), TEST_PHONE, '"><script>x()</script>', "x" * 200]
)
def test_change_who_refuses_anyone_not_on_the_list(
    staff: Console, sent: str, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    start(staff)
    before = load_of(staff)
    answer = change_who(staff, "started", sent)
    assert answer.status_code == 422
    page = text(answer)
    assert "Pick who did it from the list." in page
    assert 'aria-describedby="step-started-by-hint step-started-by-error"' in page
    assert 'class="edit-panel"' in timeline_of(page)  # its line stays open, with the error
    assert re.search(r'<select id="step-started-by"[^>]* autofocus>', page)
    assert '<option value="" disabled selected>Pick who did it</option>' in page
    if sent:
        assert sent not in answer.text  # never shown back
        for record in caplog.records:  # never logged, in a message or a field
            assert not holds(record, sent), record.getMessage()
    assert "<script>" not in answer.text
    assert load_of(staff) == before


def test_change_who_for_a_step_not_reached_says_why_above(staff: Console) -> None:
    start(staff)
    before = load_of(staff)
    answer = change_who(staff, "fired", STAFF)
    assert answer.status_code == 422
    page = text(answer)
    assert "Load L-1 hasn't reached fired. Reload it to see where it is." in page
    assert "time wasn't recorded" not in page
    assert 'class="notice notice-error" role="alert"' in page
    assert load_of(staff) == before


def test_change_who_conflict(staff: Console) -> None:
    start(staff)
    answer = change_who(staff, "started", STAFF, version="99")
    assert answer.status_code == 409
    assert "Someone else changed this load. Check it and save again." in text(answer)


def test_change_who_when_the_outcome_is_unknown_says_check_the_load(staff: Console) -> None:
    start(staff)
    moved_a_load(staff, "sam")
    staff.world.records.fail_next_commit_with = CommitOutcomeUnknown("RequestTimeout")
    answer = change_who(staff, "started", "sam")
    assert answer.status_code == 503
    assert "may or may not have been saved" in text(answer)


def test_change_who_unknown_step_and_deleted_load_404(staff: Console) -> None:
    start(staff)
    assert change_who(staff, "loading", STAFF).status_code == 404
    deleted = staff.post(
        "/console/loads/L-1/delete",
        {"version": str(load_of(staff).version), "confirm": "1", "typed_id": "L-1"},
    )
    assert deleted.status_code == 303
    assert change_who(staff, "started", STAFF, version="1").status_code == 404


def test_change_who_needs_csrf(staff: Console) -> None:
    start(staff)
    before = load_of(staff)
    fields = {"version": str(before.version), "by": STAFF}
    assert staff.post("/console/loads/L-1/steps/started/by", fields, csrf=False).status_code == 403
    assert load_of(staff) == before


def test_change_who_not_in_group_not_allowed(console: Console) -> None:
    console.world.start_load(ATHENA, ItemId("bisque"), None, STAFF_MEMBER)
    before = load_of(console)
    console.sign_in(groups=("front-desk",), username=OUTSIDER)
    answer = console.post("/console/loads/L-1/steps/started/by", {"version": "1", "by": OUTSIDER})
    assert answer.status_code == 403
    assert load_of(console) == before


# --- the history (#42) -----------------------------------------------------------------------


def test_history_listed_and_escaped(staff: Console) -> None:
    world = staff.world
    world.add_item(
        CatalogList.KILNS,
        "<b>Hot</b>",
        needs_glaze_type=False,
        needs_message=False,
        version=world.studio().version,
        staff=STAFF_MEMBER,
    )
    hot = next(item.id for item in world.studio().kilns if item.name == "<b>Hot</b>")
    start(staff)
    world.clock.advance(timedelta(minutes=10))
    assert (
        staff.post("/console/loads/L-1/edit", edit_fields(staff, hot, "bisque", "2026-11-13")).status_code
        == 303
    )
    world.clock.advance(timedelta(minutes=10))
    assert save_record(staff, {"percent_full": "60"}).status_code == 303

    page = staff.get("/console/loads/L-1").text

    history = page.split('id="history"')[1]
    assert "History · 3" in history
    assert "<b>Hot</b>" not in page
    assert "&lt;b&gt;Hot&lt;/b&gt;" in history
    assert "No history recorded." not in page
    lines = re.findall(r"<li>(.*?)</li>", history.split("</ul>")[0], flags=re.DOTALL)
    assert [line.split(" · ")[-1] for line in html.unescape("\n".join(lines)).split("\n")] == [
        "Started the load",
        "Kiln: Athena → <b>Hot</b>",
        "Firing record: % full: 60%",
    ]
    assert f" · {STAFF} · " in lines[0]


def test_a_load_from_before_the_history_says_none_was_recorded(staff: Console) -> None:
    staff.world.records.commit([Put(a_load(status=LoadStatus.FIRED, before_42=True))])  # no events

    page = text(staff.get("/console/loads/L-1"))

    assert '<h3 id="history-title">History</h3>' in page
    assert "No history recorded." in page


# --- the status steps, the timeline and "read, then Edit" -----------------------------------


NEXT = "\N{SINGLE RIGHT-POINTING ANGLE QUOTATION MARK}"  # the next step's cue, hidden from readers


def a_load_in(console: Console, status: str) -> str:
    """L-1 with AC-1 in it, moved on to `status`: the load page's raw HTML."""
    console.drop_off(1)
    start(console)
    add(console, "AC-1")
    if status in ("firing", "fired"):
        v = str(load_of(console).version)
        assert console.post("/console/loads/L-1/start-firing", {"version": v}).status_code == 303
    if status == "fired":
        v = str(load_of(console).version)
        assert console.post("/console/loads/L-1/fire", {"version": v, "confirm": "1"}).status_code == 303
    return console.get("/console/loads/L-1").text


def steps_of(page: str) -> str:
    return page[page.index('<ol class="steps"') : page.index("</ol>", page.index('<ol class="steps"'))]


@pytest.mark.parametrize("status", ["loading", "firing", "fired"])
def test_steps_show_status_and_the_next_step_is_the_action(staff: Console, status: str) -> None:
    steps = steps_of(a_load_in(staff, status))
    assert steps.count('aria-current="step"') == 1
    assert steps.count("<form") == (0 if status == "fired" else 1)
    if status == "loading":
        assert '<li aria-current="step"><span class="step-label">1 Loading</span></li>' in steps
        next_step = steps.split('<li class="step-next">')[1]
        assert 'action="/console/loads/L-1/start-firing"' in next_step
        assert re.search(
            rf'<button type="submit">2 Start firing <span aria-hidden="true">{NEXT}</span></button>',
            next_step,
        )
        assert '<li class="step-later"><span class="step-label">3 Fired</span></li>' in steps
    elif status == "firing":
        assert '<li class="step-done"><span class="step-label">1 Loading</span>' in steps
        assert '<span class="visually-hidden">, done</span>' in steps
        assert '<li aria-current="step"><span class="step-label">2 Firing</span></li>' in steps
        next_step = steps.split('<li class="step-next">')[1]
        assert 'action="/console/loads/L-1/fire"' in next_step
        assert 'name="confirm"' not in next_step  # it asks first
        assert f'3 Mark fired <span aria-hidden="true">{NEXT}</span></button>' in next_step
        assert 'aria-describedby="fire-hint"' in next_step
    else:
        assert steps.count('class="step-done"') == 2
        assert '<li aria-current="step"><span class="step-label">3 Fired</span></li>' in steps
        assert "step-next" not in steps


def test_an_empty_load_shows_start_firing_disabled_with_a_hint(staff: Console) -> None:
    start(staff)
    page = staff.get("/console/loads/L-1").text
    assert re.search(
        r'<button type="submit" disabled aria-describedby="start-hint">2 Start firing', steps_of(page)
    )
    assert '<p class="hint" id="start-hint">Add a drop-off first.</p>' in page


def test_an_empty_test_load_can_start_firing(staff: Console) -> None:
    staff.post(
        "/console/loads", {"kiln": "athena", "firing_type": "bisque", "date": "2026-11-13", "test": "1"}
    )
    page = staff.get("/console/loads/L-1").text
    assert '<button type="submit">2 Start firing' in steps_of(page)
    assert 'id="start-hint"' not in page


def test_mark_fired_from_the_step_still_asks_first(staff: Console) -> None:
    a_load_in(staff, "firing")
    answer = staff.post("/console/loads/L-1/fire", {"version": str(load_of(staff).version)})
    assert answer.status_code == 200
    page = text(answer)
    assert "Mark L-1 fired?" in page
    assert "This emails 1 person “Ready for pickup”." in page
    assert load_of(staff).status is LoadStatus.FIRING
    assert staff.world.records.email(DropOffId(1), EmailKind.READY) is None  # nothing is emailed


@pytest.mark.parametrize(("status", "lines"), [("loading", 1), ("firing", 2), ("fired", 3)])
def test_the_timeline_has_a_line_per_reached_step(staff: Console, status: str, lines: int) -> None:
    card = timeline_of(a_load_in(staff, status))
    assert card.count("<li") == lines
    assert card.count("?edit=step-") == lines
    assert "<form" not in card  # read mode: no form until Edit


@pytest.mark.parametrize("step", ["started", "firing", "fired"])
def test_edit_opens_one_timeline_line(staff: Console, step: str) -> None:
    a_load_in(staff, "fired")
    page = staff.get(f"/console/loads/L-1?edit=step-{step}").text
    card = timeline_of(page)
    assert card.count('class="edit-panel"') == 1
    assert card.count("<form") == 2
    assert f'action="/console/loads/L-1/steps/{step}/time"' in card
    assert f'action="/console/loads/L-1/steps/{step}/by"' in card
    assert '<a class="cancel" href="/console/loads/L-1#timeline">Cancel</a>' in card
    assert card.count("?edit=step-") == 2  # the other lines keep their Edit
    assert re.search(rf'id="step-{step}-at"[^>]* autofocus>', page)
    assert page.count("autofocus") == 1


def test_a_pre_42_firing_step_has_no_time_form(staff: Console) -> None:
    a_load_in(staff, "fired")
    old = replace(load_of(staff), fired_by=None, firing_started_by=None, firing_started_at=None)
    staff.world.records.commit([Update(old)])  # a load made before #42
    page = staff.get("/console/loads/L-1?edit=step-firing").text
    card = timeline_of(page)
    assert 'action="/console/loads/L-1/steps/firing/by"' in card
    assert 'action="/console/loads/L-1/steps/firing/time"' not in card
    assert re.search(r'<select id="step-firing-by"[^>]* autofocus>', page)


def test_a_refused_step_time_reopens_its_line(staff: Console) -> None:
    start(staff)
    page = correct(staff, "started", "yesterday").text
    card = timeline_of(page)
    assert card.count('class="edit-panel"') == 1
    assert '<p class="field-error" id="step-started-error">Enter a date and time.</p>' in card
    assert page.count("autofocus") == 1  # the field, not the add field


def test_a_refused_step_who_reopens_its_line(staff: Console) -> None:
    start(staff)
    page = change_who(staff, "started", "nobody").text
    card = timeline_of(page)
    assert card.count('class="edit-panel"') == 1
    assert 'id="step-started-by-error"' in card
    assert page.count("autofocus") == 1


@pytest.mark.parametrize("status", ["loading", "firing"])
def test_an_unknown_or_unavailable_edit_is_ignored(staff: Console, status: str) -> None:
    a_load_in(staff, status)
    unavailable = ["step-fired", "details"] if status == "firing" else ["step-fired", "step-firing", "record"]
    for raw in ["<script>x()</script>", "DETAILS", "details ", "step-loading", *unavailable]:
        answer = staff.get(f"/console/loads/L-1?{urlencode({'edit': raw})}")
        assert answer.status_code == 200, raw
        page = answer.text
        assert 'class="edit-panel"' not in page, raw
        assert 'action="/console/loads/L-1/edit"' not in page, raw
        assert "<script>x()" not in page, raw  # never echoed, escaped or not
        assert "&lt;script&gt;x()" not in page, raw
        assert "Cancel</a>" not in page.split('id="record"')[0], raw


def test_details_read_then_edit(staff: Console) -> None:
    start(staff)
    page = text(staff.get("/console/loads/L-1"))
    details = page[page.index('id="details"') : page.index("</section>", page.index('id="details"'))]
    assert "<dt>Kiln</dt><dd>Athena</dd>" in details
    assert "<dt>Firing type</dt><dd>Bisque</dd>" in details
    assert "<dt>Date</dt><dd>Fri Nov 13</dd>" in details
    assert 'href="/console/loads/L-1?edit=details#edit-kiln">Edit' in details
    assert 'action="/console/loads/L-1/edit"' not in page

    opened = staff.get("/console/loads/L-1?edit=details").text
    assert 'action="/console/loads/L-1/edit"' in opened
    assert '<a class="cancel" href="/console/loads/L-1#details">Cancel</a>' in opened
    assert re.search(r'<select id="edit-kiln" name="kiln" autofocus>', opened)
    assert opened.count("autofocus") == 1

    refused = staff.post("/console/loads/L-1/edit", edit_fields(staff, "nope", "bisque", "2026-11-13"))
    assert refused.status_code == 400
    assert "Pick a kiln from the list." in refused.text
    assert 'action="/console/loads/L-1/edit"' in refused.text  # the form, open again
    assert 'id="edit-kiln-error"' in refused.text  # the message is by the field it is about
    assert 'aria-describedby="edit-kiln-error" autofocus>' in refused.text

    stale = edit_fields(staff, "helios", "bisque", "2026-11-14") | {"version": "0"}
    staff.post("/console/loads/L-1/edit", edit_fields(staff, "athena", "bisque", "2026-11-15"))
    answer = staff.post("/console/loads/L-1/edit", stale)  # someone saved first
    assert answer.status_code == 409
    conflicted = text(answer)
    assert 'action="/console/loads/L-1/edit"' in conflicted  # the form, open again
    assert "changed while you were working" in conflicted  # ... with the conflict above
    assert 'value="2026-11-15"' in conflicted  # ... and the load as it is now
    assert 'name="kiln" autofocus' not in conflicted  # the problem above has the say
    assert load_of(staff).kiln == ItemId("athena")


def test_details_have_no_edit_once_firing(staff: Console) -> None:
    a_load_in(staff, "firing")
    page = text(staff.get("/console/loads/L-1"))
    details = page[page.index('id="details"') : page.index("</section>", page.index('id="details"'))]
    assert "<dt>Kiln</dt><dd>Athena</dd>" in details
    assert "?edit=details" not in page
    assert 'action="/console/loads/L-1/edit"' not in page


def test_firing_record_edit_link_and_cancel(staff: Console) -> None:
    fired_with(staff, {"max_temp_f": "2236"})
    page = staff.get("/console/loads/L-1").text
    assert EDIT_RECORD in page
    assert 'action="/console/loads/L-1/record"' not in page

    opened = staff.get("/console/loads/L-1?edit=record").text
    assert 'action="/console/loads/L-1/record"' in opened
    assert RECORD_CANCEL in opened
    assert EDIT_RECORD not in opened
    assert 'class="readout"' not in opened  # the form takes the readout's place
    assert re.search(r'id="rec-percent_full"[^>]* autofocus>', opened)
    assert opened.count("autofocus") == 1

    assert save_record(staff, {"max_temp_f": "2240"}).headers["location"] == "/console/loads/L-1?done=record"
    assert EDIT_RECORD in staff.get("/console/loads/L-1?done=record").text  # back in read mode


def test_firing_record_markup_is_unchanged_after_moving_the_macros(staff: Console) -> None:
    """The record's one-tap choices and joined unit boxes come from `_controls.html` (#47),
    shared with a firing type's default program; their ids, labels and descriptions stay the
    record's own (`rec-`), so the error summary's links still land on each field."""
    start(staff)
    page = save_record(staff, {"cone": "no-such-cone", "preheat_hours": "99"}).text
    assert '<input type="radio" class="visually-hidden" id="rec-cone" name="cone" value="">' in page
    assert '<label for="rec-speed-1">Slow</label>' in page
    assert re.search(
        r'role="radiogroup" aria-labelledby="rec-cone-label" aria-describedby="rec-cone-error"', page
    )
    assert '<span class="sheet-label" id="rec-speed-label">' in page
    assert 'id="rec-cone-error"' in page
    assert re.search(
        r'<div class="unit-row unit-row-joined">\s*<input type="number" id="rec-preheat_hours" '
        r'name="preheat_hours" value="99"[^>]* aria-describedby="rec-preheat_hours-error">\s*'
        r'<span class="unit">hours</span>',
        page,
    )
    assert '<a href="#rec-cone">' in page
    assert "prog-" not in page


def test_history_is_a_plain_section(staff: Console) -> None:
    start(staff)
    page = staff.get("/console/loads/L-1").text
    history = page[page.index('<section class="panel" id="history"') :]
    assert '<h3 id="history-title">History · 1</h3>' in history
    assert "<summary" not in history


@pytest.mark.parametrize("status", ["loading", "firing", "fired"])
def test_no_details_element_on_a_load_page(staff: Console, status: str) -> None:
    a_load_in(staff, status)
    a_note = staff.post("/console/loads/L-1/notes", {"text": "A made-up note.", "ruling": ""})
    assert a_note.status_code == 303
    for edit in ("", "details", "record", "note", "step-started"):
        page = staff.get(f"/console/loads/L-1?edit={edit}").text
        assert "<details" not in page, edit
        assert "<summary" not in page, edit


@pytest.mark.parametrize("status", ["loading", "firing"])
def test_while_a_confirm_asks_the_next_step_reads_as_text(staff: Console, status: str) -> None:
    a_load_in(staff, status)
    version = str(load_of(staff).version)
    asked = [staff.post("/console/loads/L-1/delete", {"version": version})]
    if status == "firing":
        asked.append(staff.post("/console/loads/L-1/fire", {"version": version}))
    for answer in asked:
        assert answer.status_code == 200
        page = answer.text
        assert "fired?" in page or "Delete load L-1?" in page
        steps = steps_of(page)
        assert "<form" not in steps
        assert "step-next" not in steps
        label = "2 Firing" if status == "loading" else "3 Fired"
        assert f'<li class="step-later"><span class="step-label">{label}</span></li>' in steps
        assert 'id="fire-hint"' not in page
        assert "You'll be asked to confirm first" not in page
        assert page.count('action="/console/loads/L-1/fire"') == (1 if "fired?" in page else 0)
        assert 'action="/console/loads/L-1/start-firing"' not in page


def test_an_empty_load_asked_to_delete_shows_no_start_firing_hint(staff: Console) -> None:
    start(staff)
    page = staff.post("/console/loads/L-1/delete", {"version": str(load_of(staff).version)}).text
    assert "Delete load L-1?" in page
    assert 'id="start-hint"' not in page


def edit_links(page: str) -> list[str]:
    """Every "read, then Edit" link's address on a load page, unescaped."""
    return [html.unescape(href) for href in re.findall(r'href="(/console/loads/L-1\?edit=[^"]*)"', page)]


@pytest.mark.parametrize("status", ["loading", "fired"])
def test_each_edit_link_names_the_field_it_focuses(staff: Console, status: str) -> None:
    """A browser skips autofocus when the address has a fragment, and focuses the element
    the fragment names instead: each Edit link's fragment is the field its page focuses."""
    if status == "fired":
        fired_with(staff, {"max_temp_f": "2236"})
    else:
        a_load_in(staff, status)
    a_note = staff.post("/console/loads/L-1/notes", {"text": "A made-up note.", "ruling": ""})
    assert a_note.status_code == 303  # with a note, "Add a note" is a link
    links = edit_links(staff.get("/console/loads/L-1").text)
    wanted = {"details", "note", "step-started"} if status == "loading" else {"record", "note"}
    assert wanted <= {link.split("edit=")[1].split("#")[0] for link in links}
    for link in links:
        path, fragment = link.split("#")
        page = staff.get(path).text
        assert re.search(rf'id="{re.escape(fragment)}"[^>]* autofocus[ >]', page), link
        assert page.count("autofocus") == 1, link


def test_edit_and_cancel_links_keep_show_all_firing_types(staff: Console) -> None:
    start(staff)
    assert (
        staff.post("/console/loads/L-1/notes", {"text": "A made-up note.", "ruling": ""}).status_code == 303
    )
    page = text(staff.get("/console/loads/L-1?all=1"))
    links = edit_links(page)
    assert links
    assert all("&all=1#" in link for link in links)
    for edit, section in (("details", "details"), ("step-started", "timeline"), ("note", "notes")):
        opened = text(staff.get(f"/console/loads/L-1?edit={edit}&all=1"))
        assert f'<a class="cancel" href="/console/loads/L-1?all=1#{section}">Cancel</a>' in opened, edit
        assert "All firing types · " in opened, edit
    plain = text(staff.get("/console/loads/L-1"))
    assert "all=1#" not in "".join(edit_links(plain))


def test_a_refused_details_change_keeps_what_was_typed_by_its_field(staff: Console) -> None:
    start(staff)
    fields = edit_fields(staff, "helios", "glaze", "13/11/2026") | {"test": "1"}
    refused = staff.post("/console/loads/L-1/edit", fields)
    assert refused.status_code == 400
    page = text(refused)
    details = page[page.index('id="details"') : page.index("</section>", page.index('id="details"'))]
    assert '<div class="field field-invalid">\n      <label for="edit-date">Date</label>' in details
    assert '<p class="field-error" id="edit-date-error">Enter a date like 2026-11-13.</p>' in details
    assert re.search(
        r'<input type="date" id="edit-date" name="date" value="13/11/2026" required '
        r'aria-describedby="edit-date-error" autofocus>',
        details,
    )
    assert page.count("autofocus") == 1
    assert '<option value="helios" selected>' in details
    assert '<option value="glaze" selected>' in details
    assert 'id="edit-test" name="test" value="1" checked' in details
    assert 'role="alert"><h2>' not in page  # the message is by its field, not above
    assert load_of(staff).kiln == ItemId("athena")  # nothing was saved

    kiln = text(staff.post("/console/loads/L-1/edit", edit_fields(staff, "nope", "glaze", "2026-11-20")))
    assert '<p class="field-error" id="edit-kiln-error">Pick a kiln from the list.</p>' in kiln
    assert re.search(
        r'<select id="edit-kiln" name="kiln" aria-describedby="edit-kiln-error" autofocus>', kiln
    )
    assert 'value="2026-11-20"' in kiln


def test_a_refused_firing_type_change_shows_by_the_firing_type(staff: Console) -> None:
    staff.drop_off(1)
    start(staff)
    add(staff, "AC-1")
    page = text(staff.post("/console/loads/L-1/edit", edit_fields(staff, "athena", "nope", "2026-11-13")))
    assert 'id="edit-firing_type-error"' in page
    assert re.search(
        r'<select id="edit-firing" disabled aria-describedby="firing-locked edit-firing_type-error"', page
    )


LONG_NAME = "The Big Front Kiln Beside The North Door Of The Studio"  # its ID is cut to 40


def add_long_item(console: Console, which: CatalogList) -> ItemId:
    world = console.world
    world.add_item(
        which,
        LONG_NAME,
        needs_glaze_type=False,
        needs_message=False,
        version=world.studio().version,
        staff=STAFF_MEMBER,
    )
    items = world.studio().kilns if which is CatalogList.KILNS else world.studio().firing_types
    long = next(item.id for item in items if item.name == LONG_NAME)
    assert len(long) == ITEM_ID_MAX
    return long


def test_a_details_change_takes_a_kiln_whose_id_is_longer_than_32(staff: Console) -> None:
    long = add_long_item(staff, CatalogList.KILNS)
    start(staff, kiln=long)
    answer = staff.post("/console/loads/L-1/edit", edit_fields(staff, long, "bisque", "2026-11-20"))
    assert answer.status_code == 303
    assert load_of(staff).kiln == long
    assert load_of(staff).date == date(2026, 11, 20)

    refused = text(staff.post("/console/loads/L-1/edit", edit_fields(staff, long, "bisque", "bad")))
    assert f'<option value="{long}" selected>' in refused  # a second Save keeps the kiln


def test_a_details_change_takes_a_firing_type_whose_id_is_longer_than_32(staff: Console) -> None:
    long = add_long_item(staff, CatalogList.FIRING_TYPES)
    start(staff)
    answer = staff.post("/console/loads/L-1/edit", edit_fields(staff, "athena", long, "2026-11-20"))
    assert answer.status_code == 303
    assert load_of(staff).firing_type == long

    refused = text(staff.post("/console/loads/L-1/edit", edit_fields(staff, "athena", long, "bad")))
    assert f'<option value="{long}" selected>' in refused  # a second Save keeps the firing type

    staff.drop_off(1, firing_type=long)
    add(staff, "AC-1")
    locked = staff.post("/console/loads/L-1/edit", edit_fields(staff, "athena", long, "2026-11-21"))
    assert locked.status_code == 303  # the firing type is locked, and this is the one kept
    assert load_of(staff).firing_type == long
    assert load_of(staff).date == date(2026, 11, 21)


@pytest.mark.parametrize(
    ("kiln", "firing_type", "field", "message"),
    [
        ("Not An ID!", "bisque", "kiln", "Pick a kiln from the list."),
        ("a" * (ITEM_ID_MAX + 1), "bisque", "kiln", "Pick a kiln from the list."),
        ("athena", "Not An ID!", "firing_type", "Pick a firing type from the list."),
    ],
)
def test_a_details_change_with_a_malformed_item_says_so_by_its_field(
    staff: Console, kiln: str, firing_type: str, field: str, message: str
) -> None:
    start(staff)
    before = load_of(staff)
    answer = staff.post("/console/loads/L-1/edit", edit_fields(staff, kiln, firing_type, "2026-11-20"))
    assert answer.status_code == 400
    page = text(answer)
    assert f'<p class="field-error" id="edit-{field}-error">{message}</p>' in page
    assert 'role="alert"><h2>' not in page  # by its field, not above
    assert 'value="2026-11-20"' in page
    assert load_of(staff) == before


def test_a_refused_details_change_on_a_firing_load_shows_no_form(staff: Console) -> None:
    """A stale page's details change: the load started firing, so the form is gone and
    the message is above, whether the domain refused it or the date was malformed."""
    a_load_in(staff, "firing")
    for day in ("2026-11-14", "not a date"):
        answer = staff.post("/console/loads/L-1/edit", edit_fields(staff, "athena", "bisque", day))
        assert answer.status_code == 400, day
        page = text(answer)
        assert 'action="/console/loads/L-1/edit"' not in page, day
        assert "?edit=details" not in page, day
        assert 'class="notice notice-error" role="alert"><h2>' in page, day
    assert load_of(staff).date == date(2026, 11, 13)


# --- the waiting tray: open beside a loading load, folded once firing or fired -------------

WAITING_NAME = "Robin Waiting"  # made up: the waiting drop-offs' name, never the members'


def start_firing(console: Console, load: LoadId = L_1) -> None:
    v = str(load_of(console, load).version)
    assert console.post(f"/console/loads/{load}/start-firing", {"version": v}).status_code == 303


def mark_fired(console: Console, load: LoadId = L_1) -> None:
    v = str(load_of(console, load).version)
    assert console.post(f"/console/loads/{load}/fire", {"version": v, "confirm": "1"}).status_code == 303


def tray(page: str) -> str:
    """The waiting tray's markup, open or folded."""
    start = page.index('id="waiting"')
    return page[start : page.index("</section>", start)]


def section(page: str, id: str) -> str:
    start = page.index(f'id="{id}"')
    return page[start : page.index("</section>", start)]


def firing_with_three_waiting(staff: Console) -> Load:
    """L-1 firing with AC-1 in it; AC-2 to AC-4 (Bisque) waiting."""
    staff.drop_off(1)
    for number in (2, 3, 4):
        staff.drop_off(number, name=WAITING_NAME)
    start(staff)
    add(staff, "AC-1")
    start_firing(staff)
    return load_of(staff)


def late_add(console: Console, typed: str, **fields: str) -> httpx2.Response:
    return console.post("/console/loads/L-1/add", {"drop_off": typed, "waiting": "open"} | fields)


def test_loading_shows_the_load_and_an_open_tray_side_by_side(staff: Console) -> None:
    staff.drop_off(1)
    staff.drop_off(2, name=WAITING_NAME)
    start(staff)
    add(staff, "AC-1")

    page = text(staff.get("/console/loads/L-1"))

    columns = page.split('<div class="load-columns">')[1]
    assert columns.index('<section class="load-card" id="load"') < columns.index('id="waiting"')
    assert "In L-1 · 1 drop-off · " in section(page, "load")
    shown = tray(page)
    assert shown.startswith('id="waiting" aria-labelledby="waiting-title"')
    assert "Waiting · not in a load yet" in shown
    assert "Bisque · 1" in shown
    assert WAITING_NAME in shown
    assert '<input type="hidden" name="drop_off" value="AC-2">' in shown
    assert '<button type="submit">Add</button>' in shown
    assert 'form="add-many"' in shown
    assert "Hide waiting list" not in shown


def test_firing_folds_the_tray_with_a_count(staff: Console) -> None:
    firing_with_three_waiting(staff)

    page = text(staff.get("/console/loads/L-1"))

    folded = tray(page)
    assert '<section class="waiting-folded" id="waiting"' in page
    assert "3 Bisque drop-offs are still waiting." in folded
    assert (
        '<a class="tray-toggle" href="/console/loads/L-1?waiting=open#waiting">Show waiting list</a>'
        in folded
    )
    assert WAITING_NAME not in page
    assert "AC-2" not in page
    assert "load-columns" not in page
    assert "Start the next" not in page


def test_firing_tray_opens_with_add_to_load_buttons(staff: Console) -> None:
    firing_with_three_waiting(staff)

    page = text(staff.get("/console/loads/L-1?waiting=open"))

    shown = tray(page)
    assert '<section class="waiting-tray" id="waiting"' in page
    assert WAITING_NAME in shown
    assert shown.count("Add to L-1…") == 3
    assert shown.count('<input type="hidden" name="waiting" value="open">') == 3
    # The confirm comes back above the load: the browser goes to it, not to the page's top.
    assert shown.count('action="/console/loads/L-1/add#confirm-late"') == 3
    assert 'href="/console/loads/L-1#waiting">Hide waiting list</a>' in shown
    assert 'href="/console/loads/L-1?all=1&waiting=open#waiting"' in shown
    assert 'type="checkbox"' not in shown
    assert "Add selected" not in page
    assert "add-many" not in page


def test_a_late_add_asks_first(staff: Console) -> None:
    before = firing_with_three_waiting(staff)

    answer = late_add(staff, "AC-2")

    assert answer.status_code == 409
    page = text(answer)
    asked = section(page, "confirm-late")
    assert "Add AC-2 to L-1?" in asked
    # The domain's own question (`AddWhileFiring`'s message), not a copy in the template.
    assert "L-1 is already firing. Add AC-2 only if it went into the kiln." in asked
    assert "AC-2 gets the “Ready for pickup” email with the rest when L-1 is marked fired." in asked
    assert '<input type="hidden" name="while_firing" value="1">' in asked
    assert asked.index("Yes, add AC-2") < asked.index("Don't add")  # the keyboard meets "Yes" first
    assert 'href="/console/loads/L-1?waiting=open#waiting">Don\'t add</a>' in asked
    assert page.index('id="confirm-late"') < page.index('id="load"')
    assert '<section class="waiting-tray" id="waiting"' in page
    assert load_of(staff) == before
    assert state(staff, DropOffId(2)) is DropOffState.WAITING


def test_a_confirmed_late_add_joins_the_firing_load(staff: Console, caplog: pytest.LogCaptureFixture) -> None:
    firing_with_three_waiting(staff)

    with caplog.at_level(logging.INFO):
        answer = late_add(staff, "AC-2", while_firing="1")

    assert answer.status_code == 303
    assert answer.headers["location"] == "/console/loads/L-1?done=added&id=AC-2&waiting=open#load"
    assert load_of(staff).members == (DropOffId(1), DropOffId(2))
    page = text(staff.get(answer.headers["location"]))
    assert "AC-2 added." in page
    assert f"{STAFF} · Added AC-2 while firing" in page
    tray = page.split('id="waiting"')[1]  # open for the next missed drop-off, not folded
    assert '<p class="hint">Bisque · 2</p>' in tray
    assert "Hide waiting list" in tray
    assert WAITING_NAME not in caplog.text


@pytest.mark.parametrize("question", ["late add", "mismatch"])
def test_while_a_late_add_asks_mark_fired_reads_as_text(staff: Console, question: str) -> None:
    """ "Add AC-n to L-n?" and its firing-type mismatch are questions too: "3 Mark fired"
    reads as text above them, so the question is the only thing to answer."""
    firing_with_three_waiting(staff)
    if question == "late add":
        asked = late_add(staff, "AC-2")
    else:
        staff.drop_off(5, firing_type="glaze", glaze_type="house-dip-glaze")
        asked = late_add(staff, "AC-5", while_firing="1")

    assert asked.status_code == 409
    assert 'id="confirm-late"' in asked.text
    steps = steps_of(asked.text)
    assert "<form" not in steps
    assert "step-next" not in steps
    assert '<li class="step-later"><span class="step-label">3 Fired</span></li>' in steps
    assert 'id="fire-hint"' not in asked.text
    assert 'action="/console/loads/L-1/fire"' not in asked.text


def test_a_firing_load_s_edit_and_cancel_links_keep_the_tray_open(staff: Console) -> None:
    firing_with_three_waiting(staff)
    page = text(staff.get("/console/loads/L-1?waiting=open&all=1"))
    links = edit_links(page)
    assert links
    assert all("&all=1&waiting=open#" in link for link in links), links
    opened = text(staff.get("/console/loads/L-1?edit=step-started&all=1&waiting=open"))
    assert '<a class="cancel" href="/console/loads/L-1?all=1&waiting=open#timeline">Cancel</a>' in opened
    assert 'id="waiting"' in opened
    folded = text(staff.get("/console/loads/L-1"))
    assert "waiting=open#" not in "".join(edit_links(folded))


def test_a_late_add_of_another_firing_type_asks_twice(staff: Console) -> None:
    firing_with_three_waiting(staff)
    staff.drop_off(5, firing_type="glaze", glaze_type="house-dip-glaze")

    asked = late_add(staff, "AC-5", while_firing="1")

    assert asked.status_code == 409
    notice = text(asked).split('id="confirm-late"')[1].split("</div>\n</div>")[0]
    assert "AC-5 is Glaze. This load is Bisque." in notice
    for hidden in (
        'name="while_firing" value="1"',
        'name="confirm" value="1"',
        'name="waiting" value="open"',
    ):
        assert hidden in notice, hidden
    assert load_of(staff).members == (DropOffId(1),)

    added = late_add(staff, "AC-5", while_firing="1", confirm="1")

    assert added.status_code == 303
    assert load_of(staff).members == (DropOffId(1), DropOffId(5))


def test_a_late_add_after_the_load_was_fired_is_refused(staff: Console) -> None:
    firing_with_three_waiting(staff)
    mark_fired(staff)
    before = load_of(staff)

    answer = late_add(staff, "AC-2", while_firing="1")

    assert answer.status_code == 400
    assert "Load L-1 is fired: its drop-offs and details can't change now." in text(answer)
    assert load_of(staff) == before
    assert state(staff, DropOffId(2)) is DropOffState.WAITING


def test_a_late_add_needs_csrf(staff: Console) -> None:
    before = firing_with_three_waiting(staff)
    fields = {"drop_off": "AC-2", "while_firing": "1", "waiting": "open"}

    answer = staff.post("/console/loads/L-1/add", fields, csrf=False)

    assert answer.status_code == 403
    assert load_of(staff) == before


def test_a_late_add_not_in_group_not_allowed(staff: Console) -> None:
    before = firing_with_three_waiting(staff)
    staff.sign_in(groups=("front-desk",), username=OUTSIDER)

    answer = late_add(staff, "AC-2", while_firing="1")

    assert answer.status_code == 403
    assert "You don't have access to the ceramics console." in text(answer)
    assert load_of(staff) == before
    assert state(staff, DropOffId(2)) is DropOffState.WAITING


def test_while_firing_other_than_1_is_not_a_yes(staff: Console) -> None:
    before = firing_with_three_waiting(staff)

    for value in ("true", "yes", "11", " 1"):
        answer = late_add(staff, "AC-2", while_firing=value)
        assert answer.status_code == 409, value
        assert "Add AC-2 to L-1?" in text(answer)
    assert load_of(staff) == before


def test_a_stale_name_on_a_firing_load_searches_the_waiting_list(staff: Console) -> None:
    firing_with_three_waiting(staff)

    found = add(staff, "robin")

    assert found.status_code == 200
    shown = tray(text(found))
    assert "Waiting drop-offs matching “robin”" in shown
    assert shown.count("Add to L-1…") == 3
    # The matches are of any firing type: no "Bisque · 3" and no chip current above them.
    assert "Bisque · " not in shown
    assert "aria-current" not in shown
    blank = add(staff, "  ")
    assert blank.status_code == 400
    assert "Scan a slip, or type an ID or name." in text(blank)
    assert '<section class="waiting-tray" id="waiting"' in blank.text
    nothing = add(staff, "nobody")
    assert nothing.status_code == 400
    assert "No waiting drop-off matches that." in text(nothing)
    by_id = add(staff, "AC-3")
    assert by_id.status_code == 409
    assert "Add AC-3 to L-1?" in text(by_id)
    assert load_of(staff).members == (DropOffId(1),)


def test_a_late_add_of_a_missing_drop_off_says_so_above(staff: Console) -> None:
    firing_with_three_waiting(staff)

    answer = late_add(staff, "AC-99", while_firing="1")

    assert answer.status_code == 400
    assert (
        '<div class="notice notice-error" role="alert"><h2>No waiting drop-off matches that.' in answer.text
    )
    assert '<section class="waiting-tray" id="waiting"' in answer.text


def test_a_late_add_of_a_fired_drop_off_says_where_it_was_fired_above(staff: Console) -> None:
    before = firing_with_three_waiting(staff)
    staff.drop_off(5)
    other = fired(staff.world, DropOffId(5))
    day = austin_time(load_of(staff, other).fired_at or datetime.now(UTC))

    answer = late_add(staff, "AC-5", while_firing="1")

    assert answer.status_code == 400
    alert = answer.text.split('<div class="notice notice-error" role="alert"><h2>')[1].split("</h2>")[0]
    assert alert.startswith("AC-5 isn&#39;t waiting: it is fired. Fired in Athena on ")
    assert day.split(" ")[1] in alert  # the month, from the records, never from the error
    assert '<section class="waiting-tray" id="waiting"' in answer.text
    assert load_of(staff) == before


def test_the_firing_notice_says_a_missed_drop_off_can_still_be_added(staff: Console) -> None:
    staff.drop_off(1)
    start(staff)
    add(staff, "AC-1")
    v = str(load_of(staff).version)

    answer = staff.post("/console/loads/L-1/start-firing", {"version": v})

    page = text(staff.get(answer.headers["location"]))
    assert "Firing started. A missed drop-off can still be added from the waiting list." in page
    assert "Nothing can be added" not in page


def test_fired_page_without_waiting_open_holds_no_waiting_name(staff: Console) -> None:
    firing_with_three_waiting(staff)
    mark_fired(staff)

    page = text(staff.get("/console/loads/L-1"))

    assert "3 Bisque drop-offs are still waiting." in tray(page)
    assert WAITING_NAME not in page
    opened = text(staff.get("/console/loads/L-1?waiting=open"))
    assert WAITING_NAME in tray(opened)


def test_a_folded_tray_s_page_reads_no_waiting_drop_off(staff: Console) -> None:
    """#70: a folded tray is only counted; the store returns no waiting drop-off for it."""
    reads = staff.world.records.reads

    def reads_of(request: Callable[[], httpx2.Response]) -> tuple[httpx2.Response, list[str]]:
        start = len(reads)
        answer = request()
        return answer, reads[start:]

    def folded(answer: httpx2.Response, made: list[str]) -> None:
        assert "drop_offs_in" not in made
        assert "3 Bisque drop-offs are still waiting." in tray(text(answer))

    firing_with_three_waiting(staff)
    folded(*reads_of(lambda: staff.get("/console/loads/L-1")))
    answer, made = reads_of(lambda: staff.get("/console/loads/L-1?all=1"))
    assert "drop_offs_in" not in made
    assert "3 drop-offs of any firing type are still waiting." in tray(text(answer))
    v = str(load_of(staff).version)
    folded(*reads_of(lambda: staff.post("/console/loads/L-1/fire", {"version": v})))  # asks to confirm

    mark_fired(staff)
    folded(*reads_of(lambda: staff.get("/console/loads/L-1")))
    answer, made = reads_of(lambda: staff.post("/console/loads/L-1/emails/AC-1/retry", {}))
    assert answer.status_code == 303
    assert "drop_offs_in" not in made
    _, made = reads_of(lambda: staff.get("/console/loads/L-1?waiting=open"))
    assert "drop_offs_in" in made  # an open tray lists its rows


def test_fired_tray_is_view_only_and_offers_the_next_load(staff: Console) -> None:
    firing_with_three_waiting(staff)
    mark_fired(staff)

    page = text(staff.get("/console/loads/L-1"))
    opened = tray(text(staff.get("/console/loads/L-1?waiting=open")))

    assert (
        '<a class="tray-toggle" href="/console/loads?kiln=athena&firing_type=bisque#start">'
        "Start the next Bisque load</a>"
    ) in tray(page)
    assert "<form" not in opened
    assert "Add to L-1" not in opened
    assert 'type="checkbox"' not in opened
    assert opened.count(WAITING_NAME) == 3


def test_fired_tray_offers_a_plain_start_once_the_kiln_is_retired(staff: Console) -> None:
    firing_with_three_waiting(staff)
    mark_fired(staff)
    staff.world.retire_item(CatalogList.KILNS, ATHENA, staff.world.studio().version, STAFF_MEMBER)

    page = text(staff.get("/console/loads/L-1"))

    assert "Start the next" not in page
    assert '<a class="tray-toggle" href="/console/loads#start">Start a load</a>' in tray(page)


def test_start_the_next_load_prefills_only_active_items(staff: Console) -> None:
    chosen = staff.get("/console/loads?kiln=helios&firing_type=glaze#start").text
    assert '<section class="panel" id="start"' in chosen
    assert '<option value="helios" selected>' in chosen
    assert '<option value="glaze" selected>' in chosen
    assert 'type="checkbox" id="test" name="test" value="1" aria-describedby' in chosen  # not ticked

    staff.world.retire_item(CatalogList.KILNS, HELIOS, staff.world.studio().version, STAFF_MEMBER)
    for query in (
        "kiln=helios&firing_type=nope",  # retired, unknown
        "kiln=%3Cb%3Ex&firing_type=%22onmouseover",  # malformed
        "kiln=" + "a" * 200,
    ):
        page = staff.get(f"/console/loads?{query}").text
        assert " selected>" not in page, query
        for raw in ("helios", "nope", "<b>x", "&lt;b&gt;x", "onmouseover", "a" * 200):
            assert f'value="{raw}"' not in page, (query, raw)
    assert "nope" not in staff.get("/console/loads?firing_type=nope").text


def test_waiting_param_other_than_open_is_ignored(staff: Console) -> None:
    firing_with_three_waiting(staff)

    for value in ("1", "OPEN", "open ", "<script>", "opened"):
        page = staff.get(f"/console/loads/L-1?waiting={quote(value)}").text
        assert '<section class="waiting-folded" id="waiting"' in page, value
        assert WAITING_NAME not in page, value
        assert "<script>" not in page.split("<main")[1], value


def test_a_late_add_that_clashes_adds_nothing_and_keeps_the_tray_open(staff: Console) -> None:
    before = firing_with_three_waiting(staff)
    staff.world.records.fail_next_commit_with = Conflict(["L-1"])

    answer = late_add(staff, "AC-2", while_firing="1")

    assert answer.status_code == 409
    assert "L-1 changed while you were working." in text(answer)
    assert '<section class="waiting-tray" id="waiting"' in answer.text
    assert load_of(staff) == before
    assert state(staff, DropOffId(2)) is DropOffState.WAITING
    assert all("while firing" not in e.what for e in staff.world.records.load_events(L_1))


def test_a_late_add_that_clashes_keeps_all_firing_types(staff: Console) -> None:
    firing_with_three_waiting(staff)
    staff.world.records.fail_next_commit_with = Conflict(["L-1"])

    answer = late_add(staff, "AC-2", while_firing="1", all="1")

    assert answer.status_code == 409
    shown = tray(text(answer))
    assert "All firing types · 3" in shown
    assert shown.count('<input type="hidden" name="all" value="1">') == 3


def test_a_repeated_late_add_adds_once(staff: Console) -> None:
    """A double tap on "Yes, add AC-2": the second is refused above, with nothing added twice."""
    firing_with_three_waiting(staff)
    assert late_add(staff, "AC-2", while_firing="1").status_code == 303

    again = late_add(staff, "AC-2", while_firing="1")

    assert again.status_code == 400
    assert "AC-2 is already in load L-1" in text(again)
    assert load_of(staff).members == (DropOffId(1), DropOffId(2))
    lines = [e.what for e in staff.world.records.load_events(L_1)]
    assert lines.count("Added AC-2 while firing") == 1


def test_a_folded_tray_with_nothing_waiting_or_all_firing_types(staff: Console) -> None:
    staff.drop_off(1)
    staff.drop_off(2, firing_type="glaze", glaze_type="house-dip-glaze")
    start(staff)
    add(staff, "AC-1")
    start_firing(staff)

    nothing = tray(text(staff.get("/console/loads/L-1")))
    every_type = tray(text(staff.get("/console/loads/L-1?all=1")))

    assert "Nothing of this firing type is waiting." in nothing
    # The open tray is the way to "All firing types", so the late add of another type.
    assert 'href="/console/loads/L-1?waiting=open#waiting">Show waiting list</a>' in nothing
    opened = tray(text(staff.get("/console/loads/L-1?waiting=open")))
    assert "Nothing of this firing type is waiting." in opened
    assert 'href="/console/loads/L-1?all=1&waiting=open#waiting"' in opened
    assert "1 drop-off of any firing type is still waiting." in every_type
    assert 'href="/console/loads/L-1?waiting=open&all=1#waiting">Show waiting list</a>' in every_type


def test_a_folded_tray_with_nothing_waiting_at_all_offers_no_list(staff: Console) -> None:
    staff.drop_off(1)
    start(staff)
    add(staff, "AC-1")
    start_firing(staff)

    every_type = tray(text(staff.get("/console/loads/L-1?all=1")))
    opened = tray(text(staff.get("/console/loads/L-1?all=1&waiting=open")))

    assert "<p>Nothing is waiting.</p>" in every_type
    assert "Show waiting list" not in every_type
    assert "Nothing is waiting." in opened
    assert "Nothing of this firing type" not in opened


def test_an_open_tray_with_nothing_waiting_says_which(staff: Console) -> None:
    start(staff)

    empty = tray(text(staff.get("/console/loads/L-1?all=1")))
    staff.drop_off(1, firing_type="glaze", glaze_type="house-dip-glaze")
    own_type = tray(text(staff.get("/console/loads/L-1")))

    assert '<p class="notice" role="status">Nothing is waiting.</p>' in empty
    assert '<p class="notice" role="status">Nothing of this firing type is waiting.</p>' in own_type


def tab(page: str) -> str:
    """The console's Waiting tab."""
    start = page.index('<a href="/console"')
    return page[start : page.index("</a>", start) + 4]


@pytest.mark.parametrize(
    "path",
    [
        "/console/loads/L-1",
        "/console/loads/L-1?all=1",
        "/console/loads/L-1?waiting=open",
    ],
)
def test_a_load_page_s_waiting_tab_never_shows_the_tray_s_count(staff: Console, path: str) -> None:
    """The tab counts every waiting drop-off on the waiting page; a load page's tray counts
    its own (by default, of the load's firing type), and the two never mix."""
    staff.drop_off(1)
    for number in (2, 3):
        staff.drop_off(number, firing_type="glaze", glaze_type="house-dip-glaze")
    start(staff)

    assert tab(text(staff.get("/console"))) == '<a href="/console" aria-current="page">Waiting (3)</a>'
    loading = text(staff.get(path))
    add(staff, "AC-1")
    start_firing(staff)
    firing = text(staff.get(path))

    for page in (loading, firing):
        assert tab(page) == '<a href="/console">Waiting</a>'


def test_the_tray_s_add_buttons_follow_whether_the_load_takes_a_late_add(
    staff: Console, monkeypatch: pytest.MonkeyPatch
) -> None:
    from asmbly_ceramics.web.console import loads as page

    firing_with_three_waiting(staff)
    monkeypatch.setattr(page, "accepts_late_drop_offs", lambda load: False)

    shown = tray(text(staff.get("/console/loads/L-1?waiting=open")))

    assert shown.count(WAITING_NAME) == 3
    assert "Add to L-1" not in shown
    assert "<form" not in shown
    assert "Ready for pickup" not in shown  # the late add's hint goes with its buttons


def fired_after_the_add(staff: Console) -> None:
    """Every add on `staff` is followed by another tab marking L-1 fired, before the page
    reads the load again."""
    from asmbly_ceramics.use_cases.loads import AddToLoad
    from asmbly_ceramics.web.console.services import ConsoleServices

    world = staff.world

    class AddThenFired(AddToLoad):
        def __call__(
            self,
            load_id: LoadId,
            drop_off_id: DropOffId,
            *,
            confirmed: bool,
            staff: StaffMember,
            while_firing: bool = False,
        ) -> Load:
            try:
                return super().__call__(
                    load_id, drop_off_id, confirmed=confirmed, staff=staff, while_firing=while_firing
                )
            finally:
                world.mark_fired(L_1, version(world, L_1), STAFF_MEMBER)

    app_state = staff.client.app.state  # type: ignore[attr-defined]
    console: ConsoleServices = app_state.console
    app_state.console = replace(console, add_to_load=AddThenFired(world.records, world.clock))


FIRED_ABOVE = (
    '<div class="notice notice-error" role="alert"><h2>Load L-1 is fired: '
    "its drop-offs and details can&#39;t change now.</h2>"
)


def test_a_late_add_to_a_load_marked_fired_meanwhile_says_so_above(staff: Console) -> None:
    """The load is marked fired between the late add's "is it firing?" and the page's own
    read: the page says why above, with no confirm to answer, as a late add to a load
    already fired does (400, `test_a_late_add_after_the_load_was_fired_is_refused`)."""
    firing_with_three_waiting(staff)
    fired_after_the_add(staff)

    answer = late_add(staff, "AC-2")

    assert answer.status_code == 400
    assert FIRED_ABOVE in answer.text
    assert 'id="confirm-late"' not in text(answer)
    assert state(staff, DropOffId(2)) is DropOffState.WAITING


def test_a_late_mismatch_on_a_load_marked_fired_meanwhile_says_so_above(staff: Console) -> None:
    """A confirmed late add of another firing type, with the load marked fired before the
    page reads it again: no "Add anyway" to answer, the reason above, and the same 400."""
    firing_with_three_waiting(staff)
    staff.drop_off(5, firing_type="glaze", glaze_type="house-dip-glaze")
    fired_after_the_add(staff)

    answer = late_add(staff, "AC-5", while_firing="1")

    assert answer.status_code == 400
    assert FIRED_ABOVE in answer.text
    page = text(answer)
    assert 'id="confirm-late"' not in page
    assert "AC-5 is Glaze" not in page
    assert load_of(staff).members == (DropOffId(1),)
    assert state(staff, DropOffId(5)) is DropOffState.WAITING


def test_a_tray_opens_only_on_rows_the_view_read(staff: Console, monkeypatch: pytest.MonkeyPatch) -> None:
    """`?waiting=open` on a firing load whose view only counted its waiting list (no rows)
    folds the tray to its count instead of opening it empty."""
    from asmbly_ceramics.web.console import loads as page

    firing_with_three_waiting(staff)
    read = page._view
    monkeypatch.setattr(
        page,
        "_view",
        lambda request, id, *, all_types=False, waiting_open=False: read(request, id, all_types=all_types),
    )

    shown = text(staff.get("/console/loads/L-1?waiting=open"))

    assert '<section class="waiting-folded" id="waiting"' in shown
    assert "3 Bisque drop-offs are still waiting." in shown
    assert '<section class="waiting-tray"' not in shown


def test_no_names_on_a_load_page_for_a_closed_drop_off(staff: Console) -> None:
    """A closed member reads "Closed" in the load, and a row with no contact reads "Closed"
    in the tray (never a name, never a photo), whichever way the page is opened."""
    world = staff.world
    staff.drop_off(1)
    staff.drop_off(2, name=WAITING_NAME)
    start(staff)
    add(staff, "AC-1")
    fire(staff)
    send_all(world)
    world.clock.advance(timedelta(days=40))
    assert DropOffId(1) in world.close().closed
    waiting = drop_off_of(staff, DropOffId(2))
    world.records.commit([Update(replace(waiting, contact=None, photos=()))])  # no name left to show

    for path in (
        "/console/loads/L-1",
        "/console/loads/L-1?waiting=open",
        "/console/loads/L-1?waiting=open&all=1",
    ):
        page = text(staff.get(path))
        assert "Closed" in section(page, "load"), path
        assert TEST_NAME not in page, path
        assert WAITING_NAME not in page, path
        assert "/photos/1/thumb" not in page, path
    opened = tray(text(staff.get("/console/loads/L-1?waiting=open")))
    assert '<td role="cell" class="tray-name">Closed</td>' in opened
