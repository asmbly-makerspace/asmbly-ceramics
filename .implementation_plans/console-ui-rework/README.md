# Console UI rework: implementation plan

**Created:** 2026-12-11

## Overview

The staff console hides much of what it holds in drop-downs inside cards (`<details>`:
"Firing counts: not set", "New elements…", "Correct time", "Change who", "Change kiln,
firing or date", "Edit firing record", "Add a note"). That makes simple pages look
busy. It also uses the same pink for what you can do (buttons, links) and for where
things stand (the current step, IDs, tags). On a load's page, the waiting list follows
"In this load" in the same style, so at first glance every name looks like part of the
load. The settings page puts every list, form and drop-down on one page.

The maintainer chose a direction on a design canvas built from the Asmbly design kit
(https://claude.ai/artifact/Jo23jYGs7qHJ4dQZj11YiJ, 2026-12-11). This plan builds it:

- **Colour roles.** Asmbly purple for every action (buttons, quiet buttons, links, the
  next status step). Ceramics pink for state (the current and done steps, IDs, the tab
  underline, selection, edit panels, the load card's edge). Red only for delete. There
  is no legend: the difference comes from the controls themselves.
- **"Read, then Edit."** Facts are shown as plain text. One Edit per row or block swaps
  that part of the page for its form, server-side (`?edit=<what>`). Cancel and Save
  swap it back. No JavaScript, and no `<details>` left in the console's cards.
- **Load status (option A).** The steps show status only, and the next step is itself
  the button: "2 Start firing ›" while loading, "3 Mark fired ›" while firing, which
  still asks to confirm before the pickup emails go out. Who did each step and when
  moves into a Timeline card under the steps, with one line per step and an Edit on
  each.
- **Load page (option B).** While loading, the load and a "Waiting · not in a load yet"
  tray sit side by side (stacked on a phone). While firing or fired, the load takes the
  full width and the tray folds into one line that can be opened. While firing, the
  opened tray offers "Add to L-21…", with a confirm, for a drop-off that went into the
  kiln but was missed. **This changes a rule:** today nothing can be added once a load
  is firing (#4). The maintainer approved the change on 2026-12-11. Removing a
  drop-off from a firing load stays refused.
- **Settings (option A).** A section nav down the left (Kilns, Firing types, Glaze
  types, Rejection reasons, Cones, Clay bodies; Emails and pickup; Change history), each
  section at its own address `/console/settings/<section>`. List sections have an
  Active · n / Retired · n switch, one "Add <noun>" button and tables. Kilns and firing
  types have one Edit per row.

What was found on 2026-12-11, before planning:

- `<details>` is used in `templates/console/settings.html` (a firing type's program, a
  kiln's counts, new elements), `_steps.html` (correct time, change who), `load.html`
  (change kiln, firing or date; history), `_record.html` (edit firing record) and
  `_notes.html` (add a note). Tests in `tests/web/console/test_loads.py`,
  `test_notes.py` and `test_settings.py` assert on that markup.
- `domain/load.py`: `add_to_load` and `remove_from_load` call `require_loading`.
  `accepts_drop_offs` (loading only) also gates `start_firing` and `can_start_firing`,
  so it must not change.
- `use_cases/loads.py`: `AddToLoad`, `AddManyToLoad` and `RemoveFromLoad` take only
  `records`. `ViewLoad` reads the waiting list only while loading. `MarkFired` emails
  every member of the load, so a drop-off added while firing gets its "Ready for pickup"
  email with the rest.
- `web/static/app.css` keeps every colour as a token in `:root`, checked against
  `brand.py` by `tests/web/test_style.py`. `asmbly-purple-80` (the design kit's
  hover for primary buttons) is not one of `brand.py`'s `DERIVED` colours yet.
- Nothing here reaches AWS beyond the ordinary deploy that each merge runs.

## Domain model

One rule changes. Everything else in this plan is pages and styles over the existing
model.

- A **load** still goes *loading → firing → fired* (or *deleted*).
  - Drop-offs are added and removed while it is **loading**, as before.
  - **New:** while it is **firing**, one drop-off at a time may be added, and only when
    the caller confirms it (`AddWhileFiring`, a confirmable refusal like
    `FiringTypeMismatch`). Each such add writes a load history line ("Added AC-264 while
    firing"): IDs only, no personal details. Adding while loading still writes none.
  - A **fired** or **deleted** load takes nothing (`LoadNotLoading`, unchanged).
  - Removing stays loading-only. Adding several at once (`AddManyToLoad`) stays
    loading-only.
  - Everything else holds: capacity (`LOAD_CAPACITY`), not waiting, already in a load,
    and a firing-type mismatch that needs its own confirm.
  - Marking the load fired emails every member, late ones included.
- New domain function `accepts_late_drop_offs(load) -> bool` (firing). It sits beside
  `accepts_drop_offs` (loading), which keeps gating `start_firing`.
- The **load view** counts the waiting list for every live load (`LoadView.waiting_count`),
  not only a loading one, so the folded tray can say how many are waiting and open to
  the list. Its rows (`LoadView.waiting`) are read for a loading load, and for a firing
  or fired one only when the page opens the tray (`waiting_rows`); otherwise `()`. It
  still logs nothing.
- **Ports:** none added or changed. `AddToLoad` gains the `Clock` port, to time the
  history line it writes.
- **Settings** are unchanged as data. Settings A changes only how they are shown and
  where each form lives.
- **Room to grow:** the kiln schedule (#9) would add a planned date and a public page;
  the section nav and the "read, then Edit" pattern take a new section or row without
  rework. A glaze log would be a new section in the nav and a new entity with its own
  use cases. Neither is built here.

## Stories

Legacy mode: this plan has no epic of its own; its tracking issue is #69. It reworks
pages that epic #1's stories delivered and changes one rule of #4. The pull requests say
`Refs #4`, `Refs #6` and `Refs #42`. Phase 6 also does #47 (a firing type's default
program on the firing record's controls), so the pull request that lands phase 6 says
`Closes #47`, and the one that lands the last phase says `Closes #69`.

| Story | Title | Phases |
| --- | --- | --- |
| #4 | Loads (adding while firing; the load page) | 1, 3, 4 |
| #6 | Settings | 5, 6 |
| #42 | Firing record and steps (the status steps and timeline) | 3 |
| #47 | Settings: a firing type's default program on the firing record's controls | 6 (closes it) |
| #69 | This plan's tracking issue | 1 to 6 (the last closes it) |

## Phase tracker

| Phase | Title | Domain | Size | Status |
| --- | --- | --- | --- | --- |
| 1 | [Adding a drop-off to a firing load](phase-1-adding-to-a-firing-load.md) | app, web, docs | M | [x] Complete |
| 2 | [Colour roles: purple acts, pink shows state](phase-2-colour-roles.md) | web | S | [x] Complete |
| 3 | [The load's status steps, timeline and edit-in-place](phase-3-load-steps-and-timeline.md) | web | L | [x] Complete |
| 4 | [The load page's waiting tray](phase-4-load-page-waiting-tray.md) | web | M | [x] Complete |
| 5 | [Settings: sections, lists, emails, history](phase-5-settings-sections.md) | web | L | [x] Complete |
| 6 | [Settings: kilns and firing types, edit in place](phase-6-settings-kilns-and-firing-types.md) | web | L | [x] Complete |

Complete means built, checked and reviewed on the branch: nothing here reaches AWS
beyond the merge's ordinary deploy. Each phase doc says the same in its status line.
The stage checks of phases 2 and 3 (their Verification) are not a gate: stage is reached
only by the merge, and prod follows it with no pause. The maintainer decided
(2026-12-12) to merge and then do those checks on stage and prod.

## Dependencies

- Phase 1 and phase 2 depend on nothing.
- Phase 3 depends on 2 (it uses the action and state tokens).
- Phase 4 depends on 1 (adding while firing; the waiting list for every live load) and
  on 3 (the load page's new layout).
- Phase 5 depends on 2.
- Phase 6 depends on 5 (the section pages it fills in).
- Outside this repository: nothing blocks a phase. Admin actions below record the
  issue text that phase 1 makes stale.

## Parallelism

| Pair | Verdict | Why |
| --- | --- | --- |
| 1, 2 | parallel-safe | 1 is `domain/`, `use_cases/`, `composition.py`, the add route in `web/console/loads.py`, their tests and `docs/architecture.md`; 2 is `app.css`, `brand.py`, `test_style.py` |
| 1, 3 | sequential-only | both modify `web/console/loads.py` and `tests/web/console/test_loads.py` (1 only catches `AddWhileFiring` in the add route) |
| 1, 5 | parallel-safe | no shared file |
| 3, 5 | sequential-only | both modify `web/static/app.css` |
| 4, 5 / 4, 6 | sequential-only | `web/static/app.css` |
| 3, 6 | sequential-only | `web/static/app.css`, `_record.html` and `tests/web/console/test_loads.py` (6 moves the record's macros) |
| 2, anything else | 2 first | every web phase uses its tokens |

Suggested order: 1 and 2 together, then 3 (after 1 has merged), 4, 5 and 6 one after another. 5 can go
before 3 if settings matter more.

## Admin actions

- **The maintainer, when phase 1 merges:** edit story #4's criterion "once *firing*,
  nothing can be added or removed" to "once *firing*, nothing can be removed, and a
  drop-off is added only after staff confirm it" (this plan never edits an issue). Add a
  Decided line to epic #1: "2026-12-11: a firing load takes a missed drop-off, one at a
  time and after a confirm; removing stays loading-only (#4)."
- **The maintainer, when phase 3 merges:** the Asmbly design system's StatusSteps card
  says the steps are "status only; it isn't a set of buttons". Add that the next step
  may be the action. That artifact lives outside this repository.
- **The maintainer, after phases 3 and 5 reach prod:** tell ceramics staff about the new
  load page and settings (where Correct time and Change who went, and the settings
  sections).
- Infrastructure clearance: N/A. No AWS resource, parameter, secret, right or deploy step
  changes.

## Rollout

All six phases land together in one pull request (#71). Its merge deploys stage, runs
`scripts/smoke.py`, then deploys prod and runs it again, as every merge does. No phase
changes AWS itself, so the undo is a revert pull request
([the operations runbook](../../docs/runbooks/operations.md)).

- Phase 1's late add and phase 4's tray, which offers it, reach staff at the same time:
  nothing ships dark.
- After the merge, a person does the stage checks of phases 2 and 3 on stage and prod,
  then tells staff about the new load page and settings (Admin actions).

## Related work

- [firing-records-and-notes](../firing-records-and-notes/README.md) built the steps,
  their corrections, the firing record, the notes and the settings for programs and
  counts that phases 3, 5 and 6 rework. This plan shares its pages and tests.
- [drop-off-and-firing](../drop-off-and-firing/README.md) built the load page and
  the add-to-load rules that phase 1 changes.
- Epic #1, story #4 (a criterion goes stale: Admin actions), #6 and #42.
- #47 is folded into phase 6: both change the default program's form.
- #32 (Settings reads every item's use on each render): phase 5 makes each section its
  own page, so each page load still reads every item's use. Not fixed here; a section
  could ask only for its own list's use later. Phase 5 must not make it worse than one
  `view_studio` call per page.
- None open in asmbly-staff-login, AsmblyMCPs or the facilities repository.

## Out of scope

- Removing a drop-off from a firing load, and adding several at once while firing.
- The three other timeline designs on the canvas (a vertical timeline, an activity feed
  merged with History, a track). The maintainer kept load status A's timeline "for now".
- Load page options A and C, kilns options B and C, and settings options B and C.
- A JavaScript enhancement of the edit-in-place pattern.
- Loading PP Gosha on the web (the design kit says its web licence is unconfirmed).
- The public drop-off form: unchanged, except where it shares `app.css` tokens (phase 2
  keeps its look).

## Security

- **Personal details:** no new field. The waiting tray shows names to signed-in staff,
  as the waiting list does today. The history line for a late add holds IDs only. Logs
  stay by ID and username.
- **The public form:** unchanged.
- **Who can open the console:** unchanged. Every new route and `?edit=` view goes
  through `require_staff` (or `require_staff_post` with the CSRF check). An `?edit=`
  value is parsed against known IDs and ignored otherwise; it is never echoed.
- **Emails:** a drop-off added while firing gets the same "Ready for pickup" email as
  the rest, when the load is marked fired. The confirm says so.
- **AWS:** no change.
