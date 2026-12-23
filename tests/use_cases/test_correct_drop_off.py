"""`CorrectDropOff` (#78), against the fakes: what a correction stores, and what it leaves
alone. The person and the notes are made up."""

import logging
from collections.abc import Callable
from dataclasses import replace
from datetime import timedelta

import pytest

from asmbly_ceramics.domain.dropoff import DropOff, DropOffState
from asmbly_ceramics.domain.email import EmailKind, EmailStatus
from asmbly_ceramics.domain.errors import DropOffNotEditable, InvalidDetails, NotFound
from asmbly_ceramics.domain.ids import DropOffId, ItemId
from asmbly_ceramics.ports.records import Conflict, Update
from asmbly_ceramics.use_cases.correct_drop_off import CorrectRequest
from asmbly_ceramics.use_cases.reject import RejectRequest
from tests.domain.builders import STAFF, TEST_DROP_OFF_NOTE, TEST_EMAIL
from tests.use_cases.conftest import World
from tests.use_cases.flows import STAFF_MEMBER, email_of, fired, loaded, send_all, version
from tests.use_cases.test_submit import a_request

AC_1 = DropOffId(1)
NEW_NOTE = "A second made-up slip, one coat."


def stored(world: World) -> DropOff:
    drop_off = world.records.drop_off(AC_1)
    assert drop_off is not None
    return drop_off


def correction(world: World, *, test: bool = True, note: str = NEW_NOTE) -> CorrectRequest:
    return CorrectRequest(AC_1, test, note, stored(world).version, STAFF_MEMBER)


def waiting(world: World) -> None:
    world.submit(a_request(world, test=True, test_note=TEST_DROP_OFF_NOTE))


def in_load(world: World) -> None:
    waiting(world)
    loaded(world, AC_1)


def in_fired_load(world: World) -> None:
    waiting(world)
    fired(world, AC_1)


def rejected(world: World) -> None:
    waiting(world)
    world.reject(RejectRequest(AC_1, ItemId("other"), "A made-up message.", 1, STAFF_MEMBER))


def closed(world: World) -> None:
    in_fired_load(world)
    send_all(world)
    world.clock.advance(timedelta(days=40))
    assert world.close().closed == (AC_1,)


@pytest.mark.parametrize("reach", [waiting, in_load, in_fired_load, rejected, closed])
def test_a_correction_stores_the_note_and_leaves_the_load_and_the_emails_alone(
    world: World, reach: Callable[[World], None]
) -> None:
    reach(world)
    before = stored(world)
    emails = world.records.emails_for(AC_1)
    load = None if before.load_id is None else world.records.load(before.load_id)
    history = [] if before.load_id is None else world.records.load_events(before.load_id)
    commits = len(world.records.commits)

    world.correct(correction(world))

    after = stored(world)
    assert after == replace(
        before,
        test_note=NEW_NOTE,
        test_changed_by=STAFF,
        test_changed_at=world.clock.now(),
        version=before.version + 1,
    )
    [changes] = world.records.commits[commits:]
    assert [type(change) for change in changes] == [Update]  # the drop-off, and nothing else
    assert world.records.emails_for(AC_1) == emails
    if before.load_id is not None:
        assert world.records.load(before.load_id) == load
        assert world.records.load_events(before.load_id) == history


def test_unticking_deletes_the_note(world: World) -> None:
    waiting(world)
    world.correct(correction(world, test=False, note=TEST_DROP_OFF_NOTE))
    assert (stored(world).test, stored(world).test_note) == (False, None)


def test_a_correction_logs_who_and_the_tick_never_the_note(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    waiting(world)
    caplog.set_level(logging.DEBUG)
    caplog.clear()
    request = correction(world)
    world.correct(request)
    world.correct(correction(world, test=False, note=""))
    lines = [vars(r) for r in caplog.records]
    assert [(r["event"], r["drop_off_id"], r["user"], r["outcome"]) for r in lines] == [
        ("drop_off_corrected", "AC-1", STAFF, "test"),
        ("drop_off_corrected", "AC-1", STAFF, "not_test"),
    ]
    for text in (repr(request), *(repr(value) for line in lines for value in line.values())):
        assert "made-up slip" not in text
        assert "iron wash" not in text


def test_nothing_to_change_stores_and_logs_nothing(world: World, caplog: pytest.LogCaptureFixture) -> None:
    waiting(world)
    before, commits = stored(world), len(world.records.commits)
    caplog.set_level(logging.DEBUG)
    caplog.clear()
    world.correct(correction(world, note=TEST_DROP_OFF_NOTE))
    assert stored(world) == before
    assert len(world.records.commits) == commits
    assert caplog.records == []


def test_an_old_version_overwrites_nothing(world: World) -> None:
    waiting(world)
    seen = correction(world)
    world.correct(correction(world, note="Someone else's made-up note."))
    with pytest.raises(Conflict):
        world.correct(seen)
    assert stored(world).test_note == "Someone else's made-up note."


def test_a_refused_note_stores_nothing(world: World) -> None:
    waiting(world)
    before = stored(world)
    with pytest.raises(InvalidDetails):
        world.correct(correction(world, note=f"Ask {TEST_EMAIL}"))
    assert stored(world) == before


def test_an_unknown_or_a_deleted_drop_off_is_refused(world: World) -> None:
    with pytest.raises(NotFound):
        world.correct(CorrectRequest(AC_1, True, "", 1, STAFF_MEMBER))
    waiting(world)
    world.delete_drop_off(AC_1, 1, STAFF_MEMBER)
    before = stored(world)
    assert before.state is DropOffState.DELETED
    with pytest.raises(DropOffNotEditable):
        world.correct(correction(world))
    assert stored(world) == before


def test_a_pending_email_still_sends_after_a_correction(world: World) -> None:
    waiting(world)
    world.correct(correction(world, test=False))
    assert send_all(world) == [EmailStatus.SENT]
    assert email_of(world, AC_1, EmailKind.RECEIVED).status is EmailStatus.SENT
    assert len(world.mailer.sent) == 1


def test_a_correction_racing_fired_makes_fired_conflict_and_fires_nothing(world: World) -> None:
    """The correction lands after "Fired" read the load's drop-offs and before its commit."""
    waiting(world)
    load_id = loaded(world, AC_1)
    load = world.start_firing(load_id, version(world, load_id), STAFF_MEMBER)
    read = world.records.drop_off

    def then_corrected(id: DropOffId) -> DropOff | None:
        seen = read(id)
        world.records.drop_off = read  # type: ignore[method-assign]  # one stale read only
        world.correct(correction(world))
        return seen

    world.records.drop_off = then_corrected  # type: ignore[method-assign]  # the fake read replaced to stage a race
    with pytest.raises(Conflict):
        world.mark_fired(load_id, load.version, STAFF_MEMBER)

    assert world.records.load(load_id) == load
    assert (stored(world).state, stored(world).test_note) == (DropOffState.IN_LOAD, NEW_NOTE)
    assert world.records.email(AC_1, EmailKind.READY, "") is None
    assert [email.kind for email in world.records.emails_for(AC_1)] == [EmailKind.RECEIVED]

    world.mark_fired(load_id, load.version, STAFF_MEMBER)  # the page tries again
    assert (stored(world).state, stored(world).test_note) == (DropOffState.FIRED, NEW_NOTE)
