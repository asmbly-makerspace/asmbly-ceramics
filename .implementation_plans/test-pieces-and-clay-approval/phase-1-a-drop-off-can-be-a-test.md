---
phase_id: 1
title: A drop-off can be a test, with a note
epic: 1
implements: [77]
depends_on: []
domain: [app, docs]
estimated_size: L
---

# Phase 1: A drop-off can be a test, with a note

> **Status:** [~] In progress

## Required reading

- [README](README.md), story #77, and
  [decision 0011](../../docs/decisions/0011-a-test-drop-offs-note-is-kept-past-the-close.md).
- `src/asmbly_ceramics/domain/notes.py` (`_check_text` and its helpers),
  `domain/dropoff.py`, `domain/closing.py`, `domain/limits.py`.
- `adapters/aws/keys.py`: `_drop_off`, `_to_drop_off`, the submission's item and reader,
  and how a load's `test` is stored and read.
- `use_cases/submit.py`, `use_cases/received.py`, `ports/records.py` (`Submission`),
  `mail/compose.py`, `mail/templates/received.html` and `received.txt`.

## Goal

A drop-off can be stored as a test with an optional note, checked in the domain, kept by
the close and cleared by a delete, and the received email says "Test: Yes". The form
doesn't ask yet, so nothing changes for people until phase 2.

## Files to create

- `src/asmbly_ceramics/domain/plain_text.py`
- `tests/domain/test_plain_text.py`

## Files to modify

- `src/asmbly_ceramics/domain/`: `notes.py`, `dropoff.py`, `limits.py`
- `src/asmbly_ceramics/ports/records.py`, `use_cases/submit.py`, `use_cases/received.py`
- `src/asmbly_ceramics/adapters/aws/keys.py`
- `src/asmbly_ceramics/web/fields.py` (the three new keys' messages only, so
  `test_the_domain_raises_only_keys_the_page_knows` holds)
- `src/asmbly_ceramics/mail/templates/received.html`, `received.txt`
- `tests/domain/builders.py`, `test_dropoff.py`, `test_closing.py`,
  `test_load.py`, `test_counts.py`;
  `tests/adapters/aws/test_keys.py`, `tests/adapters/contract/test_records.py`;
  `tests/use_cases/test_submit.py`, `test_received.py`, `test_delete_drop_off.py`,
  `test_close.py`, `test_no_personal_details_logged.py`; `tests/mail/test_compose.py`;
  `tests/web/test_submit.py` (the key list)
- `docs/architecture.md`, `CLAUDE.md`

## Implementation details

**`domain/plain_text.py`** imports only `domain/limits.py`. Move, don't copy, everything
`_check_text` uses out of `notes.py` (`_SEP`, `_CLOCK_TIME`, `_PHONE_SHAPES`, `_MINUS`,
`_plain`, `_holds_email_address`, `_holds_phone_number`, `_for_phone_check` and the rest)
with its comments:

```python
class TextRefusal(StrEnum):
    EMPTY = "empty"
    PLAIN = "plain"  # a control character other than newline or tab
    TOO_LONG = "too_long"
    PERSONAL = "personal"  # shaped like an email address or a phone number


def check_plain_text(text: str, limit: int) -> tuple[str, TextRefusal | None]:
    """The cleaned text, and why it is refused, if it is. Never quotes the text."""
```

The order of the checks and every result stay as they are. `notes.py` keeps
`check_note_text`, its docstring and its four `TEXT_*` messages, and maps a refusal to
its message. `tests/domain/test_notes.py` must pass **unchanged**: that is the proof that
the move changed nothing.

**`domain/limits.py`:** `TEST_NOTE_MAX = 500`, counted after cleaning, as notes are.

**`domain/dropoff.py`:**

- `DropOffDetails` and `DropOff` gain `test: bool = False` and
  `test_note: str | None = field(default=None, repr=False)`.
- `DropOffDetails.create` gains `test: bool = False, test_note: str = ""`. With `test`
  false the note is dropped and not checked. With it true: empty after cleaning gives
  `None` (the note is optional); otherwise the refusals become the keys
  `test_note.plain`, `test_note.too_long` and `test_note.personal` under
  `errors["test_note"]`, together with every other field's error.
- Put that check in one function, `checked_test_note(test: bool, note: str) -> tuple[str | None, str | None]`
  (the note to store, the error key), which phase 3 reuses.
- `new_drop_off` copies both. `delete_drop_off` also sets `test_note=None` and keeps
  `test`; its docstring says so. `closing.close` needs no change; its docstring says the
  tick and the note stay (decision 0011).
- Don't name a class or module so that pytest collects it (`Test…`, `test_*.py`).

**Storage (`keys.py`).** On the drop-off: `"test": True if drop_off.test else None` and
`"test_note": drop_off.test_note`. Read `values.get("test", False) is True`, and the note
only when that is true. On the submission: `test`, written and read the same way, never
the note. An item stored before this phase reads as not a test. An unknown attribute is
ignored by the old reader, as today.

**Submit.** `SubmitRequest` gains `test: bool = False` and
`test_note: str = field(default="", repr=False)`, passed to `create`. `Submission` gains
`test: bool = False`. A refused note behaves as every refused field: nothing stored, the
uploads kept, no recipient or cap hit counted, and the log's `fields` names `test_note`
only. `ReceivedView` gains `test`, from the submission and from a fresh drop-off alike.

**The received email.** After the pieces and types: a "Test" / "Yes" row, only when
`drop_off.test`. The note never appears. The ready and rejected emails, and the subject,
don't change.

**Messages (`web/fields.py`).**

| Key | Message |
| --- | --- |
| `test_note.too_long` | Use 500 characters or fewer. (built from `TEST_NOTE_MAX`) |
| `test_note.personal` | Leave out email addresses and phone numbers: staff keep this note. If you typed temperatures, add units, like 200 F. |
| `test_note.plain` | Write this as plain text. |

**Docs.** `docs/architecture.md`: the drop-off's fields, that the close keeps the tick and
note and a delete clears the note. `CLAUDE.md`: add "a test drop-off's note" to the
never-log list, say beside #7's rule that the note is kept (decision 0011), and add #77,
#78 and #79 to epic #1's list of stories.

## Tests

- `tests/domain/test_plain_text.py`: each refusal, their order, the limit at 500 and 501
  after cleaning, CRLF, an NFKC-spelled phone number, a clock time kept.
- `test_dropoff.py`: `test_details_default_to_not_a_test`,
  `test_a_test_with_no_note_is_taken`, `test_a_blank_note_is_none`,
  `test_an_unticked_note_is_dropped_unchecked` (it holds an address built by
  `an_address` and is over-long),
  `test_each_note_refusal_has_its_key`, `test_a_note_refusal_comes_with_the_others`,
  `test_the_note_is_in_no_repr` (details, drop-off, request),
  `test_deleting_clears_the_note_and_keeps_the_tick`.
- A drop-off keeps both through load, fire, reject, undo and close; a load's `test` is
  the same with and without test drop-offs in it.
- `test_keys.py`: round trips with and without a note; no attribute when not a test; an
  item without them reads as not a test; a stray `test_note` without `test` reads
  `None`; the submission never holds the note.
- `test_records.py` (contract): both fields survive an update through each adapter.
- `test_submit.py`: a test is stored with its note and the submission has the tick; a
  refused note stores nothing, keeps the uploads and counts no recipient hit.
- `test_close.py`: a closed test drop-off keeps both and has no contact or photos.
- `test_no_personal_details_logged.py`: the note's text is in no log line, on success and
  on refusal.
- `test_compose.py`: "Test: Yes" in the HTML and the text for a test, absent otherwise;
  the note in no email of any kind.
- `test_counts.py`: a test drop-off counts as any other.

## Acceptance criteria

1. `DropOffDetails.create(test=True, …)` with a note of 501 characters, or one holding an
   email address or phone number shape, raises `InvalidDetails` with the matching key.
2. With `test=False`, any note is dropped without an error.
3. The close keeps the tick and the note; a delete removes the note.
4. A drop-off stored before this phase reads as not a test.
5. The received email shows "Test: Yes" for a test only, and no email holds the note.
6. `tests/domain/test_notes.py` passes unchanged.

## Verification

- [ ] `uv run ruff check . && uv run ruff format --check .`, `uv run mypy` and
      `uv run pytest --cov` pass, the coverage floor unchanged.
- [ ] `domain/` and `use_cases/` import no AWS library and no web framework.
- [ ] No log line, error, `repr` or fixture holds the note's text or a personal detail;
      addresses and phone numbers in tests are built in code.
- [ ] `git diff` shows `notes.py`'s helpers moved with no change of behavior.

## Rollout

Reaches AWS only through the merge's deploy. Check: a drop-off made on stage still gets
its ID and email. Undo: a revert pull request (the README's Rollout says what old code
drops when it writes).

## Admin actions

None in this phase.

## Hand-off

- [x] `DropOff.test`, `DropOff.test_note`, `DropOffDetails.create(test=, test_note=)`,
      `checked_test_note`, `limits.TEST_NOTE_MAX`.
- [x] `SubmitRequest.test`, `SubmitRequest.test_note`, `ReceivedView.test`.
- [x] The keys `test_note.plain`, `test_note.too_long`, `test_note.personal` and their
      messages in `web/fields.py`.
- [x] `domain/plain_text.py`: `check_plain_text(text, limit)`, `TextRefusal`.
- [x] In tests: `a_drop_off(test=, test_note=)`, `details(test=, test_note=)` and
      `TEST_DROP_OFF_NOTE` in `tests/domain/builders.py`; `a_request(test=, test_note=)` in
      `tests/use_cases/test_submit.py`.
- `web/fields.py` doesn't read the two new form fields yet, so every drop-off from the
  form is still "not a test" until phase 2.
- The phase stays in progress until the pull request is merged and the maintainer has
  seen the Rollout's stage check.
