---
plan: test-pieces-and-clay-approval
epic: 1
---

# Test pieces and clay approval: implementation plan

**Created:** 2026-12-23

## Overview

People sometimes bring pieces to the ceramics studio to try something out: a new glaze
over another, a clay nobody has fired here. Staff can't tell those drop-offs from the
rest. This plan adds three things:

- **#77:** the drop-off form has a "This is a test" checkbox, and, once ticked, an
  optional "What are you testing?" note. Staff see a "Test" tag wherever the drop-off is
  listed, and the note on its page and in its load.
- **#78:** staff correct the tick and the note on the drop-off's page.
- **#79:** each clay body in Settings is marked approved or not approved, and staff see
  that beside its name when they tag a firing note or search notes.

What the maintainer decided on 2026-12-23 (epic #1, Decided): the tick covers the whole
drop-off, not single pieces; the note is kept after the drop-off closes; the clay status
is shown in the staff console only.

What was found in the code on 2026-12-23, before planning:

- `domain/notes.py` already refuses text shaped like an email address or a phone number.
  It imports `domain/load.py`, which imports `domain/dropoff.py`, so `dropoff.py` can't
  import it: the check moves to a module of its own.
- Every move of a drop-off (load, fire, reject, close, delete) is a
  `dataclasses.replace`, so new fields carry through. Only `delete_drop_off` must clear
  the note.
- `adapters/aws/keys.py` ignores attributes it doesn't know and leaves out `None`, so no
  stored item needs a migration, in either direction (see Rollout for what old code
  does on a write).
- A load already has a "test firing" tick (`Load.test`, #42). It is a separate thing and
  stays one.

## Domain model

- **Drop-off** gains:
  - `test: bool` (default false): the person said the whole drop-off is a test.
  - `test_note: str | None`: what is being tested, up to 500 characters
    (`limits.TEST_NOTE_MAX`), plain text, only when `test` is true, never in a `repr`.
    Text shaped like an email address or a phone number is refused.
  - `test_changed_by`, `test_changed_at`: the staff member who last changed either, and
    when (#78). The replaced text is kept nowhere.
- **Rules:**
  - An unticked drop-off has no note, whatever was sent.
  - The close keeps the tick and the note. Deleting a drop-off made by mistake clears
    the note at once and keeps the tick.
  - Staff can change the tick and the note in every state but *deleted*. That changes
    those four fields and nothing else, so "a fired load's drop-offs can't change"
    holds for everything else.
  - The tick never sets, checks or blocks a load's "test firing", its membership or the
    weekly counts.
- **Plain text check** (`domain/plain_text.py`, new): the cleaning and the shape check
  that firing notes use, moved, not copied. Firing notes keep their messages.
- **Clay body** (`CatalogItem`) gains `approval: Approval | None` (`approved`,
  `not_approved`; `None` reads "Not set"). Required when a clay body is added,
  changeable at any time, retired or in use included, and each change is a line in the
  settings history. It is a standing status, separate from a firing note's own ruling
  and from being retired. No other list has one.
- **Use cases:** `SubmitDropOff` carries the two new fields; `CorrectDropOff` (new, #78);
  `AddCatalogItem` takes the approval and `SetClayApproval` (new) changes it (#79).
- **Ports:** none new, none changed in shape. `Submission` (what the ID page reads) gains
  `test`, never the note.
- **Room to grow.** The kiln schedule (#9) reads loads, not drop-offs' notes or clay
  statuses, and must show neither. A glaze log could take the same `Approval` for glaze
  types by allowing it on one more list. Neither is built here.

## Stories

| Story | Title | Phases |
| --- | --- | --- |
| #77 | Say a drop-off is a test, and what is being tested | 1, 2 |
| #78 | Staff correct the test tick and note | 3 |
| #79 | Mark each clay body approved or not approved | 4 |

One pull request landing all four phases says `Closes #77`, `Closes #78` and
`Closes #79`.

## Phase tracker

| Phase | Title | Domain | Size | Status |
| --- | --- | --- | --- | --- |
| [1](phase-1-a-drop-off-can-be-a-test.md) | A drop-off can be a test, with a note | app, docs | L | [~] In progress |
| [2](phase-2-the-form-asks-and-the-console-shows.md) | The form asks, and the console shows it | web, docs | L | [~] In progress |
| [3](phase-3-staff-correct-the-test-tick-and-note.md) | Staff correct the test tick and note | app, web, docs | L | [~] In progress |
| [4](phase-4-clay-bodies-approved-or-not.md) | Clay bodies are approved or not approved | app, web, docs | L | [~] In progress |

## Dependencies

- Phase 2 needs phase 1 (the fields and the message keys). Phase 3 needs phase 2 (the
  drop-off page's Test section). Phase 4 needs nothing.
- Nothing outside this repository: no work in asmbly-staff-login, AsmblyMCPs or the
  facilities repository.

## Parallelism

| Pair | Verdict | Why |
| --- | --- | --- |
| 1, 4 | sequential-only | both modify `adapters/aws/keys.py`, `tests/adapters/aws/test_keys.py`, `docs/architecture.md` |
| 2, 4 | sequential-only | both modify `web/static/app.css`, `docs/architecture.md` |
| 3, 4 | sequential-only | both modify `keys.py`, `web/console/__init__.py`, `web/console/services.py`, `composition.py`, `tests/use_cases/conftest.py`, `tests/web/console/conftest.py`, `tests/web/console/test_auth.py` |

Order: 1, 2, 3, 4.

## Admin actions

| When | Who | What |
| --- | --- | --- |
| Before the merge | The maintainer | Tell ceramics staff that the drop-off form will ask "This is a test", what the "Test" tag means, that test pieces go in a drop-off of their own, and where to correct a wrong tick (#77 asks that they hear before the question appears; a merge reaches prod with no pause) |
| After the merge | The maintainer or ceramics staff | Choose Approved or Not approved for each existing clay body in Settings › Clay bodies; each reads "Not set" until then |
| Before the merge | The maintainer | Accept or change [decision 0011](../../docs/decisions/0011-a-test-drop-offs-note-is-kept-past-the-close.md) (status proposed) |

**Infrastructure clearance: N/A.** No template, role, parameter, secret or bootstrap
change: the new attributes live on items the form's and the console's roles already
write.

## Rollout

All four phases land in one pull request. Its merge deploys stage, runs
`scripts/smoke.py`, then deploys prod and runs it again.

- **Check on stage,** with made-up details: one test drop-off with a note, one without,
  one refused note, a correction, and one clay body's status (each phase's Verification
  has the steps).
- **Undo:** a revert pull request. The old code ignores the new attributes when it
  reads. A closed drop-off isn't saved again, so after a revert its stored note stays in
  the table, with no page to see or remove it until the feature is back.
- **What old code loses when it writes.** A save replaces the whole item. Old code that
  saves a drop-off (puts it in a load, fires, rejects or closes it) drops its tick and
  note, and old code that saves any setting drops every clay body's status. That can
  happen for the few minutes of a deploy, while the form is new and the console or the
  close is still old, and after a revert. Accepted: about 80 drop-offs a week, nothing
  but the tick, the note and the statuses is lost, and staff can set them again.
- Phase 1 on its own changes nothing a person sees. Phase 2 without phase 3 would show a
  wrong tick with no way to correct it, which is why they land together.

## Related work

- #12 (open: keep a history up to 400 days, then anonymize) must take the test note
  into account: it is text a member of the public typed, and it outlives the close.
  Decision 0011 says so.
- #9 (kiln schedule, a public page) must not show the test tick's note or a clay
  status.
- #17 and #42 ([firing-records-and-notes](../firing-records-and-notes/README.md)) built
  the shape check, the clay body list, the notes' tags and search, and the load's "test
  firing" tick that this plan extends or leaves alone.
- [console-ui-rework](../console-ui-rework/README.md) set the "read, then Edit" pattern
  that phases 3 and 4 follow.
- #32 (Settings reads every item's use on each render): phase 4 adds no read.

## Out of scope

- Marking single pieces of a drop-off as a test. A person with both makes two drop-offs.
- Filtering or counting by test; a test's own column in the weekly counts or the firing
  log's CSV.
- Linking a test drop-off to a load's "test firing", or warning about a mismatch.
- Showing a clay's status to the public, asking for the clay on the form, or blocking a
  tag on a clay that isn't approved.
- A status on glaze types.
- A history of who changed a test tick before the last change.

## Security

- **Personal details:** one new free-text field typed by anyone on the internet and kept
  for good. It is meant to hold none, the form says so, and the server refuses text
  shaped like an email address or a phone number. A name can't be caught by shape; staff
  can remove one (#78), and deleting a mistaken drop-off clears the note. Its text is
  never in an email, a public page, a log, an error, an address or a history.
- **The public form:** two new fields, checked on the server; the body limit (16 KiB)
  holds a 500-character note. Neither is echoed anywhere but back into the person's own
  form when it is refused.
- **Who can open the console:** unchanged. Two new POST routes, each behind the
  `ceramics` group check and the CSRF token, and listed in `test_auth.py`.
- **Emails:** the received email gains a fixed "Test: Yes" row. The note is left out
  because the form can send to any address, and free text would let it carry a
  stranger's words.
- **AWS:** nothing changes. Point-in-time recovery (7 days) can hold a note's replaced
  text, as it does a closed drop-off's details (decision 0002).
