# Phase 3: The load's status steps, timeline and edit-in-place

> **Status:** [x] Complete — 2026-12-11 on branch feat/console-ui-rework. Static headless
> render done (below); **after the merge:** the stage check under Verification, done by a
> person on stage and prod. The maintainer decided (2026-12-12) to merge and check after:
> stage is reached only by the merge, and prod follows it with no pause.

## Required reading

- [README](README.md), "Overview" (load status A, "read, then Edit").
- [Phase 2](phase-2-colour-roles.md): the action and state tokens.
- The design canvas's "Steps-A (chosen)" artboard
  (https://claude.ai/artifact/Jo23jYGs7qHJ4dQZj11YiJ). It shows the three states, the
  next step as the button, and the Timeline card with an Edit per line.
- `src/asmbly_ceramics/web/templates/console/_steps.html`, `load.html`, `_record.html`,
  `_notes.html`.
- `src/asmbly_ceramics/web/console/loads.py`:
  - `_CURRENT_STEP`, `_STEP_PROMPTS`, `_STEP_WHO_PROMPTS`, `_step_rows`;
  - `_record_context` (`behind_edit`, `open`), `_load_page`, `load_page`, `load_page_for`;
  - `start_firing`, `mark_fired` (the confirm), `correct_step_time`, `change_step_by`,
    `change_load`, `save_record`.
- `src/asmbly_ceramics/web/console/note_views.py`: `section_context` (`add_open`).
- `src/asmbly_ceramics/use_cases/loads.py`: `StepView` (`reached`, `by`, `at`,
  `can_correct`, `can_change_by`) and `LoadView.can_start_firing`.
- `tests/web/console/test_loads.py`, around lines 1270 to 1940 (the firing record, the
  steps' Correct time and Change who), `test_notes.py` around 150 to 165, and
  `tests/web/test_style.py`'s `test_summaries_and_action_links_are_at_least_44px`.

## Goal

A load's page shows its status as three steps that only say where it stands. The next
step is itself the action:

- **Loading:** "2 Start firing ›", a POST button.
- **Firing:** "3 Mark fired ›". It opens the existing "Mark L-n fired?" confirm, so a
  single tap still can't email everyone.

Who did each step and when moves to a **Timeline** card under the steps, one line per
reached step. Each line's Edit swaps it for its time and who forms.

The other drop-downs on the load page become "read, then Edit", server-side through
`?edit=`:

- "Change kiln, firing or date" becomes a details line with an Edit.
- "Edit firing record" becomes an Edit link.
- "Add a note" becomes a link while notes exist.
- History becomes a plain section.

No `<details>` is left on a load's page, and nothing needs JavaScript.

## Files to create

- `src/asmbly_ceramics/web/templates/console/_timeline.html`: the Timeline card.
- `src/asmbly_ceramics/web/templates/console/_load_details.html`: the kiln, firing type,
  date and test line, and its edit form (moved from `load.html`).

## Files to modify

- `src/asmbly_ceramics/web/templates/console/_steps.html`: status only, with the next
  step as the action.
- `src/asmbly_ceramics/web/templates/console/load.html`:
  - drop the separate Start firing and Mark fired block, and the "Change kiln, firing
    or date" `<details>`;
  - include `_timeline.html` and `_load_details.html`;
  - make History a plain section.
- `src/asmbly_ceramics/web/templates/console/_record.html`: Edit link and Cancel in
  place of `<details class="record-edit">`.
- `src/asmbly_ceramics/web/templates/console/_notes.html`: "Add a note" link and Cancel
  in place of `<details>`.
- `src/asmbly_ceramics/web/console/loads.py`:
  - `LoadEdit` and `_edit_param`;
  - `_load_page(..., edit=)`;
  - `_step_rows` gains `state` (done, current, next, later) and `editing`;
  - `_record_context` gains `editing`.
- `src/asmbly_ceramics/web/console/note_views.py`: `section_context` takes `editing`.
- `src/asmbly_ceramics/web/static/app.css`:
  - the steps' four looks, the Timeline, and the read lines;
  - remove `.steps-who`, `.step-who`, `.step-icon`, `.step-when`, `.step-correct`,
    `details.panel`, `.record-edit` and `.steps li[aria-current="step"]
    .step-correct summary`;
  - `summary` stays for the settings page until phase 6.
- `tests/web/console/test_loads.py`, `tests/web/console/test_notes.py`,
  `tests/web/test_style.py`: below.

## Implementation details

### web

**Who may reach it:** the load page, as today: `require_staff` for GET and
`require_staff_post` (session and CSRF) for every POST. No route is added or removed.

**`?edit=` (GET `/console/loads/{id}`).**

```python
class LoadEdit(StrEnum):
    DETAILS = "details"
    RECORD = "record"
    NOTE = "note"
    STEP_STARTED = "step-started"
    STEP_FIRING = "step-firing"
    STEP_FIRED = "step-fired"


def _edit_param(raw: str | None, view: LoadView) -> LoadEdit | None:
    """The part of the page shown as its form. An unknown value, or one this load can't
    be edited by now (details once firing, a step not reached or that can't be corrected,
    the record while it is not behind Edit), is ignored: the page shows as it is."""
```

- The value is never echoed. Only the enum's own value reaches the template.
- One part is in edit at a time.
- Each Edit is a link `?edit=<value>#<anchor>`. Each Cancel is a link to the page with
  no query, same anchor.
- A Save posts to the existing route. Success redirects through `_done` as today, so
  the page comes back in read mode. A refusal re-renders with that part's form open:
  the refused `StepForm`, `RecordForm` or `NoteForm` already says which part.
- The first field of an opened form gets `autofocus`, unless the page carries a
  `problem`.

**Steps (`_steps.html`).** An `<ol class="steps" aria-label="Status">` of three items.
`_step_rows` gives each a `state`:

| Load status | 1 Loading | 2 Firing | 3 Fired |
| --- | --- | --- | --- |
| loading | current | next | later |
| firing | done | current | next |
| fired | done | done | current |

- **Done:** `class="step-done"`, "✓ 1 Loading". The tick is a CSS `::before` from a
  token `--glyph-done: "✓"`, with a visually hidden "done" for screen readers.
- **Current:** `aria-current="step"`, as today.
- **Next:** `class="step-next"`. The item holds one form with one full-width button
  inside it:
  - **Loading:** POST `/console/loads/{id}/start-firing` with `csrf` and `version`,
    text "2 Start firing ›". While `view.can_start_firing` is false, the button is
    `disabled aria-describedby="start-hint"` and the hint "Add a drop-off first." sits
    under the list. A test load can start empty, as `can_start_firing` already says.
  - **Firing:** POST `/console/loads/{id}/fire` without `confirm`, text "3 Mark fired ›".
    The existing confirm panel follows. While the load has drop-offs, the "Heads up:
    this emails n people “Ready for pickup”. You'll be asked to confirm first." hint
    moves under the list (`fire-hint`).
- **Later:** `class="step-later"`, dashed edge, muted.
- On a deleted load (only reached by its notice) no step is next.

The `›` is in a `<span aria-hidden="true">`, so the button reads "Start firing".

**Timeline (`_timeline.html`).** `<section class="panel" id="timeline"
aria-labelledby="timeline-title">` with `<h3>Timeline</h3>`, then
`<ul class="timeline">` with one `<li>` per **reached** step:

- **Read:** "Loading · alice · Thu Dec 10, 2:10 PM", then Edit.
  - "not recorded" stands in for a pre-#42 load's missing who or time.
  - Edit, `?edit=step-<step>#timeline`, appears when `step.can_correct` or
    `step.can_change_by`, with visually hidden text "Edit when and who for Loading".
- **Edit** (`editing` or a refused form for that step): the line becomes a small panel
  with two forms side by side (stacked on a phone), plus a Cancel link:
  - **When:** the existing time form, POST `.../steps/{step}/time`: `datetime-local`,
    "Austin time", and the fired hint "Changes the load's time only. Its drop-offs
    keep theirs." Button "Save time". Shown only when `can_correct`.
  - **Who:** the existing who form, POST `.../steps/{step}/by`: the staff `<select>` and
    its hint. Button "Save who". Shown only when `can_change_by`.
- Two Saves, not one, is deliberate. The two existing routes and use cases each commit
  one change with the load's version. One combined Save would need a new use case to
  commit both atomically, or a second commit that could fail after the first. Kept out
  of scope.

The ids `step-<step>-at`, `step-<step>-by`, `-error` and `-hint` stay as they are, so
the error and `aria-describedby` wiring carries over unchanged.

**Details (`_load_details.html`).** `<section class="panel" id="details">`:

- **Read:** `<dl class="read-line">` with Kiln, Firing type, Date, and "Test" when it
  is one. While loading, an Edit link `?edit=details#details`.
- **Edit:** the existing form from `load.html` unchanged (POST `.../edit`), with "Save
  changes" and a Cancel link.
- Once firing or fired, read only, as today (the form was loading-only).
- `change_load`'s refusals re-render with the form open: `_load_page` gets
  `edit=LoadEdit.DETAILS` from the refusal path.

**Firing record (`_record.html`).**

- When `record.behind_edit` and not editing: the readout, then an Edit link
  `?edit=record#record`, styled `button button-quiet`, text "Edit firing record".
- When editing or `record.open` (a refused save): the form, then a Cancel link beside
  Save.
- While loading or firing: the form shows directly, as today.

**Notes (`_notes.html`).** When `notes.add_open` (no notes yet, or a refused save) or
editing is `note`, the add form shows with Save note, plus a Cancel link when notes
exist. Otherwise an "Add a note" link (`button button-quiet`, `?edit=note#notes`).

**History.** `<section class="panel" id="history" aria-labelledby="history-title">`
with `<h3 id="history-title">History · n</h3>` and the list, never folded.

**CSS** (console section; every selector starts at a console-only class):

- `.steps li`: pill, `--line-soft` edge, `--muted` text.
- `.steps .step-done`: `--accent-strong` edge and text, `::before` `var(--glyph-done)`.
- `.steps li[aria-current="step"]`: unchanged (pink fill).
- `.steps .step-next`: no padding. Its button fills the pill, purple (phase 2's
  `.console button`), at least `--tap-target` high. The disabled button is muted.
- `.steps .step-later`: `border-style: dashed`.
- `.timeline li`: one flex row, wrapping, `--line-soft` rule between lines.
- `.timeline .edit-panel`: `--notice-bg` background, `--accent-strong` left edge.
- `.read-line`: a flex row of `dt: dd` pairs, like `.readout-line`.
- Cancel links reuse `.cancel` (44px).

On a phone, the steps wrap to one per line, and each timeline line wraps "Edit" below
its text.

## Tests

**`tests/web/console/test_loads.py`.** Replace the `<details>` assertions; keep each
test's intent.

- `test_steps_show_status_and_the_next_step_is_the_action[loading|firing|fired]`:
  - loading: one `aria-current` on Loading, and a start-firing form inside `step-next`
    with the button "2 Start firing";
  - firing: `step-done` on Loading, current Firing, and a `/fire` form without
    `confirm` in `step-next`;
  - fired: no form inside `.steps`.
- `test_an_empty_load_shows_start_firing_disabled_with_a_hint`
- `test_an_empty_test_load_can_start_firing`
- `test_mark_fired_from_the_step_still_asks_first`: POST `/fire` without confirm shows
  "Mark L-n fired?", and nothing is emailed.
- `test_the_timeline_has_a_line_per_reached_step`: replaces the three
  `count("Correct time")` tests, counting `<li` in `.timeline`.
- `test_edit_opens_one_timeline_line[step-started|step-firing|step-fired]`: the time
  and who forms of that step only, and a Cancel link.
- `test_a_pre_42_firing_step_has_no_time_form`: the who form only.
- `test_a_refused_step_time_reopens_its_line` and
  `test_a_refused_step_who_reopens_its_line`: replace the `step-correct" open`
  assertions.
- `test_an_unknown_or_unavailable_edit_is_ignored`:
  - `?edit=<script>`, `?edit=details` on a firing load, and `?edit=step-fired` while
    loading each answer 200 in read mode;
  - the raw value is never on the page.
- `test_details_read_then_edit`:
  - read mode shows kiln, firing type and date;
  - `?edit=details` shows the form and Cancel;
  - a refused change shows the form again.
- `test_details_have_no_edit_once_firing`
- `test_firing_record_edit_link_and_cancel`: replaces lines 1309 to 1310, 1330, 1351
  and 1389. The readout helper at 1278 ends at the Edit link.
- `test_history_is_a_plain_section`
- `test_no_details_element_on_a_load_page[loading|firing|fired]`

**`tests/web/console/test_notes.py`**

- `test_add_a_note_is_a_link_once_notes_exist`, `test_no_notes_shows_the_form`,
  `test_a_refused_note_keeps_its_form_open`: replace lines 154 to 161.

**`tests/web/test_style.py`**

- `test_summaries_and_action_links_are_at_least_44px`: drop the `load.html` assertion,
  and keep `summary` and `.actions a` for settings.
- `test_console_actions_are_purple_and_state_is_pink`: add `.steps .step-done` (state)
  and `.steps .step-next` (action through `.console button`).
- New contrast pair `("accent-strong", "surface", 4.5)`, for the done step's text.

## Acceptance criteria

1. While loading, step 2 is the "Start firing" button. It is disabled with "Add a
   drop-off first" on an empty load that isn't a test.
2. While firing, step 3 is the "Mark fired" button, and it still asks before emailing.
3. Done steps carry a tick, the current step is pink, later steps are dashed, and
   buttons are purple. There is no legend.
4. The Timeline lists who did each reached step and when. Edit swaps one line for its
   time and who forms; Cancel and a successful Save return to read mode.
5. Kiln, firing type and date read as text, with Edit while loading. The firing record
   and "Add a note" work the same way.
6. No `<details>` remains on a load's page. Every refusal shows its form open with the
   error, as before.
7. An `?edit=` value outside the known set, or not editable now, shows the page in read
   mode and is never echoed.

## Verification

- [x] `uv run ruff check . && uv run ruff format --check .`: clean (2026-12-11).
- [x] `uv run mypy`: no issues in 234 source files.
- [x] `uv run pytest --cov`: 4100 passed, coverage 99.36% (floor 90%); the 3 `[awk]`
      cases of `tests/repo/test_offshore_guardrails.py` fail in this
      container and on `origin/main` too; the cause is not established (suspected
      session tooling) and this branch doesn't touch them. CI's PR check decides.
- [x] Static headless render (2026-12-11): the load page rendered by the app on the
      in-memory fakes, saved as HTML with `app.css`, opened in headless Chromium at
      390 px. Seen: loading (empty: "2 Start firing" disabled with its hint; with a
      drop-off: enabled), firing ("3 Mark fired" with the heads-up), fired (two done
      steps with a tick, "3 Fired" pink); "Delete load?" and "Mark fired?" show the next
      step as dashed text, no hint and only the confirm's own `/fire` form; each `?edit=`
      view opened by its Edit link's address (fragment included) has the focus on its
      first field (`edit-kiln`, `step-started-at`, `step-fired-at`, `rec-percent_full`,
      `note-text`); a refused details change keeps what was typed and focuses the field
      with its message. No screenshots are committed.
- [ ] **After the merge, on stage and prod** (decided 2026-12-12): phone and desktop screenshots of a load loading, firing and fired, and of each
      `?edit=` view; keyboard: Tab reaches the next step's button, and Edit then Cancel
      returns focus to the page. Not runnable locally as things stand
      (`.claude/skills/` has no `run` skill, and `web/local.py` serves only the drop-off
      form), so this is done after the merge on stage and prod: no stage check can gate
      the merge, since prod follows stage with no pause.
- [ ] After the merge, on stage, with a test load:
  - start it from step 2;
  - correct the firing time from the Timeline;
  - change who started it;
  - mark it fired from step 3, which asks first; a test load with no drop-offs sends
    nothing;
  - edit its firing record.

## Rollout

Nothing reaches AWS beyond the merge's deploy. Staff see the new load page at once.
Undo: a revert pull request.

## Admin actions

- When this merges, the maintainer adds to the design system's StatusSteps card that
  the next step may be the action (README).
- After it reaches prod: tell ceramics staff that "Correct time" and "Change who" moved
  to the Timeline (README, with phase 5).

## Hand-off

- [x] `LoadEdit`, `_edit_param` and `_load_page(..., edit=)` in `web/console/loads.py`.
      `_editable(edit, view)` says what a load allows now (details while loading, the
      record while `_behind_edit`, a note always, a step once reached and correctable or
      re-assignable); `_load_page` drops an `edit` it doesn't allow, and any `edit` when
      a refused form (`record`, `step_form`, `note_form`) opens its own part. `_refused`
      and `_conflicted` take `edit=` (only `change_load` passes `LoadEdit.DETAILS`).
      Phase 4 adds nothing to them; phase 5's settings follow the same pattern with
      their own enum.
- [x] `_steps.html` (the `<ol class="steps">` and the `start-hint` / `fire-hint` under
      it), `_timeline.html` (`<section id="timeline">`) and `_load_details.html`
      (`<section id="details">`) are includes phase 4 can place in its two-column
      layout. `load.html` includes them in that order after the confirm panels.
- [x] `_step_rows` gives each step `state` (`StepView.state`, a `StepState` the use case
      derives from the domain's `current_step`), `edit` (its `LoadEdit` value),
      `edit_field` (the id its Edit link's fragment names) and `editing`.
- [x] `LoadView.can_change_details` (the domain's `can_change_details`) says whether the
      details can change; `_editable` and `_load_details.html` both read it.
- [x] Every Edit link's fragment is the id of the field it opens, because a browser
      skips `autofocus` when the address has a fragment and focuses the element it names
      instead. Edit and Cancel links keep `?all=1`. The templates compare `edit` with
      `edits.<part>` (the `LoadEdit` values), never a string literal.
- [x] A refused details change (`DetailsForm`) reopens the form with what was typed and
      the message by its field (`edit-<field>-error`); a conflict says so above with the
      load as it is now; on a load no longer loading the message is above and no form.
- [x] The page context carries `edit` (the enum value or None), `focus_edit` (an opened
      part's first field takes `autofocus` when there is no `problem`) and `focus_add`
      (the add field takes it only when nothing else is open or refused). A page has at
      most one `autofocus`; tests count it.
- [x] `note_fields(f, prefix, focus=false)` in `_note_macros.html` puts `autofocus` on the
      text box when asked and the form has no problem.
- [x] `.read-line`, `.read-edit`, `.edit-panel` (under `.timeline`), `.edit-forms` and the
      Cancel link (`.cancel`) are reusable by settings. `--glyph-done` is a token.
- `summary` stays in `app.css` for the settings page until phase 6;
  `test_summaries_and_action_links_are_at_least_44px` now checks settings.html for it.
- Not changed here: `DONE["firing"]` still says "Nothing can be added or removed now."
  Phase 1 made a firing load take a missed drop-off; phase 4, which offers that add,
  should reword it.
- Not done here: the phone and desktop screenshots and the keyboard check on a served
  console (Verification). There is still no local way to serve the console, so they are
  done after the merge on stage and prod, as in phase 2.
- Known, by design: an Edit link is a page load, so anything typed in the open firing
  record form, or ticked in the waiting list, is lost when following it. For the
  pull request's Risk section.
- A refused date typed in a shape `<input type="date">` can't show (`13/11`) is kept in
  the value, but the browser's date field shows it empty; the message by the field says
  what to type.
