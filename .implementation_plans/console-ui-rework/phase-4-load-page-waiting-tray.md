# Phase 4: The load page's waiting tray

> **Status:** [x] Complete — 2026-12-11 on branch feat/console-ui-rework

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
- `src/asmbly_ceramics/use_cases/loads.py`: `ViewLoad.__call__` gains
  `waiting_rows: bool = True`; `LoadView` gains `waiting_count: int` (the waiting
  drop-offs of the shown filter, for every live load). With `waiting_rows=False`,
  `LoadView.waiting` is `()` and only the count is kept, so the folded tray carries no
  name. Still logs nothing.
- `src/asmbly_ceramics/web/console/services.py` (if `view_load`'s type there names the
  signature) and `tests/use_cases/test_loads.py`: the count, and no rows without
  `waiting_rows`.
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

  The grid is `1fr` on a phone and `3fr 2fr` from `64rem`, where the load's table (with
  its Remove) fits in its column (`app.css`, `.load-columns`). The load comes first in
  the source, so a phone and a screen reader meet it first.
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
  - `AddWhileFiring`'s own message, passed from the route as `late_question`: "L-21 is
    already firing. Add AC-264 only if it went into the kiln." (The whole-branch review
    moved it out of the template, which had restated it.)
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

**Which reads carry rows.** The page asks `ViewLoad` for rows
(`waiting_rows=True`) only when it shows them: while loading, and for a firing or fired
load with `?waiting=open` (or a re-render that opens the tray: the late confirm, a
name search, a refusal posted with `waiting=open`). Otherwise it asks for the count only.

**The posted `waiting` field.** The tray's forms post `waiting=open`; the route reads it
as exactly `open` (anything else is ignored) and keeps the tray open on a re-render.
Success still redirects to `?done=added&id=...#load`.

**`?waiting=open`:** parsed as exactly `open`, anything else is ignored. Only firing
and fired loads use it; a loading load always shows the tray open.

**Notes carried from phase 1's review** (settle them in this phase):

- **One answer for a stale page's add to a firing load.** Today a stale loading page
  that posts a name or a blank to a firing load gets `LoadNotLoading` with status 400
  (`require_loading` in the route's name branch), while one that posts an ID gets
  `AddWhileFiring` with status 409. Once the confirm exists, give both the same answer:
  a name searches the waiting list as while loading, and an ID that could be added
  gets the confirm (409). Test both. On a firing load, the name's matches show in the
  opened tray in place of its rows, each with "Add to L-21…" (no plain Add); a blank or
  a name that matches nothing shows its message above, with the tray open (400). A
  fired (or deleted) load still answers `LoadNotLoading` (400).
- **The late mismatch's notice.** Today the mismatch notice lives in the scan box, which
  a firing load doesn't show. On a firing load it shows where the late confirm panel
  goes (above the load card), with "Add anyway" carrying `while_firing=1`, `confirm=1`
  and `waiting=open`.
- **Don't read what the fired view never shows.** Phase 1 has `ViewLoad` read the
  waiting list (names included) for every live load. A fired load shows only the folded
  tray's count unless `?waiting=open`, and then no buttons. If the fired view shows no
  row, read only the count (or nothing) for a fired load, so no contact details reach
  a page that never shows them (privacy note from phase 1's review). As built, the count
  goes through `Records.count_drop_offs_in({WAITING}, firing_type)` (added in
  [#70](https://github.com/asmbly-makerspace/asmbly-ceramics/issues/70)), so the store
  returns a number and no waiting drop-off (see the hand-off). Test that the fired page
  without `?waiting=open` holds no waiting drop-off's name.

**"Start the next" prefill (`loads_page`).** Read `kiln` and `firing_type`. Each is
kept only if it is the ID of an **active** item in that list (`_item` and
`active_items`); anything else is dropped, never echoed. Build
`StartForm(kiln=..., firing_type=..., date=today)`. `test` stays unticked.

**CSS** (console section):

- `.load-columns`: grid, `gap: var(--space-5)`; two columns from `64rem` (built: at
  `48rem` the load's Remove was clipped in its column, measured in headless Chromium).
- `.tray-list` (built, after review): each tray row is a small grid, its ID, name,
  pieces and firing type stacked between the photo and the Add, so the tray never
  scrolls sideways at 390px, 768px, 1024px or 1280px; the header row is visually hidden
  and the table keeps its ARIA roles.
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
- `test_a_late_add_needs_csrf` and `test_a_late_add_not_in_group_not_allowed`: a POST
  with `while_firing=1` and no CSRF token answers 403, and one from a signed-in member
  outside `ceramics` sees "not allowed"; the load is unchanged either way (carried from
  phase 1's review).
- `test_a_stale_name_on_a_firing_load_searches_the_waiting_list`: a name posted to a
  firing load lists its matches with "Add to L-n…" (200); a blank answers 400 with the
  tray open; and an ID answers the 409 confirm.
- `test_the_firing_notice_says_a_missed_drop_off_can_still_be_added`: `?done=firing`
  shows the reworded notice.
- `test_fired_page_without_waiting_open_holds_no_waiting_name`: a fired load's page
  (no `?waiting=open`) holds the count but no waiting drop-off's name; with
  `?waiting=open` the rows show, without buttons.
- `test_fired_tray_is_view_only_and_offers_the_next_load`: no add form in `#waiting`,
  and the "Start the next Bisque load" link carries the kiln and firing type.
- `test_start_the_next_load_prefills_only_active_items`:
  - `?kiln=<active>&firing_type=<active>` selects them;
  - a retired, unknown or malformed value is ignored and not on the page.
- `test_waiting_param_other_than_open_is_ignored`
- `test_no_names_on_a_load_page_for_a_closed_drop_off`: the existing "Closed" text
  stays in the load card and in the tray, with no name and no photo.

Existing tests that change: `test_once_firing_the_page_offers_no_add_or_remove` and
`test_adding_to_a_firing_load_from_a_stale_page_says_it_is_firing`, renamed
`test_adding_to_a_firing_load_from_a_stale_page_asks_first` (the 409 is now the
confirm panel, not the banner).

In `tests/use_cases/test_loads.py`:

- `test_view_load_counts_waiting_without_rows_when_not_asked`: `waiting_rows=False`
  gives `waiting == ()` and the right `waiting_count`, for a firing and a fired load.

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

- [x] `uv run ruff check . && uv run ruff format --check .`: clean (2026-12-11).
- [x] `uv run mypy`: no issues in 234 source files.
- [x] `uv run pytest --cov`: 4123 passed, coverage 99.37% (floor 90%); the 3 `[awk]`
      cases of `tests/repo/test_offshore_guardrails.py` fail in this
      container and on `origin/main` too; the cause is not established (suspected
      session tooling) and this branch doesn't touch them. CI's PR check decides.
- [x] Static headless render (2026-12-11): the load page rendered by the app on the
      in-memory fakes, saved as HTML with `app.css`, opened in headless Chromium at
      390px and 1280px. Seen: loading, the load card (pink top edge) and the dashed,
      tinted tray side by side at 1280px (about 3:2) and stacked, load first, at 390px;
      firing, the tray folded to "3 Bisque drop-offs are still waiting." and opened with
      "Add to L-1…" on each row, no tick boxes; the late confirm above the load card,
      keyboard order "Yes, add AC-2" then "Don't add"; the late mismatch with "Add
      anyway"; fired, folded with "Show waiting list" and "Start the next Bisque load",
      and opened view only. No page scrolls sideways at 390px (after `.table-box` became
      the containing block of its hidden labels). No screenshots are committed.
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

- [x] The load page's layout is final for this plan: `load.html` shows the late confirm
      (`#confirm-late`: the panel, or the late mismatch's notice), then
      `<section class="load-card" id="load">` (members, and the scan box `#add` while
      loading), then `_waiting_tray.html` (`#waiting`: `.waiting-tray` open, or
      `.waiting-folded`). While loading the two sit in `.load-columns`.
- [x] `loads_page` takes `kiln` and `firing_type` to prefill "Start a load"
      (`_active_param`: kept only when the ID of an active item, never echoed); the
      section is `#start`.
- [x] `ViewLoad(..., waiting_rows=False)` counts a firing or fired load's waiting list
      without rows (`LoadView.waiting_count`); a loading load's rows are always read.
      The page reads rows only when it shows them (`_view(..., waiting_open=)`).
- [x] `add_to_load` reads `while_firing` and `waiting` (each parsed whole), answers
      `AddWhileFiring` with the confirm (409, tray open), and a name posted to a firing
      load with a search in the opened tray; a late add redirects to `...#load`. An add
      refused on a firing load says why above (`_load_page` moves `AddState.error`).
- [x] `DONE["firing"]` now says a missed drop-off can still be added.
- [x] The tray's own count is the context key `tray_count`: `waiting_count` is the
      layout's Waiting tab, which a load page leaves without a count.
- [x] Done after this phase, in [#70](https://github.com/asmbly-makerspace/asmbly-ceramics/issues/70):
      the `Records` port has `count_drop_offs_in(states, firing_type=None) -> int` (the
      in-memory fake, and the DynamoDB adapter's GSI1 query with `Select="COUNT"`, every
      page summed). `ViewLoad`'s folded count (`WaitingList.count`) uses it, so no waiting
      drop-off, and none of its contact details, is returned to count them.
- Not done here: the Edit and Cancel links of the timeline, details, record and notes
  keep `?all=1` but not `?waiting=open`, so opening one folds the tray again.
