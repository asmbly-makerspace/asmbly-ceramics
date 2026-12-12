# Phase 1: Adding a drop-off to a firing load

> **Status:** [x] Complete — 2026-12-11 on branch feat/console-ui-rework

## Required reading

- [README](README.md), "Domain model".
- `src/asmbly_ceramics/domain/load.py`: `add_to_load`, `remove_from_load`,
  `accepts_drop_offs`, `can_start_firing`, `start_firing`, `require_loading`.
- `src/asmbly_ceramics/domain/errors.py`: `LoadNotLoading` and `FiringTypeMismatch`, the
  closest existing confirmable refusal.
- `src/asmbly_ceramics/use_cases/loads.py`: `AddToLoad`, `AddManyToLoad`, `_event`
  (a load history line committed with its change), `ChangeLoad` (a use case that takes
  the clock and writes an event), `ViewLoad`.
- `src/asmbly_ceramics/composition.py` and `tests/use_cases/conftest.py`: where
  `AddToLoad(records)` is built.
- `tests/domain/test_load.py` and `tests/use_cases/test_loads.py`: the tests of adding.
- `docs/architecture.md`, "The domain, as the stories describe it", the load bullet.
- Story #4's criteria.

## Goal

A firing load takes one more drop-off when the caller confirms it, and writes a history
line saying so. A fired or deleted load still takes nothing. Removing, and adding several
at once, stay loading-only. `ViewLoad` returns the waiting list for every live load. No
page offers the late add yet (phase 4 does), so the console looks the same.

## Files to create

None.

## Files to modify

- `src/asmbly_ceramics/domain/errors.py`: add `AddWhileFiring`, and reword
  `LoadNotLoading`'s message.
- `src/asmbly_ceramics/domain/load.py`: add `accepts_late_drop_offs`, and change
  `add_to_load` to take `while_firing`; update the module docstring's rule.
- `src/asmbly_ceramics/use_cases/loads.py`: `AddToLoad` takes the clock and
  `while_firing`, and writes the history line. `AddManyToLoad` calls `require_loading`
  first. `ViewLoad` reads the waiting list for every live load. Three texts go stale and
  change with it: the module docstring ("adding or removing a drop-off writes none"
  gains "except an add while firing"), `StartFiring`'s docstring ("nothing can be added
  or removed after this" becomes "nothing can be removed after this, and an add needs a
  confirm"), and `MarkFired`'s comment "no race changes a firing load's members" (a late
  add now can; the versioned commit still makes the loser `Conflict`).
- `src/asmbly_ceramics/composition.py`: `AddToLoad(records, clock)`.
- `tests/use_cases/conftest.py`: the same.
- `src/asmbly_ceramics/web/console/loads.py`: `add_to_load` (the route) catches
  `AddWhileFiring` beside `LoadNotLoading` and shows its message above the page (the
  `problem` banner, status 409). Without this, a stale page's add to a firing load would
  be a 500. The comment on its `LoadNotLoading` branch ("the add field is gone once
  firing") becomes "once fired". It never passes `while_firing`, so no page adds to a firing load until
  phase 4.
- `tests/web/console/test_loads.py`: the test below, and the old message's text.
  `test_nothing_can_be_added_or_removed_once_firing` (line 646) adds AC-2 *by ID* to a
  firing load: it now gets `AddWhileFiring`'s message with status 409, not
  `LoadNotLoading`'s; its removal still gets `LoadNotLoading`'s new text. Rename it to
  say so. `test_the_load_pages_build_no_refusal_of_their_own` gains `"AddWhileFiring("`.
- `tests/domain/test_load.py`: the tests below, and the old message's text.
  `test_nothing_is_added_or_removed_once_firing` (line 301) is parametrized over
  `FIRING` and `FIRED` and expects `LoadNotLoading` from `add_to_load`: with this rule
  the `FIRING` case raises `AddWhileFiring`. Keep it for `FIRED` only (the new tests
  cover firing). `test_the_predicates_agree_with_the_refusals` gains
  `accepts_late_drop_offs`.
- `tests/domain/test_errors.py`: `EXPECTED` gains an `AddWhileFiring` row (line 100
  checks that every `DomainError` subclass has one), and `LoadNotLoading`'s row takes
  the new text.
- `tests/use_cases/test_loads.py`: the tests below.
  `test_nothing_can_be_added_or_removed_once_firing` (line 366) expects `LoadNotLoading`
  from `add_to_load(..., confirmed=True)` on a firing load: it now gets `AddWhileFiring`
  and stores nothing; the removal still gets `LoadNotLoading`. Rename it to say so.
- `tests/use_cases/test_no_personal_details_logged.py`: the log check, extended to a
  late add (the phase's `test_nothing_logged_names_a_person` item lives here, not in
  `test_loads.py`).
- `docs/architecture.md`: the load bullet's rule ("drop-offs are added and removed only
  while it is loading") becomes "added and removed while it is loading; while firing, a
  missed drop-off can still be added, one at a time and after a confirm, with a history
  line; a fired load and its drop-offs can't change". The history bullet ("Adding or
  removing a drop-off writes none") gains "except an add while firing".

## Implementation details

### app

**`domain/errors.py`**

```python
class AddWhileFiring(DomainError):
    def __init__(self, load_id: LoadId, drop_off_id: DropOffId) -> None:
        super().__init__(f"{load_id} is already firing. Add {drop_off_id} only if it went into the kiln.")
        self.load_id = load_id
        self.drop_off_id = drop_off_id
```

The message names IDs only.

`LoadNotLoading`'s message ("Load L-21 is firing: nothing can be added or removed.") is
no longer true of a firing load, which now takes a late add. Three things raise it:
`change_load`, `remove_from_load` and `add_to_load` in the domain, plus the routes'
stale-page checks. So it becomes one sentence that is true for all of them: "Load L-21
is firing: that can only be done while it is loading." The tests that quote the old
text (`tests/domain/test_errors.py`, `test_load.py` around line 304, and
`tests/web/console/test_loads.py` around lines 657, 659, 722 and 920) change with it. The
whole-branch review later found that sentence untrue for a late add to a load marked
fired meanwhile, so a fired or deleted load now says "Load L-21 is fired: its drop-offs
and details can't change now."; a firing load keeps the sentence above.

**`domain/load.py`**

```python
def accepts_late_drop_offs(load: Load) -> bool:
    """A missed drop-off can still be added to `load`, after a confirm: it is firing."""
    return load.status is LoadStatus.FIRING


def add_to_load(
    load: Load, drop_off: DropOff, *, confirmed: bool, while_firing: bool = False
) -> tuple[Load, DropOff]:
    """Add a waiting drop-off to a loading load, or, with `while_firing`, to a firing one.
    A firing load without `while_firing` raises `AddWhileFiring` (the page asks first).
    A different firing type from the load's needs `confirmed`."""
```

The order of checks:

1. If neither `accepts_drop_offs(load)` nor `accepts_late_drop_offs(load)`, raise
   `LoadNotLoading` (fired, deleted).
2. The existing checks, in their order: `AlreadyInLoad`, `NotWaiting`, `LoadFull`.
3. If `accepts_late_drop_offs(load)` and not `while_firing`, raise `AddWhileFiring`.
4. `FiringTypeMismatch`, unless `confirmed`.

`AddWhileFiring` comes after every refusal no confirm can cure, so the page asks "Add
it only if it went into the kiln" only about a drop-off it could add.

`while_firing=True` on a loading load is harmless: it adds as usual.

`accepts_drop_offs`, `can_start_firing`, `start_firing`, `remove_from_load` and
`require_loading` don't change.

**`use_cases/loads.py`**

```python
class AddToLoad:
    def __init__(self, records: Records, clock: Clock) -> None: ...

    def __call__(
        self,
        load_id: LoadId,
        drop_off_id: DropOffId,
        *,
        confirmed: bool,
        staff: StaffMember,
        while_firing: bool = False,
    ) -> Load:
        """... `AddWhileFiring` (unless `while_firing`: the page asks "Add to L-21?") ..."""
```

- When the load was firing, commit `[Update(new_load), Update(added), _event(load,
  staff, now, f"Added {drop_off.id} while firing")]`, with `now = self._clock.now()`.
  Otherwise commit as today, with no event.
- Log `added_to_load` as today, with `outcome="while_firing"` added when it applies
  (`log_event` takes only its fixed fields, so not a `while_firing` field).
- `AddManyToLoad.__call__`: call `require_loading(load)` before the loop, so a firing
  load is refused as `LoadNotLoading` and not as `AddWhileFiring` for its first
  drop-off.
- `ViewLoad.__call__`: read the waiting list when
  `load.status in (LoadStatus.LOADING, LoadStatus.FIRING, LoadStatus.FIRED)`
  (`LIVE_STATUSES`). Update the `LoadView.waiting` comment to say so.

**Wiring:** `composition.py` and `tests/use_cases/conftest.py` build
`AddToLoad(records, clock)`.

**Logging:** IDs and the username only, as today. Never a name.

## Tests

**`tests/domain/test_load.py`**

- `test_a_firing_load_asks_before_adding`: `AddWhileFiring` names both IDs, and nothing
  changes.
- `test_a_firing_load_takes_a_confirmed_drop_off`: the member is appended, the drop-off
  is `IN_LOAD` with the load's ID, and the status stays `FIRING`.
- `test_a_fired_or_deleted_load_takes_nothing_even_confirmed`: `LoadNotLoading`, for
  `FIRED` and `DELETED`, with and without `while_firing`.
- `test_a_firing_load_still_checks_capacity_waiting_and_firing_type`: `LoadFull`,
  `NotWaiting`, `AlreadyInLoad`, and `FiringTypeMismatch` without `confirmed`, each with
  `while_firing=True`.
- `test_a_firing_load_refuses_what_no_confirm_can_cure_before_asking`: without
  `while_firing`, `LoadFull`, `NotWaiting` (fired, rejected, closed) and `AlreadyInLoad`
  come before `AddWhileFiring`; a glaze drop-off on a bisque load gets `AddWhileFiring`
  first.
- `test_removing_from_a_firing_load_is_still_refused`: `LoadNotLoading`.
- `test_accepts_late_drop_offs_only_while_firing`: covers each status.
- `test_load_not_loading_says_it_needs_loading`: the new text, for firing and for
  fired.
- `test_a_firing_load_still_cannot_start_firing`: `can_start_firing` is False.

**`tests/use_cases/test_loads.py`**

- `test_add_to_a_firing_load_without_confirming_stores_nothing`
- `test_add_to_a_firing_load_writes_a_history_line`: the line is exactly "Added AC-n
  while firing", by the staff username, at the clock's time.
- `test_add_to_a_loading_load_writes_no_history`: as today.
- `test_add_many_to_a_firing_load_is_refused_as_not_loading`
- `test_a_late_add_that_loses_to_mark_fired_is_a_conflict`: a late add that read the
  load while firing, after "Fired" landed, gets `Conflict`; the drop-off stays waiting,
  with no history line and no `added_to_load` log.
- `test_marking_fired_emails_a_drop_off_added_while_firing`: start, fire, add with
  confirm, mark fired. One ready email for each member, the late one included.
- `test_view_of_a_firing_and_a_fired_load_carries_the_waiting_list`
- In `tests/use_cases/test_no_personal_details_logged.py`, the existing log check
  (`test_nothing_logged_holds_personal_details`), extended to a late add.

**`tests/web/console/test_loads.py`**

- `test_adding_to_a_firing_load_from_a_stale_page_says_it_is_firing`: a POST to
  `/console/loads/L-n/add` with an ID, on a firing load, answers 409 with "L-n is already
  firing. Add AC-n only if it went into the kiln." and the load is unchanged.

## Acceptance criteria

1. `add_to_load` on a firing load without `while_firing` raises `AddWhileFiring` naming
   the load and the drop-off, and stores nothing, for a drop-off it could otherwise add
   (one already in a load, not waiting, or a full load gets that refusal instead).
2. With `while_firing=True`, the drop-off joins the firing load, and one history line
   "Added AC-n while firing" is committed with it.
3. A fired or deleted load refuses every add (`LoadNotLoading`). Removing stays
   loading-only. `AddManyToLoad` refuses a firing load.
4. Marking the load fired emails the late drop-off with the rest.
5. `ViewLoad` returns the waiting list for loading, firing and fired loads.
6. The console's pages behave as before. The add route still refuses a firing load,
   now with `AddWhileFiring`'s message.

## Verification

- [ ] `uv run ruff check . && uv run ruff format --check .`
- [ ] `uv run mypy`
- [ ] `uv run pytest --cov` (the floor in `pyproject.toml` holds)
- [ ] `domain/` and `use_cases/` still import no `boto3`, `botocore`, `starlette` or
      `jinja2` (the existing test).
- [ ] No log line, error or fixture holds a name, email or phone.
- [ ] After the merge, on stage: open a firing test load and try adding a drop-off with
      the scan box. It is refused with "L-n is already firing. Add AC-n only if it went
      into the kiln." Nothing is offered to confirm until phase 4.

## Rollout

Nothing reaches AWS beyond the deploy every merge runs. The new rule ships dark: no page
offers the confirm until phase 4. Undo: a revert pull request.

## Admin actions

When this merges, the maintainer updates story #4's criterion and epic #1's Decided
section (README, Admin actions).

## Hand-off

- [x] `domain/load.py`: `add_to_load(load, drop_off, *, confirmed, while_firing=False)`
      and `accepts_late_drop_offs(load)` (firing only). `accepts_drop_offs` and
      `require_loading` are unchanged and still mean "loading".
- [x] `domain/errors.py`: `AddWhileFiring(load_id, drop_off_id)`, message "L-21 is
      already firing. Add AC-264 only if it went into the kiln.", attributes `load_id`
      and `drop_off_id`. `LoadNotLoading`'s message is now "Load L-21 is firing: that
      can only be done while it is loading."
- [x] `use_cases/loads.py`: `AddToLoad(records, clock)(load_id, drop_off_id, *,
      confirmed, staff, while_firing=False)`. A late add commits the history line
      "Added AC-264 while firing" and logs `added_to_load` with `outcome="while_firing"`
      (`log_event` takes only its fixed fields, so not a `while_firing` field).
      `AddManyToLoad` refuses a firing load with `LoadNotLoading`.
- [x] `LoadView.waiting` is filled for every live load (loading, firing, fired); the
      template still shows it only while loading. *Superseded by phase 4:* the page
      shows a firing or fired load's tray, and its rows are read only when the tray is
      opened (`waiting_rows`); otherwise they are only counted.
- [x] `web/console/loads.py`: `POST /console/loads/<id>/add` answers `AddWhileFiring`
      with its message above the page, status 409. It never passes `while_firing`:
      phase 4 adds the confirm (a `while_firing` form field) and offers it.
      *Superseded by phase 4:* the route now reads `while_firing` from the confirm's
      "Yes" and asks "Add AC-264 to L-21?" in a panel by the tray.
- Deferred to phase 4: the notice after "Start firing" still says "Firing started.
  Nothing can be added or removed now." (`web/console/loads.py`, `DONE`), true
  while no page offers the late add.
