# Phase 4: The load page's waiting tray

> **Status:** [ ] Pending

## Required reading

- [README](README.md), "Overview" (load page B) and "Domain model".
- [Phase 1](phase-1-adding-to-a-firing-load.md) and [phase 3](phase-3-load-steps-and-timeline.md),
  their hand-offs.
- The design canvas's "Load-B (chosen)" artboard
  (https://claude.ai/artifact/Jo23jYGs7qHJ4dQZj11YiJ): the loading, firing and fired
  views.
- `src/asmbly_ceramics/web/templates/console/load.html` as phase 3 leaves it: "In this
  load", "Add by ID or name", `#waiting`, the mismatch notice and "Add anyway".
- `src/asmbly_ceramics/web/console/loads.py`:
  - `add_to_load` (the route) and its `AddWhileFiring` branch from phase 1;
  - `AddState`, `_load_page`, `load_page`;
  - `_loads_page`, `loads_page` and `StartForm`.
- `src/asmbly_ceramics/web/templates/console/loads.html`: "Start a load".
- `src/asmbly_ceramics/use_cases/loads.py`: `LoadView.waiting`, for every live load
  since phase 1.

## Goal

What is in the load and what is only waiting can't be mistaken for each other.

- **While loading:** the load and a "Waiting · not in a load yet" tray sit side by side
  on a wide screen, the tray below on a phone. They look different:
  - the load is a solid card with a pink top edge;
  - the tray is a tinted box with a dashed edge.
- **While firing or fired:** the load takes the full width, and the tray folds into one
  line: "14 Bisque drop-offs are still waiting." with "Show waiting list".
  - **Firing:** the opened tray offers "Add to L-21…" on each row. It asks first, then
    adds through phase 1's rule.
  - **Fired:** the opened tray is view only. The line also offers "Start the next
    Bisque load", which opens Loads with this kiln and firing type already chosen.

## Files to create

- `src/asmbly_ceramics/web/templates/console/_waiting_tray.html`: the tray in its three
  views (open while loading, folded, opened after loading).

## Files to modify

- `src/asmbly_ceramics/web/templates/console/load.html`: the two-column layout while
  loading, and the full-width load with the folded tray otherwise. The late-add confirm
  panel.
- `src/asmbly_ceramics/web/console/loads.py`:
  - `load_page` reads `?waiting=open`;
  - `add_to_load` reads `while_firing` and turns `AddWhileFiring` into the confirm;
  - `_load_page` gains `waiting_open` and `confirm_late`;
  - `loads_page` reads `kiln` and `firing_type` to prefill "Start a load";
  - `DONE["firing"]`, the notice after "Start firing", still says "Firing started.
    Nothing can be added or removed now." (deferred from phase 1): reword it now that
    a firing load takes a confirmed late add, e.g. "Firing started. A missed drop-off
    can still be added from the waiting list.", with its test.
- `src/asmbly_ceramics/web/templates/console/loads.html`: `id="start"` on "Start a
  load".
- `src/asmbly_ceramics/web/static/app.css`: `.load-columns`, `.load-card`,
  `.waiting-tray`, `.waiting-folded`.
- `tests/web/console/test_loads.py`: below.

## Implementation details

### web

**Who may reach it:** unchanged. GET `/console/loads/{id}` and `/console/loads` need
`require_staff`. POST `.../add` needs `require_staff_post` (session, CSRF).

**Layout (`load.html`).**

- **Loading:** `<div class="load-columns">` holds:
  - **The load:** `<section class="load-card" id="load" aria-labelledby="load-title">`
    with `<h3 id="load-title">In L-21 · 6 drop-offs · 9 pieces</h3>`, the members
    table with Remove, then "Add by ID or name" (the scan box) at its foot.
  - **The tray:** `_waiting_tray.html`, open.

  The grid is `1fr` on a phone and `3fr 2fr` from `48rem`. The load comes first in the
  source, so a phone and a screen reader meet it first.
- **Firing or fired:** the load card at full width without Remove or the scan box, as
  today, then the folded tray.

**Tray, open while loading** (`<section class="waiting-tray" id="waiting"
aria-labelledby="waiting-title">`):

- `<h3 id="waiting-title">Waiting · not in a load yet</h3>`, then a muted line "Bisque ·
  14" (or "All firing types · 31").
- The firing-type filter: links "Bisque only" and "All firing types". The current one
  carries `aria-current="true"`, styled as a chip (pink, state).
- Rows: photo, ID, name, pieces, firing tag, and an "Add" button, as today.
- The tick boxes and "Add selected" stay.
- When nothing is waiting: "Nothing of this firing type is waiting."

**Tray, folded** (firing or fired, without `?waiting=open`): `<section
class="waiting-folded" id="waiting">`, one line:

- "14 Bisque drop-offs are still waiting." (or "Nothing of this firing type is
  waiting."), then a quiet link "Show waiting list" to `?waiting=open#waiting`.
- **Fired only:** a quiet link "Start the next Bisque load" to
  `/console/loads?kiln=<kiln>&firing_type=<type>#start`. It is offered only while both
  the kiln and the firing type are active; otherwise plain "Start a load" to
  `/console/loads#start`.

**Tray, opened after loading** (`?waiting=open`, firing or fired): the tray as while
loading, with "Hide waiting list" (a link to the page without the query) beside the
heading.

- **Firing:** each row's button is "Add to L-21…". It is a POST to `.../add` with
  `drop_off` and `waiting=open`. No tick boxes and no "Add selected", since adding
  several stays loading-only.
- **Fired:** no buttons and no tick boxes.

**The late add's confirm.** `add_to_load` (the route):

- Reads `while_firing = form.get("while_firing") == "1"` and passes it to
  `console.add_to_load(...)`.
- Catches `AddWhileFiring` and re-renders with `confirm_late=drop_off_id`, the tray
  open, status 409. This replaces phase 1's `problem` banner.
- The panel (`<section class="panel" id="confirm-late">`, above the load card):
  - `<h3>Add AC-264 to L-21?</h3>`
  - "L-21 is already firing. Add it only if it went into the kiln."
  - "AC-264 gets the “Ready for pickup” email with the rest when L-21 is marked
    fired."
  - A form, POST `.../add`, with `drop_off`, `while_firing=1` and `waiting=open`, and
    the button "Yes, add AC-264".
  - A Cancel link, "Don't add", to `?waiting=open#waiting`.
- A late add whose firing type differs then raises `FiringTypeMismatch`. The existing
  mismatch notice shows, and its "Add anyway" form carries `while_firing=1` as a hidden
  field when the load is firing.
- Success redirects to `?done=added&id=AC-264#load`. The notice "AC-264 added." shows
  as today, and the history line from phase 1 is on the page.
- `LoadNotLoading` (the load was marked fired meanwhile) shows its message above, as
  today.

**`?waiting=open`:** parsed as exactly `open`, anything else is ignored. Only firing
and fired loads use it; a loading load always shows the tray open.

**Notes carried from phase 1's review** (settle them in this phase):

- **One answer for a stale page's add to a firing load.** Today a stale loading page
  that posts a name or a blank to a firing load gets `LoadNotLoading` with status 400
  (`require_loading` in the route's name branch), while one that posts an ID gets
  `AddWhileFiring` with status 409. Once the confirm exists, give both the same answer:
  a name searches the waiting list as while loading, and an ID that could be added
  gets the confirm (409). Test both.
- **Don't read what the fired view never shows.** Phase 1 has `ViewLoad` read the
  waiting list (names included) for every live load. A fired load shows only the folded
  tray's count unless `?waiting=open`, and then no buttons. If the fired view shows no
  row, read only the count (or nothing) for a fired load, so no contact details are read
  for a page that never shows them (privacy note from phase 1's review). Test that the
  fired page without `?waiting=open` holds no waiting drop-off's name.

**"Start the next" prefill (`loads_page`).** Read `kiln` and `firing_type`. Each is
kept only if it is the ID of an **active** item in that list (`_item` and
`active_items`); anything else is dropped, never echoed. Build
`StartForm(kiln=..., firing_type=..., date=today)`. `test` stays unticked.

**CSS** (console section):

- `.load-columns`: grid, `gap: var(--space-5)`; two columns from `48rem`.
- `.load-card`: `--surface`, `--radius-card`, and a top border of
  `--border-width-accent` in `--accent-strong` (state: this is the load).
- `.waiting-tray`: `--notice-bg` background, `--border-width dashed --control-edge`,
  `--radius-card`. The dashed edge meets 3:1 with `--control-edge`.
- `.waiting-folded`: one wrapping flex row, `--notice-bg`, dashed edge, `--space-3`
  padding.

## Tests

In `tests/web/console/test_loads.py`:

- `test_loading_shows_the_load_and_an_open_tray_side_by_side`: `load-columns` holds
  `id="load"` before `id="waiting"`, the tray says "not in a load yet", and its rows
  have Add buttons.
- `test_firing_folds_the_tray_with_a_count`: "3 Bisque drop-offs are still waiting."
  and the "Show waiting list" link; no row of the tray is on the page.
- `test_firing_tray_opens_with_add_to_load_buttons`: `?waiting=open` shows rows with
  "Add to L-n…", and no tick boxes or "Add selected".
- `test_a_late_add_asks_first`: POST add without `while_firing` answers 409 with the
  confirm (the IDs, and the email sentence). The load is unchanged.
- `test_a_confirmed_late_add_joins_the_firing_load`: POST with `while_firing=1`
  redirects, the drop-off is in the load, and history shows "Added AC-n while firing".
- `test_a_late_add_of_another_firing_type_asks_twice`: the mismatch's "Add anyway"
  carries `while_firing=1`, and it adds.
- `test_a_late_add_after_the_load_was_fired_is_refused`
- `test_fired_tray_is_view_only_and_offers_the_next_load`: no add form in `#waiting`,
  and the "Start the next Bisque load" link carries the kiln and firing type.
- `test_start_the_next_load_prefills_only_active_items`:
  - `?kiln=<active>&firing_type=<active>` selects them;
  - a retired, unknown or malformed value is ignored and not on the page.
- `test_waiting_param_other_than_open_is_ignored`
- `test_no_names_on_a_load_page_for_a_closed_drop_off`: the existing "Closed" text
  stays in the tray.

In `tests/web/test_style.py`:

- `test_console_actions_are_purple_and_state_is_pink`: add `.load-card` (state edge).
- New contrast pairs: `("text", "notice-bg", 4.5)` already exists;
  `("control-edge", "notice-bg", 3.0)` for the dashed edge.

## Acceptance criteria

1. While loading, the load and the waiting tray are side by side on a wide screen and
   stacked on a phone, and look different: a solid card with a pink edge, and a tinted
   dashed box.
2. While firing or fired, the tray is one line with the count and "Show waiting list".
3. While firing, the opened tray adds one drop-off after a confirm that names the load,
   the drop-off and the email. A history line records it.
4. Once fired, the opened tray is view only, and "Start the next <type> load" opens
   Loads with that kiln and firing type chosen.
5. Query values (`waiting`, `kiln`, `firing_type`) outside what is allowed are ignored
   and never shown.

## Verification

- [ ] `uv run ruff check . && uv run ruff format --check .`
- [ ] `uv run mypy`
- [ ] `uv run pytest --cov`
- [ ] Locally on the fakes: screenshots at 390px and 1280px of a loading, a firing (with
      the tray folded and opened) and a fired load. The confirm's keyboard order is
      "Yes, add", then "Don't add".
- [ ] After the merge, on stage, with test loads and made-up drop-offs:
  - add a drop-off to a firing test load from the opened tray;
  - confirm, and see the history line;
  - mark it fired, and see that drop-off's email in the load's email list;
  - on the fired load, follow "Start the next … load" and see the kiln and firing type
    chosen.

## Rollout

Nothing reaches AWS beyond the merge's deploy. This is the phase that offers phase 1's
rule to staff. Undo: a revert pull request. The rule stays, unused, until phase 1 is
reverted too.

## Admin actions

Tell ceramics staff that a missed drop-off can be added to a firing load from "Show
waiting list" (README, with phases 3 and 5).

## Hand-off

- [ ] The load page's layout is final for this plan.
- [ ] `loads_page` takes `kiln` and `firing_type` to prefill "Start a load".
