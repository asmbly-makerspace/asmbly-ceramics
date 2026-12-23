---
phase_id: 3
title: Staff correct the test tick and note
epic: 1
implements: [78]
depends_on: [2]
domain: [app, web, docs]
estimated_size: L
---

# Phase 3: Staff correct the test tick and note

> **Status:** [ ] Pending

## Required reading

- [README](README.md), the hand-offs of phases [1](phase-1-a-drop-off-can-be-a-test.md)
  and [2](phase-2-the-form-asks-and-the-console-shows.md), story #78.
- `use_cases/reject.py` (a versioned change to one drop-off), `use_cases/log.py`,
  `use_cases/close.py` (what a `Conflict` does there), `ports/records.py` (`Update`,
  `Conflict`, `CommitOutcomeUnknown`).
- `web/console/dropoffs.py` (`_drop_off_page`, `DONE`, `agrees`, `undo`,
  `MAYBE_SAVED`), `templates/console/drop_off.html`, and how `web/console/loads.py`
  handles `?edit=`.

## Goal

On a drop-off's page staff press Edit in the Test section, change the tick or the note,
and Save. It works in every state but deleted, changes nothing else, sends no email, and
shows who changed it last.

## Files to create

- `src/asmbly_ceramics/use_cases/correct_drop_off.py`
- `tests/use_cases/test_correct_drop_off.py`

## Files to modify

- `src/asmbly_ceramics/domain/dropoff.py`, `domain/errors.py`
- `src/asmbly_ceramics/adapters/aws/keys.py`
- `src/asmbly_ceramics/composition.py`, `web/console/services.py`,
  `web/console/__init__.py`, `web/console/dropoffs.py`, `web/local.py` if it wires the
  console
- `src/asmbly_ceramics/web/templates/console/drop_off.html`, `web/static/app.css` (only
  if a rule is missing)
- `tests/domain/test_dropoff.py`, `tests/adapters/aws/test_keys.py`,
  `tests/use_cases/conftest.py`, `tests/use_cases/test_close.py`,
  `tests/use_cases/test_no_personal_details_logged.py`, `tests/test_composition.py`,
  `tests/web/console/conftest.py`, `test_dropoffs.py`, `test_auth.py`, `test_privacy.py`
- `docs/architecture.md`, `README.md`

## Implementation details

**Domain (`dropoff.py`).** `DropOff` gains `test_changed_by: str | None = None` and
`test_changed_at: datetime | None = None`.

```python
def can_change_test(drop_off: DropOff) -> bool:
    """Every state but deleted (#78), a fired load's drop-offs and closed ones included."""


def change_test(drop_off: DropOff, *, test: bool, note: str, by: str, at: datetime) -> DropOff:
    """The tick and the note replaced, stamped with who and when. Nothing else changes.
    The replaced note is kept nowhere. The same drop-off back when neither changes."""
```

- `DropOffNotEditable(id)` when deleted: "AC-12 was deleted: it can't be changed now."
- The note goes through phase 1's `checked_test_note`; a refusal is
  `InvalidDetails({"test_note": key})`, and nothing changes. Unticking drops the note
  unchecked.
- `at` is aware and `by` is not empty, as in `reject`.
- This is the one thing that may change on a fired load's drop-off. The docstring says
  so, and `docs/architecture.md`'s rule about fired loads gains the exception.

**Storage:** `test_changed_by` and `test_changed_at` (ISO, as the other times), left out
when `None`.

**Use case.** `CorrectDropOff(records, clock)`, called with
`CorrectRequest(drop_off_id, test, test_note (repr=False), version, staff)`:

1. Read the drop-off; `NotFound` when there is none.
2. `Conflict` when its version isn't the one the page was drawn from, as `RejectDropOff`
   does.
3. `change_test`. The same object back means no commit, no stamp and no log line.
4. Commit one `Update(drop_off)`. No email is queued, read or changed, no load is
   touched, and no history line is written.
5. Log `drop_off_corrected` with `drop_off_id`, `user` and `outcome` `test` or `not_test`.
   Never the note, nor that it held anything.

**Beside other writers.** The mailer writes only email items, so an edit can't disturb a
send. A load's changes, a rejection and the close write the drop-off under its version, so
one of the two gets `Conflict`. If the close loses, it logs `close_failed` for that
drop-off and the next daily run closes it, as for any racing change today. That is
accepted; a test pins it.

**Page.** `GET /console/drop-offs/{id}?edit=test` shows the Test section as a form
(`.edit-panel`); any other `edit` value is ignored and never echoed, and a deleted
drop-off never opens it. Read mode has an Edit link unless deleted. The form:

- the checkbox and textarea of the public form (same limit), with the current values;
- when the drop-off has a note now, the hint "Unticking this deletes the note when you
  save";
- hidden `version` and `csrf`; Save, and Cancel (a link to the page). No JavaScript, no
  `<details>`.

Read mode shows "Changed by <username>, <date and year>" when stamped.

`POST /console/drop-offs/{id}/test`, behind `require_staff_post`:

| Outcome | Answer |
| --- | --- |
| Saved, or nothing to change | 303 to `/console/drop-offs/{id}?done=test-saved#test`; notice "{id}'s test details are saved. No one was emailed." |
| `InvalidDetails` | 400, the form open, what was typed kept, the message beside the note, the version the page was drawn from |
| `Conflict` | 409, "{id} changed while you were looking. Check it and try again."; the values stored now as text, the form open with what was typed, and the current version |
| `DropOffNotEditable` | 400, the page as it is now, with the message |
| `NotFound` | the console's 404 |
| `CommitOutcomeUnknown` | 503, `MAYBE_SAVED` |
| Not signed in / not in `ceramics` | sign-in / "not allowed", by `require_staff_post` |

`Panel`'s pattern holds the typed note: `repr=False`, only in the POST body and the
response's textarea. Add the route to `test_auth.py`'s `POSTS`.

**Docs:** `docs/architecture.md` (the correction, and the fired-load exception),
`README.md` (stories table: #78).

## Tests

- Domain: each state but deleted takes a change and only the four fields differ (compare
  with `replace`); deleted refuses; unticking clears the note; each refusal key; no change
  returns the same object; changing only the note stamps; the old text is in no field.
- `test_keys.py`: the stamps round trip; an item without them reads `None`.
- Use case: saves and logs; `NotFound`; an old version stores nothing; unchanged commits
  nothing; the load, its history and the emails are the same before and after, for a
  fired load; a pending received email still sends after an edit; the note is in no log
  line.
- `test_close.py`: `test_an_edit_during_the_close_leaves_it_for_the_next_run`, and an
  edited closed drop-off isn't closed twice or its photos looked for again.
- Console: Edit shows and Cancel returns; saving in each state; a refused note keeps what
  was typed; the unticking hint only when there is a note; who and when; the conflict
  shows both and a second Save works; deleted has no Edit and refuses a POST; unknown
  `?edit=` ignored; `done=test-saved` never quotes the note; markup escaped; a missing
  CSRF token, no session and another group are refused.
- `test_no_details_anywhere_in_the_console` still passes.

## Acceptance criteria

1. Staff change the tick and the note in every state but deleted, and the new values show
   everywhere the old ones did.
2. Nothing else on the drop-off, its load or its emails changes, and no email is sent.
3. A refused note says why and keeps what was typed.
4. Unticking deletes the note, and the page says so before Save.
5. The page shows who last changed it and when; the replaced text is stored nowhere in
   the record.
6. A stale save is refused and overwrites nothing.

## Verification

- [ ] `uv run ruff check . && uv run ruff format --check .`, `uv run mypy` and
      `uv run pytest --cov` pass.
- [ ] The route checks the token, the group and the CSRF token (`test_auth.py`'s lists
      hold it).
- [ ] No log line, address, history line or error holds the note.
- [ ] Locally at 390px and 1280px: edit, cancel, a refused save, a conflict from two tabs.
- [ ] After the merge, on stage: correct a waiting drop-off and one in a fired load; no
      email arrives.

## Rollout

The merge's deploy. Undo: a revert pull request.

## Admin actions

None beyond the README's.

## Hand-off

- [ ] `change_test`, `can_change_test`, `CorrectDropOff`, `CorrectRequest`,
      `DropOffNotEditable`.
- [ ] `POST /console/drop-offs/{id}/test` and `?edit=test`.
