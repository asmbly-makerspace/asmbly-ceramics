# Offshore briefing: Test pieces and clay approval

**Date:** 23 December 2026 (UTC)
**Result:** COMPLETE: built and reviewed; CI was still running when this was written
**Run:** `77-test-pieces-and-clay-approval` on `claude/admiring-allen-mxvnn4` (the session branch; no worktree)
**Pull request to main:** [#80](https://github.com/asmbly-makerspace/asmbly-ceramics/pull/80); CI was still running when this was written, so see the pull request for its state
**Phases done:** 4 of 4 selected (4 in the plan)
**Merging deploys:** yes: `asmbly-ceramics-stage`, then `asmbly-ceramics-prod`, each followed by a smoke test
**Environment:** uv ready, GitHub gh (REST only), jq yes, sam no, AWS read access no

> **Your next step:** you said in the conversation to merge once the checks are green, so
> the merge follows after this run ends. The run itself did not merge or deploy, and
> manual QA was not run. Work through the action items below.
>
> If you started the run with `/loop`, stop the loop now (Esc, or "stop the loop").

---

## Run health

| Metric | Value |
| --- | --- |
| Total run time | 1h 20m, from the run's start to the start of this briefing |
| Sub-agent retries | 0 |
| Guardrail blocks | 0 (the log also has two "internal error; call allowed" warnings from the hook) |
| Phase review rounds | 6 |
| Cold reviews | Phases 1 to 4 and the whole branch: clean |
| Pull request rounds | 0 |
| Commits on the branch | 8, counting this briefing (target: 7, plus at most 4) |

## Phases

| Phase | Title | Status | Commit | Review rounds | Cold review | Time |
| --- | --- | --- | --- | --- | --- | --- |
| phase-1-a-drop-off-can-be-a-test | A drop-off can be a test, with a note | Done | `4fe21ff` | 1 | clean | 11m |
| phase-2-the-form-asks-and-the-console-shows | The form asks, and the console shows it | Done | `2f6d7fe` | 3 | clean | 15m |
| phase-3-staff-correct-the-test-tick-and-note | Staff correct the test tick and note | Done | `2e263a0` | 1 | clean | 18m |
| phase-4-clay-bodies-approved-or-not | Clay bodies are approved or not approved | Done | `c92acc1` | 1 | clean | 18m |

## Before you merge

The merge follows as soon as the checks are green, so these may have to happen after it.

- [ ] Tell ceramics staff about the new "This is a test" question on the form, what the
  "Test" tag means, that test pieces go in a drop-off of their own, and where to correct a
  wrong tick.
- [ ] Accept or change
  [decision 0011](../../../../docs/decisions/0011-a-test-drop-offs-note-is-kept-past-the-close.md),
  which is still "proposed": it keeps a test drop-off's note past the close.

## After you merge

- [ ] Watch **Deploy**: stage and its smoke test, then prod and its smoke test.
- [ ] Have ceramics staff set each existing clay body to Approved or Not approved. Each
  reads "Not set" until then.

## Decisions made

- **Branch:** used the session branch, not `feat/<run>`, because the session may push to no
  other branch.
- **Review model:** `review-lead` ran on a different model from the one its file names,
  because that one is not available to this account.
- **Note kept past the close:** wrote it as decision 0011, proposed, because decision 0007
  covers staff notes only.
- **Old code during a deploy or revert:** accepted that old code saving a drop-off drops
  its tick and note, and old code saving settings drops clay statuses. The window during a
  deploy is minutes long and staff can re-enter them.
- **Reviewer and skill wording:** left `.claude/` unchanged, because changing the reviewers'
  own rules is your call.

## Plan amendments

None.

## Deferrals and blockers

- **Reviewer and skill wording:** `.claude/agents/review/privacy-guardian.md` and
  `.claude/skills/prep/SKILL.md` don't list a test drop-off's note among what is never
  logged, nor decision 0011's exception to the close. Both updates are left for you.
- **Existing bug, not fixed or filed:** after the browser's Back button, the form's glaze
  choices stay hidden.
- **Optional polish:** in Settings, a clay body's Edit puts focus on "Approved" even when
  "Not approved" is chosen.

## Skipped for the environment

- **`sam validate` and `sam build`:** skipped because `sam` isn't installed; CI runs both.
  Run them with:
  `sam validate --lint -t infra/app.yaml && sam build -t infra/app.yaml`.
- **Manual QA:** not run. See [MANUAL_QA.md](MANUAL_QA.md).

## Integration gate

- Result: clean
- Failures found and fixed: none. The 3 `[awk]` guardrail tests that fail in this
  container are known (#68).
- Tests: 4473 passed, 3 failed (the `[awk]` cases); coverage 99.44% against the floor in
  `pyproject.toml`. `ruff`, `mypy` and `cfn-lint` were clean.

## Review summary

- Phase reviews: phases 1, 3 and 4 took one round and phase 2 took three; all APPROVED.
- Cold reviews (`review-lead`, `privacy-guardian`): clean for each phase and for the whole
  branch, with no BLOCK findings. Warnings: 3 in phase 1, 1 in phase 2, 1 in phase 3, none
  in phase 4 or on the whole branch.
- Pull request: no rounds recorded when this was written.
- Findings fixed: not tallied in the checkpoint. Phase 2's small review notes were fixed in
  phase 3, and the final reviews led to a documentation commit (`b55ef75`).

## Rollback

Before the merge, each phase is one commit on the branch, so one revert drops one unit
(a phase that others depend on has to be reverted after them):

```bash
git log --oneline origin/main..claude/admiring-allen-mxvnn4
git revert <sha>
```

After the merge, `main` holds the whole pull request as one squash commit; undo it with a
revert pull request. After a revert, old code that saves a drop-off drops its tick and
note, old code that saves any setting drops the clay statuses, and notes on closed
drop-offs stay stored with no page to see or remove them.

## Action items for you

- [ ] Tell ceramics staff about the new form question.
- [ ] Accept or change
  [decision 0011](../../../../docs/decisions/0011-a-test-drop-offs-note-is-kept-past-the-close.md).
  Its public note field is the riskiest change: the server refuses text shaped like an
  email address or phone number, but it can't catch a name and misses some written forms.
- [ ] After the merge, have each clay body's status set.
- [ ] Work through [MANUAL_QA.md](MANUAL_QA.md), on stage or locally, not on prod (except
  its last step, setting the clay statuses).
- [ ] Watch both smoke tests to the end.
- [ ] Update the wording in `.claude/agents/review/privacy-guardian.md` and
  `.claude/skills/prep/SKILL.md` to cover the test note and decision 0011's exception.
- [ ] Decide whether to file the Back button bug (glaze choices stay hidden); no issue was
  opened.
- [ ] Optional: have the clay body Edit focus follow the chosen status.
