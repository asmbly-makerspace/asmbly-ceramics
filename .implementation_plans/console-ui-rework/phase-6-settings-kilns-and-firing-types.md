# Phase 6: Settings: kilns and firing types, edit in place

> **Status:** [x] Complete — 2026-12-11 on branch feat/console-ui-rework

## Required reading

- [README](README.md), "Overview" (settings A).
- [Phase 5](phase-5-settings-sections.md), its hand-off: `Section`, `_section_page`,
  `list.html`, and the `?add=1` and `.edit-panel` pattern.
- The design canvas's "Main" (Kilns A) and "Settings-A (chosen)" artboards
  (https://claude.ai/artifact/Jo23jYGs7qHJ4dQZj11YiJ): the kilns table with counts
  columns, the edit row, and "New elements fitted…".
- `src/asmbly_ceramics/web/console/settings.py`: `ProgramForm`, `CountsForm`,
  `_program_row`, `_counts_row`, `program_values`, `set_default_program`,
  `set_kiln_counts`, `record_new_elements`.
- `src/asmbly_ceramics/domain/`: `describe_program`, `nameable_cones`, `KilnCounts`
  (`since_elements`, `all_time`, `as_of`).
- `tests/web/console/test_settings.py`: the program, counts and new-elements tests.
- Issue #47, which this phase closes: Settings' default program moves onto the firing
  record's controls.
- `src/asmbly_ceramics/web/templates/console/_record.html`: the `choose` and `whole`
  macros, `.segmented` and `.unit-row-joined`, which the program form reuses.

## Goal

The kilns and firing types sections show their facts in columns, with one Edit per row.
Edit swaps that row for its forms, server-side; Cancel and a successful Save swap it
back.

- **Kilns:** the columns are "Since new elements" and "All time", with the date the
  counts were set. The edit row holds:
  - the counts form;
  - "New elements fitted…", which asks before it restarts the firing number;
  - Retire.
- **Firing types:** a "Default program" column (cone · speed · preheat · hold, or
  "None"). The edit row holds the program form and Retire. The program form uses the
  firing record's controls (#47):
  - cone and speed are one-tap choices, with "—" for not set;
  - preheat and hold are number boxes with their unit joined to the box.

After this phase, no `<details>` is left anywhere in the console.

## Files to create

- `src/asmbly_ceramics/web/templates/console/settings/_kilns_table.html`
- `src/asmbly_ceramics/web/templates/console/settings/_firing_types_table.html`
- `src/asmbly_ceramics/web/templates/console/_controls.html`: the `choose` and `whole`
  macros, moved from `_record.html` with an id prefix argument.

## Files to modify

- `src/asmbly_ceramics/web/templates/console/settings/list.html`: include the kilns or
  firing types table for those sections, the plain table otherwise. Drop the extra
  `<details>` rows.
- `src/asmbly_ceramics/web/console/settings.py`:
  - `section_page` reads `?edit=<item>` and `?confirm=elements`;
  - `_counts_row` and `_program_row` gain `editing` and the column values;
  - `record_new_elements` requires `confirm=1`.
- `src/asmbly_ceramics/web/static/app.css`:
  - `.edit-row`, and number columns right-aligned with `font-variant-numeric:
    tabular-nums`;
  - remove `summary`, `details.panel > summary` and the other rules left only for
    `<details>`.
- `src/asmbly_ceramics/web/templates/console/_record.html`: import `choose` and
  `whole` from the new `_controls.html` (no change to what it renders).
- `tests/web/console/test_settings.py`, `tests/web/test_style.py`: below.

## Implementation details

### web

**Who may reach it:** as phase 5. GET needs `require_staff`; every POST needs
`require_staff_post` (session, CSRF). No route is added.

**`?edit=<item>`** on `/console/settings/kilns` and `/console/settings/firing-types`:

- It is kept only if it is the ID of an item in that list (active or retired view).
  Otherwise it is ignored and never echoed.
- One row is in edit at a time. Edit is a link `?edit=<id>#item-<id>`, with visually
  hidden text "Edit Athena".
- A refused program or counts save opens its item's row (`ProgramForm.item`,
  `CountsForm.item`), as `open` does today.
- The edit row is `<tr class="edit-row" id="item-<id>"><td colspan="…">`, holding an
  `.edit-panel`. Cancel links back to the section, `#item-<id>`.
- In the retired view rows have no Edit, only Bring back and Delete (phase 5).
- Phase 5's fixes, kept: a saved program, counts or new elements for a retired item
  comes back with `view=retired` (`_view_of`), and a new-elements `Conflict` shows the
  retired view when its kiln is retired (`_section_page(focus=…)`). Keep both, and their
  tests, when these forms move into the edit row.
- The edit row's panel takes its colour from the one `.console .edit-panel` rule (phase
  5); `.edit-row .edit-panel` sets only its margin, as `.timeline` and
  `.settings-section` do.

**Kilns table (`_kilns_table.html`).**

| Kiln | Since new elements | All time | In use | |
| --- | --- | --- | --- | --- |
| Athena | 41 | 1,208 | In use | Edit |

- Counts come from `item.counts`, formatted with `,`, with "Set May 3" (`as_of`) as a
  muted line under the numbers. "Not set" when there are none.
- **The edit row**, in this order:
  1. **Firing counts** form (POST `/console/settings/kilns/{id}/counts`): the two number
     fields, starting blank as today (`_counts_row`'s docstring says why), the hint
     "Athena's counts today. Each fired load's suggested firing numbers count on from
     them.", and "Save counts".
  2. **"New elements fitted…"**, a quiet button-styled link to
     `?edit=<id>&confirm=elements#item-<id>`. With `confirm=elements` it becomes the
     confirm:
     - "Firing # for Athena restarts at 1 from its next firing. The all-time count
       carries on.";
     - a POST to `/new-elements` with `confirm=1`, "Yes, new elements";
     - Cancel.
  3. **Retire** (the existing POST), at the panel's foot.
  4. **Cancel.**
- `record_new_elements` without `confirm=1` changes nothing and shows that confirm, so a
  stale or crafted POST can't restart the count in one tap. This is a behaviour change:
  today one click in an opened `<details>` posts it.

**Firing types table (`_firing_types_table.html`).**

| Firing type | Default program | Tags | In use | |
| --- | --- | --- | --- | --- |
| Glaze | Cone 6 · Slow · 2 h preheat · 10 min hold | Needs a glaze type | In use | Edit |

- The program summary is `describe_program` (as the `<summary>` shows today), or
  "None".
- **The edit row:**
  1. **Default program** form (POST `/console/settings/firing-types/{id}/program`),
     with the hint and "Save program". It uses the firing record's controls (#47):
     - **Cone and speed:** `.segmented` radios, "—" first for not set, as
       `_record.html`'s `choose` macro draws them. Retired cones show "(retired)" as
       today.
     - **Preheat hours and hold minutes:** `.unit-row-joined` boxes, as the `whole`
       macro draws them.
     - The field names, the bounds (`WHOLE_RANGES`) and the route stay as they are.
     - Each error still lands on its field: `field-invalid` on the row,
       `aria-describedby`, and the radiogroup labelled as in `_record.html`.
     - Move `choose` and `whole` into a shared `console/_controls.html` imported by both
       templates, rather than copying them. Their ids take a prefix
       (`prog-<item>-`), so two forms on one page never share an id.
  2. **Retire.**
  3. **Cancel.**

**Phone.** The tables keep their `.table-box` horizontal scroll. The edit row's panel
spans every column, and its forms stack.

**Redirects.** Unchanged from phase 5: success lands on the section without `edit`, so
the row is back in read mode with the notice.

### Settled at prep (2026-12-11)

- **The shared macros' signature.** `_record.html`'s `choose` and `whole` read the
  page's `record` (its `fields`, `errors`, `labels`, `whole`, `suggested`), `view.kiln`
  (the suggestion hint) and `focus_edit` (autofocus), so moving them needs more than an
  id prefix. `_controls.html`'s macros take what they draw as arguments: `choose(prefix,
  name, label, value, error, options)` and `whole(prefix, name, label, value, error, low,
  high, unit, hint=none, autofocus=false)`. Ids are `<prefix><name>`, `<prefix><name>-<n>`,
  `<prefix><name>-error`, `<prefix><name>-hint` and `<prefix><name>-label`, so with the
  prefix `rec-` the record's markup is unchanged after whitespace normalisation. `_record.html`
  keeps a thin wrapper that passes `record`'s values and its kiln hint.
- **`?edit=` in the retired view.** Retired rows show no Edit link, but a refused or
  conflicted program, counts or new-elements form of a retired item (phase 5's
  `focus`) still opens that item's edit row in the retired view, without Retire (Bring
  back and Delete stay on the read row). `?edit=<id>` is kept when `<id>` is an item of
  the list shown in the view shown.
- **`record_new_elements` without `confirm=1`.** An unknown kiln is still a 404 first.
  Otherwise nothing changes and the answer is a 303 to
  `?edit=<id>&confirm=elements#item-<id>` (with `view=retired` for a retired kiln), so a
  reload never re-posts. A `Conflict` with `confirm=1` shows the row at the confirm again,
  under the new version.
- **Tests that move with the markup.** `test_settings_sections_show_programs_and_counts`,
  `test_set_kiln_counts`, `test_clear_default_program` (the old `<summary>` text),
  `test_new_elements_confirm_then_reset`, `test_each_conflict`,
  `test_each_outcome_unknown_says_to_check` and `test_unknown_item_404` (new elements now
  posts `confirm=1`), `test_a_conflict_keeps_the_typed_program_open` and `cone_options`
  (radios, not `<option>`).
- **CSS left only for the old rows:** `summary`, `.list tr:has(+ .row-extra)` and
  `.list .row-extra`. `.form-row` and `.details` stay (other pages use them).

## Tests

In `tests/web/console/test_settings.py`:

- `test_kilns_table_shows_counts_and_their_date`, `test_kilns_without_counts_say_not_set`
- `test_firing_types_table_shows_the_program_or_none`
- `test_edit_opens_one_row[kilns|firing-types]`, `test_cancel_returns_to_read`
- `test_unknown_edit_is_ignored_and_not_echoed`: `?edit=<script>` and an ID from
  another list.
- `test_a_refused_counts_save_reopens_its_row_with_the_error`
- `test_a_refused_program_save_reopens_its_row_with_the_error`
- `test_new_elements_asks_first`: GET with `confirm=elements` shows the confirm;
  `POST /new-elements` without `confirm` changes nothing and shows it; with
  `confirm=1` it records, and the next suggested firing number is 1.
- `test_retire_from_the_edit_row`
- `test_program_uses_one_tap_choices_and_joined_units` (#47): the cone and speed
  radios with "—", the joined unit boxes, and no `<select>` in the program form. This
  replaces the tests that look for `<select>`/`<option>` on the program.
- `test_a_refused_program_marks_each_field`: each error's field carries
  `field-invalid` and its `aria-describedby`.
- `test_firing_record_markup_is_unchanged_after_moving_the_macros`: in
  `tests/web/console/test_loads.py`, the record form's radios and unit boxes keep their
  ids.
- `test_no_details_anywhere_in_the_console`: no file under `templates/console/`
  contains `<details`.

In `tests/web/test_style.py`:

- `test_summaries_and_action_links_are_at_least_44px`: renamed
  `test_action_links_are_at_least_44px`, with `summary` dropped since the rule is gone.

## Acceptance criteria

1. Kilns show "Since new elements" and "All time" as columns, with when they were set,
   or "Not set".
2. Firing types show their default program as a column, or "None".
3. One Edit per row opens that row's forms in place. Cancel and a successful Save
   return to read mode, and a refused save reopens its row with the error.
4. "New elements fitted…" always asks before restarting the firing number.
5. A firing type's default program is edited with the same one-tap choices and joined
   unit boxes as a load's firing record, and its errors land on each field (#47).
6. No `<details>` remains in the console's templates.

## Verification

- [x] `uv run ruff check . && uv run ruff format --check .`: clean.
- [x] `uv run mypy`: no issues in 234 source files.
- [x] `uv run pytest --cov`: 4224 passed, coverage 99.39%; the 3 `[awk]` cases of
      `tests/repo/test_offshore_guardrails.py` fail in this container and on
      `origin/main` too; the cause is not established (suspected session tooling) and
      this branch doesn't touch them. CI's PR check decides.
- [x] Locally on the fakes, with headless Chromium at 390, 768 and 1280px (no screenshot
      committed): both sections read, edit, the new-elements confirm and a refused save.
      No page is wider than the screen, and at 390px each table fits its card with Edit
      on screen ("In use" gives way below 48rem). At 320px the tables still scroll
      sideways inside their card (`.table-box`), as phase 5's do.
- [ ] After the merge, on stage:
  - set a test kiln's counts;
  - see them in the columns;
  - record new elements through the confirm;
  - set and clear a firing type's default program.

## Rollout

Nothing reaches AWS beyond the merge's deploy. Undo: a revert pull request.

## Admin actions

None beyond the README's note to staff after phases 3 and 5.

## Hand-off

- [x] The console has no `<details>`, and `test_no_details_anywhere_in_the_console`
      keeps it that way; `app.css` has no `summary` or `.row-extra` rule left.
- [x] A new section (the kiln schedule, #9; a glaze log) adds a `Section` value, a nav
      link and a template, and reuses `?edit=` and `.edit-panel`.
- [x] `console/_controls.html`: `choose(prefix, name, label, value, error, options,
      unset=…)` and `whole(prefix, name, label, value, error, low, high, unit, hint=…,
      autofocus=…)`, shared by `_record.html` (prefix `rec-`, its markup unchanged,
      `test_firing_record_markup_is_unchanged_after_moving_the_macros`) and the firing
      types' program form (prefix `prog-<item>-`).
- [x] `web/console/settings.py`: `EDIT_TABLES` (kilns, firing types, each with its table), `CONFIRM_ELEMENTS`;
      `_list_context(…, edit, confirm_elements)` decides the one open row (a refused or
      conflicted form's item first, else `?edit=` if it names an item listed in the view
      shown) and gives each row `editing`, `confirming`, `edit_href`, `confirm_href` and
      `cancel_href`; `_counts_row` gives `shown` (`since_elements`, `all_time`, `as_of`)
      instead of a summary. `record_new_elements` needs `confirm=1`; without it, a 303
      to the confirm (`_confirm_elements_href`), after a 404 for an unknown kiln.
- [x] Templates: `settings/_kilns_table.html`, `settings/_firing_types_table.html`, and
      `settings/_item_forms.html` (Retire, Bring back and Delete, imported `with
      context`), which `list.html` also uses for the other lists. No new top-level
      context key.
- [x] CSS: `.settings-section .list .num` (right, tabular figures), `.cell-note`,
      `.use-col` (hidden below 48rem), `.edit-row .edit-panel` (its margin only),
      `.edit-foot`, `.elements-confirm`, `.program-sheet`.
- Decided in the build: an edit row's panel holds Retire only for an active item; a
  retired one keeps Bring back and Delete on its read row. The program's "—" reads
  "not set" to a screen reader (the record's, "not recorded").
- Not done here: the stage check above (Verification) waits for the merge.
