# Offshore briefing: console UI rework

**Date:** 2026-12-11
**Result:** COMPLETE. The run itself stopped because it could not open the pull request (`gh pr create` needs GraphQL, which this cloud session refuses, and the guardrail hook blocks the REST call; the run did not work around the hook). After it stopped, the maintainer's session opened pull request #71 from the prepared body, and CI (`PR check`) went green on it, including the 3 `[awk]` guardrail tests that failed only in the build container.
**Run:** `console-ui-rework` on `feat/console-ui-rework` (this checkout, no worktree)
**Pull request to main:** #71, opened after the run stopped from the prepared body; it closes #47 and #69.
**Phases done:** 6 of 6 selected (6 in the plan)
**Merging deploys:** yes: `deploy.yml` deploys `asmbly-ceramics-stage`, smoke-tests `https://ceramics-stage.asmbly.org`, then deploys prod and smoke-tests `https://ceramics.asmbly.org`, with no pause between them. Nothing in AWS changes beyond the ordinary deploy.
**Environment:** uv ready, GitHub gh, jq yes, sam no, AWS read access no

> **Your next step:** review pull request #71, work through the by-story steps in
> `MANUAL_QA.md` after the merge (on stage and prod), and merge when you're satisfied.
> The run never merges, never deploys and never runs the manual QA: all three are yours.
>
> If you started the run with `/loop`, stop the loop now (Esc, or "stop the loop"). Later
> fires do nothing, but there's no reason to keep them running.

---

## Run health

| Metric | Value |
| --- | --- |
| Total run time | 3h 39m (19:56 to 23:36 UTC, from the checkpoint's events) |
| Sub-agent retries | not recorded in the checkpoint |
| Guardrail blocks | 3 in `.offshore/console-ui-rework/guardrails.log`: a sub-agent tried `--cov-fail-under 0` ("below the floor of 90"); a sub-agent tried changing `.claude/hooks/` from the shell; the pull request's REST call (the Result above). All three refused; none was done. |
| Phase review rounds | 10 (phase 1: 1, 2: 1, 3: 1, 4: 3, 5: 1, 6: 3) |
| Cold reviews | phases 1 to 6: fixed; whole branch: fixed (all APPROVED in the end) |
| Pull request rounds | 0 by the run; #71 was opened after it stopped, and CI went green |
| Commits on the branch | 20 (8 of them the plan, written before this run; 9 from this run: 6 phases, final review, docs, manual QA; 3 after it on pull request #71: the briefing, the final independent review's fixes, a test-helper fix) |

The run stopped at the last step. Everything before it went through without a stuck phase.

## Phases

| Phase | Title | Status | Commit | Review rounds | Cold review | Time |
| --- | --- | --- | --- | --- | --- | --- |
| phase-1-adding-to-a-firing-load | Adding a drop-off to a firing load | Done | `2519f48` | 1 | fixed (4 WARN) | 24m |
| phase-2-colour-roles | Colour roles: purple acts, pink shows state | Done | `ad02bb9` | 1 | fixed (2 WARN) | 16m |
| phase-3-load-steps-and-timeline | The load's status steps, timeline and edit-in-place | Done | `3768cd2` | 1 | fixed (7 WARN) | 30m |
| phase-4-load-page-waiting-tray | The load page's waiting tray | Done | `0150940` | 3 | fixed (2 BLOCK, 6 WARN; re-review clean) | 50m |
| phase-5-settings-sections | Settings: sections, lists, emails, history | Done | `d7e03ae` | 1 | fixed (3 WARN) | 30m |
| phase-6-settings-kilns-and-firing-types | Settings: kilns and firing types, edit in place | Done | `1c90ccf` | 3 | fixed (1 WARN) | 33m |

The branch was the harness session branch `claude/nifty-hopper-qgform`, renamed to
`feat/console-ui-rework`. Its first 8 commits are the plan.

## Before you merge

- [x] **Open the pull request:** #71, opened after the run stopped; CI (`PR check`) is green.
- [x] **Stage checks decision:** the maintainer decided (2026-12-12) to merge, then do the
  rendered checks (phase 2 colours; phase 3 load page screens and keyboard; phase 4 the
  tray at phone and desktop widths; phase 5 the settings sections; phase 6 kiln counts,
  new elements, default programs) on stage and prod after the merge. Stage is reached
  only by the merge and prod follows it with no pause, so they cannot gate it.
- [ ] **Design-canvas links:** the plan docs link a claude.ai design-canvas artifact.
  Confirm that is fine in a public repository, or remove the links.
- [ ] **Story #4 (at merge):** reword its criterion "once firing, nothing can be added or
  removed" to "once firing, nothing can be removed, and a drop-off is added only after
  staff confirm it".
- [ ] **Epic #1 (at merge):** add a Decided line: "2026-12-11: a firing load takes a missed
  drop-off, one at a time and after a confirm; removing stays loading-only (#4)".
- [ ] **Design system (at merge):** update its StatusSteps card to say the next step may
  be the action (phase 3).

## After you merge

- [ ] Watch both smoke tests to the end (stage, then prod). Rollback is a revert pull
  request ([operations runbook](../../../../docs/runbooks/operations.md)); each phase is
  one commit, so one phase can be reverted alone.
- [ ] On stage, check: buttons purple, Sign out readable, tab underline pink, public form
  unchanged (phase 2); the load page's steps, timeline, keyboard and tray at phone and
  desktop widths (phases 3 and 4); on the settings sections, add, retire, restore and
  delete a made-up glaze type, save pickup, send a test email, page the history (phase 5);
  kiln counts, new elements through its confirm, and set and clear a firing type's default
  program (phase 6).
- [ ] After prod, tell ceramics staff: the new load page (Correct time and Change who are
  now in the Timeline; a missed drop-off can be added to a firing load from Show waiting
  list) and the settings sections.

## Decisions made

- **Pull request:** chose to open it via REST (`gh api`) because `gh pr` is refused here (GraphQL); the hook then blocked that too, so the run opened none. The maintainer's session opened #71 after the run stopped.
- **Late-add log:** chose `outcome=while_firing` because `log_event` takes fixed fields.
- **AddWhileFiring order:** after LoadFull, before FiringTypeMismatch, because refusals no confirm can cure come first (cold review, phase 1).
- **Stage check:** a rendered check on stage was first called a merge condition because `web/local.py` serves only the form and there is no run skill. It can't gate the merge (prod follows stage with no pause), so the maintainer decided (2026-12-12) to do it on stage and prod after the merge.
- **Edit-link fragment:** points at the field's id because Chromium focused the field and autofocus is skipped with a fragment.
- **Steps state:** the domain's `current_step` and `StepState`, so the web layer restates no transition order.
- **Tray width:** rows stack, side by side from 64rem, because that gave no sideways scroll at 390, 768, 1024 and 1280.
- **Load page tab:** no count on load pages, as before phase 4.
- **LoadNotLoading on add:** 400 everywhere, matching `_refused`.
- **Refused restore:** shows the retired view because its button is there.
- **Edit panel:** one `.console .edit-panel` rule, before phase 6.
- **New elements without confirm:** 303 to the confirm (post-redirect-get; no state change).
- **Banner link:** "Go to <name>" to the open edit row on any problem (program, counts, retire, conflict).
- **LoadNotLoading wording:** "fired or deleted: its drop-offs and details can't change now", true for add, remove and details.
- **Settings Edit fragments:** point at the first field's id, for the same autofocus reason.
- **Docs:** README, `docs/README.md` and architecture updated; no new decision record or runbook, because the rule change was approved in the plan and nothing reaches AWS.

## Plan amendments

None.

## Deferrals and blockers

- **Pull request not opened:** see Result. Options: (a) run the command above yourself; (b) open it in the web page. Recommendation: (a), then re-run `/offshore console-ui-rework`.
- **Counting waiting drop-offs (#70):** a firing or fired load's page counts the waiting list, and the store still reads those records whole for the count (none reaches the page or a log). Follow-up #70 counts them on the Records port. Phase 1's cold review also noted `ViewLoad` reads the waiting list for firing and fired loads.
- **Per-section use scan of settings:** left to #32 (one `view_studio` per page, pinned by a test).
- **Row chevron and linked IDs (phase 2):** linked IDs turn purple as links and the row chevron is purple on hover only: confirm that is intended.
- **"In use" column (phase 6):** hidden below 48rem for kilns and firing types, a design call.

## Skipped for the environment

- **3 `[awk]` cases in `tests/repo/test_offshore_guardrails.py`:** they fail in this container and on `origin/main` too; the cause was not established; this branch touches nothing under `tests/repo` or `.claude/hooks`. CI decides. Run them with: `uv run pytest tests/repo/test_offshore_guardrails.py -q`.
- **`sam validate`, `cfn-lint`, `uv export`:** not needed, no `infra/` or dependency change (sam is not installed here).
- **Rendering the console:** never served, only rendered headless on in-memory fakes (see the stage checks decision).

## Integration gate

- Result: clean
- Failures found and fixed: none at the gate (the final cold review fixed 9 findings afterwards).
- Tests: 4231 passed; coverage 99.40% against the floor in `pyproject.toml`

## Review summary

- Phase reviews: phase 1: 1 round; 2: 1; 3: 1; 4: 3; 5: 1; 6: 3. All ended APPROVED.
- Cold reviews (`review-lead`, `privacy-guardian`): every phase fixed then APPROVED. Phase 4 had 2 BLOCK (tab count; no way to a late add of another type), fixed and re-reviewed clean. The whole branch: APPROVED, 5 WARN, 9 fixed.
- Pull request: #71, opened after the run stopped; its final independent review's findings were fixed on the branch.
- Findings fixed: every BLOCK and WARN the reviews listed. Answered without a change: 0. Deferred: 1 (#70), listed above.

## Rollback

Before the merge, each phase and each pull request round is one commit on the branch, so
one revert drops one unit:

```bash
git log --oneline origin/main..feat/console-ui-rework
git revert <sha>
```

After the merge, `main` holds the whole pull request as one squash commit; undo it with a
revert pull request, and, if it deployed, follow the undo in the
[operations runbook](../../../../docs/runbooks/operations.md). No AWS resource, IAM,
template or workflow changes, so there is nothing else to undo.

The branch has 9 run commits (6 phases, final review, docs, manual QA), within the
target in Run health.

## Action items for you

- [x] Pull request #71 is open (opened after the run stopped) and CI is green.
- [x] Stage checks: decided (2026-12-12): merge, then check on stage and prod.
- [ ] At merge: reword story #4's criterion.
- [ ] At merge: add the Decided line to epic #1.
- [ ] At merge: update the design system's StatusSteps card.
- [x] The 3 `[awk]` cases in `tests/repo/test_offshore_guardrails.py`: CI passes them; they fail only in the build container.
- [ ] Confirm the claude.ai design-canvas artifact links in the plan docs are fine in a public repository.
- [ ] After prod: tell ceramics staff about the new load page and the settings sections.
- [ ] Follow-up issue #70 (count waiting drop-offs on the Records port): schedule it.
- [ ] Review the pull request, work through `MANUAL_QA.md`, merge when ready.
