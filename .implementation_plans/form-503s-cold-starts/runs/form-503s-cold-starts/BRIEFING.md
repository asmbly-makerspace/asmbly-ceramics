# Offshore briefing: form 503s and cold starts

**Date:** 2026-12-10
**Result:** COMPLETE
**Run:** `form-503s-cold-starts` on `feat/form-503s-cold-starts` (worktree `.claude/worktrees/offshore-form-503s-cold-starts`; remove it after the merge with `git worktree remove .claude/worktrees/offshore-form-503s-cold-starts`)
**Pull request to main:** #65, green, ready for your review (not merged)
**Phases done:** 3 of 3 selected (3 in the plan)
**Merging deploys:** stage, then prod, through `deploy.yml` (smoke test after each). Closes #64.
**Environment:** uv ready, GitHub gh, jq yes, sam yes, AWS read access yes

> **Your next step:** review pull request #65, do the "Before you merge" items below, work
> through the by-story steps in `MANUAL_QA.md`, and merge when you're satisfied. The run
> never merges, never deploys and never runs the manual QA: all three are yours.
>
> If you started the run with `/loop`, stop the loop now (Esc, or "stop the loop"). Later
> fires do nothing, but there's no reason to keep them running.

---

## Run health

| Metric | Value |
| --- | --- |
| Total run time | 18h 3m wall clock (22:35Z to 16:38Z); the computer slept twice, so working time was less |
| Sub-agent retries | 2 (the computer slept twice; two agents were resumed) |
| Guardrail blocks | 0 |
| Phase review rounds | 3 (one per phase, as you asked) |
| Cold reviews | Per phase: skipped (whole branch only, as you asked). Final: fixed |
| Pull request rounds | 0 |
| Commits on the branch | 6 after the plan commit (target: phases 3 + 3 + pull request rounds 0 = 6, plus at most 4) |

## Phases

| Phase | Title | Status | Commit | Review rounds | Cold review | Time |
| --- | --- | --- | --- | --- | --- | --- |
| phase-1-concurrency-icons-caching-and-access-log | Form concurrency, icons, caching and the access log | Done | `8bc3a1d` | 1 | skipped (whole branch only) | 11h 5m (includes the sleeps) |
| phase-2-deploy-rights-for-versions-and-aliases | Deploy rights for Lambda versions and aliases | Done | `f3cd122` | 1 | skipped (whole branch only) | 2h 37m |
| phase-3-snapstart-for-the-form | SnapStart for the form | Done | `28e6a46` | 1 | skipped (whole branch only) | 37m |

## Before you merge

- [ ] Give Claude the go-ahead to apply the bootstrap change set from PR #65's head. Expected
  result: only a Modify of `ChangeOwnPolicy` in `asmbly-ceramics-bootstrap` (phase 2 adds the
  Lambda version and alias rights). Merging first makes stage's deploy roll back.

## After you merge

- [ ] Watch both smoke tests to the end: **Deploy** runs `asmbly-ceramics-stage`, then
  `asmbly-ceramics-prod`.
- [ ] Check the form's reserved concurrency is 25, the new access-log fields are present, and
  `Restore Duration` shows in prod's REPORT lines (SnapStart is on prod only).
- [ ] Set the three phases' tracker to `[x]` in the plan's README (phase 1's after-deploy
  checks: icons ok, concurrency 25, new log fields).

## Decisions made

- **Issue:** chose #64. See the checkpoint's `events`.
- **Cold start:** chose SnapStart for the form over other fixes because it costs about $16 a month. Decision 0010 is written as proposed. You then narrowed it to prod only; stage keeps the version and alias without SnapStart.
- **Bootstrap update:** chose to have Claude apply it, after the run, from the reviewed branch and before the merge, on your instruction. No by-hand step for you.
- **Pull requests:** chose one pull request for phases 1 to 3, with phase 3 its own commit, because offshore opens one pull request to main. A phase 3 merge without the bootstrap update fails safe on stage.
- **Review depth:** chose one review round per phase and cold reviews (`review-lead`, `privacy-guardian`) on the whole branch only, on your instruction, to save time.
- **Key events:** chose one key minimum in Secrets, with `hash_key_missing` and `hash_key_unusable` events, in the final review fixes.

## Plan amendments

None.

## Deferrals and blockers

None.

## Skipped for the environment

None.

## Integration gate

- Result: clean
- Failures found and fixed: none. One unidentified test failed once, then passed on two full reruns (flaky); worth an issue if it recurs.
- Tests: 3954 passed; coverage 99.35% against the floor in `pyproject.toml`

## Review summary

- Phase reviews: one round each for phases 1, 2 and 3.
- Cold reviews (`review-lead`, `privacy-guardian`): whole branch only. `review-lead` APPROVED (0 BLOCK, 4 WARN); `privacy-guardian` CLEAR (0 BLOCK, 0 WARN). Fixed.
- Pull request: no rounds yet; green.
- Findings fixed: 6. Answered without a change: 0. Deferred: 0.

Note: phase 1's commit subject uses `fix(...)`, not `feat(...)`; the squash is otherwise as planned.

## Rollback

Before the merge, each phase and each pull request round is one commit on the branch, so
one revert drops one unit:

```bash
git log --oneline origin/main..feat/form-503s-cold-starts
git revert <sha>
```

After the merge, `main` holds the whole pull request as one squash commit; undo it with a
revert pull request, and, if it deployed, follow the undo in the plan's Rollout.

If the branch has far more commits than the target in Run health, a squash step was
skipped (see "Squash recipe" in the offshore skill).

## Action items for you

- [ ] Before you merge: give Claude the go-ahead to apply the bootstrap change set from PR #65's head (expected: only a Modify of `ChangeOwnPolicy`); merging first makes stage's deploy roll back.
- [ ] Review PR #65, work through `MANUAL_QA.md`, and merge when ready.
- [ ] After you merge: watch both smoke tests; check reserved concurrency 25, the new access-log fields and Restore Duration in prod's REPORT lines; set the phases' tracker to `[x]`.
- [ ] The worktree `.claude/worktrees/offshore-form-503s-cold-starts` can be removed after the merge (`git worktree remove <path>`).
