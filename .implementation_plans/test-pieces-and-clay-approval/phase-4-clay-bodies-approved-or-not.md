---
phase_id: 4
title: Clay bodies are approved or not approved
epic: 1
implements: [79]
depends_on: []
domain: [app, web, docs]
estimated_size: L
---

# Phase 4: Clay bodies are approved or not approved

> **Status:** [~] In progress

## Required reading

- [README](README.md), story #79.
- `domain/studio.py` (`CatalogItem`, `add_item`, `set_default_program`, `SettingChange`,
  `STARTING_CLAY_BODIES`), `use_cases/settings.py` (`AddCatalogItem`,
  `SetDefaultProgram`, `_StudioChange`).
- `adapters/aws/keys.py`: `_catalog_item`, `_to_catalog_item` (how a bad
  `default_program` is logged and read as `None`) and the stored starting lists.
- `web/console/settings.py` (`LISTS`, `EDIT_TABLES`, `EDIT_FIRST_FIELDS`, `DONE`,
  `ListForm`, `_list_context`), `templates/console/settings/list.html`,
  `_kilns_table.html`, `_item_forms.html`.
- `web/console/note_views.py` (`_tag_choices`), `templates/console/_note_macros.html`,
  `notes.html`.

## Goal

Staff mark each clay body approved or not approved, and see the status beside its name
when they tag a note or search notes. Nothing else about notes changes.

## First, in a commit of its own: phase 3's review

- `domain/load.py`'s docstring: a fired load's drop-offs never change, except a test
  tick and note (#78, `dropoff.change_test`).
- `docs/runbooks/operations.md`, `close-errors`: a lone `Conflict` in `close_failed` is a
  console edit racing the close; the next run closes that drop-off.
- `tests/use_cases/test_correct_drop_off.py`: an edit committed between `MarkFired`'s read
  of the load's drop-offs and its commit gives `Conflict`, with nothing fired or queued.
- `infra/app.yaml`, the `WriteRecords` comment: name #78's correction. A comment only.

## Files to create

- `src/asmbly_ceramics/web/templates/console/settings/_clay_bodies_table.html`

## Files to modify

- `src/asmbly_ceramics/domain/studio.py`, `domain/load.py` (docstring),
  `use_cases/settings.py`, `adapters/aws/keys.py`, `composition.py`
- `src/asmbly_ceramics/web/console/`: `settings.py`, `note_views.py`, `notes.py`,
  `services.py`, `__init__.py`
- `src/asmbly_ceramics/web/templates/console/`: `settings/list.html`,
  `settings/_item_forms.html`, `notes.html`
- `infra/app.yaml` (a comment)
- `tests/domain/test_studio.py`, `tests/adapters/aws/test_keys.py`,
  `tests/use_cases/conftest.py`, `test_settings.py`,
  `test_correct_drop_off.py`, `tests/mail/test_compose.py`, `tests/test_composition.py`,
  `tests/web/console/conftest.py`, `test_settings.py`, `test_notes.py`, `test_auth.py`,
  `tests/web/test_form.py`, `tests/web/test_style.py`
- `docs/architecture.md`, `docs/runbooks/operations.md`, `README.md`, `CLAUDE.md`

## Implementation details

**Domain (`studio.py`).**

```python
class Approval(StrEnum):
    APPROVED = "approved"
    NOT_APPROVED = "not_approved"


def approval_label(approval: Approval | None) -> str:
    """The words staff see: "Approved", "Not approved" or "Not set"."""


def set_clay_approval(
    studio: Studio, id: ItemId, approval: Approval | None, by: str, at: datetime
) -> tuple[Studio, SettingChange | None]:
    """A clay body's status, active or retired, used or not. No change, no line.
    `UnknownItem`, then `InvalidSetting("approval", …)` for None: nothing chosen."""
```

- `CatalogItem.approval: Approval | None = None`, for clay bodies only. Retiring and
  bringing back keep it.
- `add_item(…, approval: Approval | None = None)`: for `CLAY_BODIES`, `None` raises
  `InvalidSetting("approval", "Choose Approved or Not approved.")` and nothing is added;
  for any other list, an approval is a caller's bug (`ValueError`). The history line for
  an added clay body names the status chosen ("Added clay body Speckled Buff: Approved").
  The name is checked first, so a form with both missing says so about the name.
- The change's history line: "Clay body Cinco Blanco: Not set → Approved". There is no
  way back to "Not set".
- `STARTING_CLAY_BODIES` carry no status, so they read "Not set" (the story's rule for
  what exists already).

**Storage.** `approval` on the item, left out when `None`. An absent one reads `None`. A
value this code doesn't know reads `None` and logs `unexpected_item`, as a bad default
program does, so one bad value never stops the studio from loading. A studio with no
stored clay list still reads the starting one.

**Use cases.** `AddCatalogItem` takes `approval`. `SetClayApproval`, on `_StudioChange` as
`SetDefaultProgram` is: the version check, `UnknownItem` for an ID not in the list, no
commit when unchanged, the change saved with its history line, and the log line the other
settings write (list, item, user).

**Settings › Clay bodies.** `EDIT_TABLES[CLAY_BODIES]` uses `_clay_bodies_table.html`,
modelled on `_kilns_table.html`:

- columns: name, "Status" (`approval_label`), "In use" (`.use-col`, header and cell) and
  Edit; a word in each cell, never colour alone;
- Edit opens the row: "Now: <status>" (as a kiln's counts have, so a conflict that keeps
  the choice still shows what someone else saved), two radios, Approved and Not approved, the current one checked and
  none checked when "Not set"; Save; Retire for an active item; Cancel. The Retired view
  offers Edit too, since a retired clay keeps a status staff may correct;
- "Add clay body" gains the same two radios, neither checked. Nothing chosen: 400, the
  message beside them, the typed name kept, nothing added;
- `EDIT_FIRST_FIELDS` gains the approval's field and `DONE` a fixed sentence;
- a posted status is read once, in `settings.py`: a value that isn't one of the two is
  the same as none, and is never echoed.

`POST /console/settings/clay-bodies/{item}/approval`, behind `require_staff_post`, with
`approval` and `version`: 303 to the section on success, 400 with the row open for a
missing or unknown value, 404 for an unknown clay, 409 for a conflict with the row open
and the choice kept, 503 when the outcome is unknown, all as the program's route answers.
Add it to `test_auth.py`'s `POSTS` (and its `{item}` mapping if the test needs it).

**Notes.** Beside each clay body's name, "Name · Approved", "Name · Not approved" or
"Name · Not set", in the tag boxes of the add and edit note forms and in the search's clay
filter. A retired one keeps its "(retired)" suffix after the status. Every clay can still
be tagged. A saved note's card shows the clay's name alone, as today: the status is the
clay's now, not what it was when the note was written, and the note has its own ruling.

**Nowhere else.** `StudioChoices` (what the public form reads) has no clay bodies and
gains none; no email names one.

**Docs:** `docs/architecture.md` (the status, and how it differs from a note's ruling and
from retiring), `README.md` (stories table: #79), `CLAUDE.md` (the settings-as-data
list). No decision record: the maintainer decided it in epic #1 and it reverses none.

## Tests

- Domain: adding without a status is refused and the studio is unchanged; with each
  status; an approval on another list is a `ValueError`; a change on an active, a retired
  and a used clay, with its history line; unchanged writes none; an unknown ID; retire
  and bring back keep it; `approval_label`.
- `test_keys.py`: `a_full_studio` adds its clay with a status; round trip; no attribute
  when `None`; a studio stored before this phase, and one with no clay list, read "Not
  set"; an unknown value reads `None`, logs `unexpected_item` and keeps the rest.
- Use cases: saves with history and version; `Conflict`; unchanged commits nothing; the
  note tags and rulings stored before are the same after.
- Settings pages: "Not set" for the starting clays; add without a choice keeps the name
  and adds nothing; add with one; Edit, save, cancel; the retired view; conflict; the
  history shows clay, old, new, who and when; no other list has the column or accepts the
  route.
- Notes: the status in the tag boxes and the filter; a clay not approved can be tagged; a
  saved card is unchanged by a change of status.
- `test_the_public_form_shows_no_clay_status`, and no email does.
- `test_style.py`: the new table in the `use-col` check.
- Update every existing `add_item` or "add clay body" test for the required choice.

## Acceptance criteria

1. Every clay body shows Approved, Not approved or, until someone chooses, Not set.
2. Adding one needs a choice, and says so.
3. The status changes at any time, and the settings history shows the clay, the old and
   new status, who and when.
4. It shows beside the clay's name in the note tags and the notes search, and blocks
   nothing.
5. No saved note, ruling or retirement changes with it.
6. It is on no public page and in no email.

## Verification

- [x] `uv run ruff check . && uv run ruff format --check .`, `uv run mypy` and
      `uv run pytest --cov` pass.
- [x] The new route checks the token, the group and the CSRF token.
- [x] Locally at 390px and 1280px: the table with Edit on screen, the add form's refusal,
      the note tags with long clay names.
- [ ] After the merge, on stage: set one clay's status, see it in the history and beside
      its name in a note's tags.

## Rollout

The merge's deploy. Undo: a revert pull request; the reverted code's first settings save
drops the statuses (the README's Rollout).

## Admin actions

Someone chooses a status for each existing clay body after the merge.

## Hand-off

- [x] `Approval`, `approval_label`, `CatalogItem.approval`, `set_clay_approval`,
      `SetClayApproval`; `choice_label` (`web/console/note_views.py`) names a clay with
      its status; `POST /console/settings/clay-bodies/{item}/approval`.
- [x] The phase stays in progress until the merge's deploy: the maintainer sets one
      clay's status on stage (Verification's last item), then marks it complete.
- [x] A glaze log could allow the same status on glaze types: one more list in
      `add_item`'s check and one more table.
