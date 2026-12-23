---
phase_id: 2
title: The form asks, and the console shows it
epic: 1
implements: [77]
depends_on: [1]
domain: [web, docs]
estimated_size: L
---

# Phase 2: The form asks, and the console shows it

> **Status:** [~] In progress

## Required reading

- [README](README.md), [phase 1](phase-1-a-drop-off-can-be-a-test.md)'s hand-off, story
  #77.
- `web/fields.py`, `web/public.py` (`_refused`), `web/templates/form.html`,
  `partials/field.html`, `received.html`, `web/static/upload.js` (`showGlaze`).
- `tests/web/test_upload_script.py`, `tests/web/js/dom.mjs`, `upload.test.mjs`, and
  [decision 0009](../../docs/decisions/0009-the-upload-script-is-tested-with-nodes-own-test-runner.md).
- `web/templates/console/waiting.html`, `load.html`, `_waiting_tray.html`,
  `drop_off.html`, and `_member_row` in `web/console/loads.py`.

## Goal

Someone dropping off can tick "This is a test" and say what they are testing. Staff see
a "Test" tag beside the drop-off's ID in the places #77 names (the waiting list, the
search results, its load, and its page), and the note on its page and in its load.

## Files to create

- `src/asmbly_ceramics/web/templates/console/_test_tag.html` (one macro)

## Files to modify

- `src/asmbly_ceramics/web/fields.py` (`web/public.py` keeps every one of `FORM_FIELDS`'
  values already, and `web/local.py` lists none, so neither changes)
- `src/asmbly_ceramics/web/templates/form.html`, `received.html`
- `src/asmbly_ceramics/web/static/upload.js`, `app.css`
- `src/asmbly_ceramics/web/templates/console/`: `waiting.html`, `_waiting_tray.html`,
  `load.html`, `drop_off.html`
- The delete wording (below): `domain/dropoff.py`, `domain/counts.py`,
  `use_cases/delete_drop_off.py`, `web/console/dropoffs.py`, and a comment in
  `infra/app.yaml`
- `tests/web/`: `test_form.py`, `test_submit.py`, `test_upload_script.py`,
  `js/dom.mjs`, `js/upload.test.mjs`, `test_style.py`
- `tests/web/console/`: `test_waiting.py`, `test_loads.py`, `test_dropoffs.py`,
  `test_privacy.py`
- `docs/architecture.md`, `README.md`, `docs/decisions/0011-…`

## Implementation details

**The form** (`GET /`, `POST /drop-off`, public). After the glaze type and before the
photos:

- A checkbox, `name="test"`, `value="1"`, `id="test"`, unticked, in the `.choice` markup:
  "This is a test". Hint: "Tick this if you're trying something out, like a new glaze or
  clay. It covers every piece in this drop-off, so drop off test pieces separately."
- Then the note's `.field`, `id="test-note-field"`: a `<textarea name="test_note"
  id="test_note" maxlength="500" rows="3">` labelled "What are you testing? (optional)".
  Hint: "Staff keep this note, so leave out names and contact details." The `maxlength`
  comes from `TEST_NOTE_MAX`. A refusal shows in `.field-error` above the box, tied with
  `aria-describedby`, and the field counts in the summary as the others do.

`FORM_FIELDS` gains `test` and `test_note`. `submit_request` passes
`test = values["test"] == "1"` (anything else is not a test) and the note as typed. The
form comes back with the tick, the note, the other values and the kept photos when any
field is refused, as today; the typed note is only ever rendered autoescaped inside the
textarea. A browser counts a newline as one character for `maxlength` and posts CRLF;
the domain counts after CRLF becomes LF, so the two agree.

**`upload.js`:** `showTest()`, modelled on `showGlaze()`: unticked hides the note's field
and disables its textarea (a disabled control isn't posted); ticked shows and enables it.
It runs on `change` and on `pageshow`, which follows every load, so a page restored by the
Back button agrees with its box. At load the field is only hidden: Chrome doesn't restore
the text of a box that is already disabled (seen in Chromium). The typed text stays in the page if the person ticks again. Without
the script the box is always shown, and the server drops an unticked note. No other
listener changes.

**The ID page:** a "Test" / "Yes" row when `view.test`, never the note.

**The console.** `_test_tag.html`: `test_tag(drop_off)` renders
`<span class="tag tag-test">Test</span>` when `drop_off.test`, else nothing. Put it beside
the ID, inside the ID's own cell, so no column, grid area or cell count changes, in:

| Where | Also the note |
| --- | --- |
| `waiting.html`: the waiting list and the search results | no |
| `_waiting_tray.html`: a load's waiting list | no |
| `load.html`: the found drop-off's rows, and "In this load" | "In this load": yes |
| `drop_off.html`: the heading | in the Test section |

- The word carries the meaning, not only the colour. `.tag-test` uses existing tokens
  only (`test_style.py` refuses a literal). Its first class is new, so the public form's
  look can't change.
- **A load's contents:** the note under the member's name or ID, class `note-text`
  (`pre-line`, breaks anywhere), autoescaped, no link made from it. Shown for loading,
  firing and fired loads, closed members included ("Closed" in place of the name).
- **The drop-off page:** `<section class="panel" id="test">` with "Test: Yes" or "No", and
  "What is being tested" with the text, or "No note". Shown in every state; phase 3 puts
  Edit here. A deleted drop-off shows the tick and no note.
- The macro renders nothing at all, not even a space, for a drop-off that isn't a test.
- `.tag-test` goes in the console's part of `app.css`. The public form has no textarea
  yet, so its look goes with the text inputs' rules, above the console's part.
- A deleted drop-off's Test section has no "What is being tested" row at all: "No note"
  would say something about a note that was deleted.
- The tag wraps with the row on a phone: at 390px no page is wider than the screen.

**The delete wording** (from phase 1's review): the drop-off's delete panel says "Only
for a drop-off made by mistake or as a test", which would now tell staff to delete real
test pieces. It says "made by mistake, or only to try the form", and that a test's note
is deleted too. The same words go wherever they recur in code comments and
`docs/architecture.md`. A load's delete panel ("or for a test") has the same trap beside
a test firing's tag, and gets the same fix. Decision 0006's text is a record of its day
and stays.

**Docs:** `docs/architecture.md` (the form's question, the tag), `README.md` (stories
table: #77). Decision 0011 stays proposed; it says what is built and tested, what only
stage will show, and, beside names, the written forms the shape check misses: a 3-3-4
number split by commas, a 7-digit local number, a grouped international number with no
leading `+`, and an email address with spaces around the `@`. The shared check isn't
tightened (firing notes use it too); staff remove such text with #78's edit.

## Tests

Form and ID page:

- `test_the_form_asks_whether_it_is_a_test`: unticked, both hints, `maxlength` equal to
  `TEST_NOTE_MAX`.
- `test_a_test_drop_off_is_stored_with_its_note`;
  `test_an_unticked_drop_off_stores_no_note` (a note posted anyway);
  `test_another_value_of_the_box_is_not_a_test`.
- `test_a_refused_note_keeps_everything[too_long|personal|plain]`: 400, the message beside
  the box, the tick, every typed value and the kept photos on the page, nothing stored;
  the same token then submits.
- `test_the_note_is_shown_escaped`: markup in the note, on the refused form and in the
  console.
- `test_the_id_page_says_test_yes`, and never the note; absent when not a test.
- A 500-character note of 4-byte characters fits the body limit.

Upload script (Node): unticked at load hides and disables the box; ticking shows it;
unticking hides it and keeps the text; `pageshow` re-applies it. Raise `NODE_TESTS` by the
number added, and give `dom.mjs` the new elements.

Console:

- `test_a_test_drop_off_is_tagged[waiting|search|tray|found|load|page]`, and an ordinary
  one has no tag.
- `test_a_load_shows_what_is_being_tested`, for loading, fired and closed.
- `test_a_closed_test_drop_off_keeps_its_tag_and_note`;
  `test_a_deleted_one_shows_no_note`.
- `test_privacy.py`: the note is on no public page, in no address, redirect or log line.
- `test_delete_does_not_tell_staff_to_delete_test_pieces`: the drop-off's panel and the
  load's, and that the note goes too.
- `test_a_test_drop_off_goes_in_any_load`, whose "test firing" stays as it was.

## Acceptance criteria

1. The form shows the box unticked; ticking shows the optional note.
2. A refused note shows its message beside the box, saves nothing and keeps every typed
   value and photo.
3. The ID page shows "Test: Yes" for a test, never the note.
4. The "Test" tag is in the waiting list, the search results, a load's waiting list and
   contents, and the drop-off's page; the note is on the last two.
5. Both stay after the close.

## Verification

- [ ] `uv run ruff check . && uv run ruff format --check .`, `uv run mypy` and
      `uv run pytest --cov` pass (Node 20 or later is there for the upload script's
      tests).
- [ ] Autoescaping on, no `|safe` or `Markup` near the note.
- [ ] The page's `maxlength` is the domain's limit.
- [ ] No public page, address, query string or error page holds the note; no route logs
      a body; the response headers are unchanged.
- [ ] Locally (`web/local.py`) at 390px and 1280px: tick, untick, a refused note with a
      photo picked, the Back button.
- [ ] After the merge, on stage, on a phone, with made-up details: a test with a note; the
      ID page and the email say "Test: Yes" without the note; the tag and note show in
      the console. Then delete the drop-off and see the note go.

## Rollout

The merge's deploy. Undo: a revert pull request.

## Admin actions

Ceramics staff are told before the merge (the README's Admin actions).

## Hand-off

- [x] `drop_off.html`'s `#test` section, in every state, for phase 3's Edit. A deleted
      drop-off's shows the tick only.
- [x] `_test_tag.html`'s `test_tag(drop_off)`: a leading space and the tag, or nothing.
- [x] The form's note markup and hints (`form.html`, `#test` and `#test_note`), to match in
      phase 3. In the console, `.field textarea` and `.panel textarea` style the box alike.
- [x] In tests: `console.drop_off(test=, test_note=)` and `TEST_TAG` in
      `tests/web/console/conftest.py`; `section_of_test` in `test_dropoffs.py`.
- Decision 0011's last section says #78's edit isn't built: phase 3 corrects it.
- The phase stays in progress until the pull request is merged and the maintainer has
  seen the stage check in Verification.
