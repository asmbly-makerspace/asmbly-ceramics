# Form 503s and cold starts: implementation plan

**Created:** 2026-12-09

## Overview

The public drop-off form sometimes answers **503**, and its first load takes about 2 s
almost every time someone scans the studio's QR code (#64, a bug, used here as the
plan's story). This plan is a bug fix in three phases rather than a single `/bug-fix`
run, for two reasons. The cold-start fix needs a decision record. And one phase needs
a change to the bootstrap's deploy rights, which Claude applies from the reviewed pull
request before it merges.

What was found on 9 December 2026, read only, against `asmbly-ceramics-prod`
(us-east-2):

- **The 503s are Lambda throttles.** `FormFunction` has `ReservedConcurrentExecutions: 5`
  (`infra/app.yaml`). Behind the Lambda Web Adapter, one execution environment serves
  one request at a time. A phone's first load sends about six requests in parallel:
  - the page, `/static/app.css` and `/static/upload.js`;
  - the three icons iOS asks for on its own, `/favicon.ico`, `/apple-touch-icon.png`
    and `/apple-touch-icon-precomposed.png`, which all answer 404 today.

  When the form is cold, those requests need more than 5 environments at once, so
  Lambda throttles the rest and API Gateway answers 503 in about 15 ms. There were 85
  503s in 30 days, with throttles on 15 and 27 November and 1, 2, 6 and 8 December
  (UTC). The latest burst was on 9 December at 16:49 UTC: three cold 404s and three
  503s in the same millisecond. No function errors and no timeouts were logged.
- **Nearly every scan is cold.** 750 of about 4,000 form invocations in 30 days were
  cold starts. Init averaged 1.6 s and took up to 2.4 s. The form is used a few times a
  day, hours apart.
- **The access log can't name the file.** It records `requestId`, `routeKey` (always
  `$default` for the form), `status`, `responseLength` and `integrationLatency`. It
  has no path, method, time, or Lambda status.
- The console hit its reserved 25 on 23 November loading thumbnails (59 throttles).
  That is out of scope here (see Out of scope).
- The account has 1,000 concurrent executions, 910 unreserved. Both environments' form
  functions run `python3.14` on arm64 with 2 GB and the Web Adapter's layer 30
  (v1.1.0, which supports SnapStart), with SnapStart off.
- `/static` files are served with `Cache-Control: public, max-age=3600`, and the pages
  already link them with `?v=<version>`.

The outcome:

- **Phase 1** stops the 503s: the form gets 25 reserved environments, real icons
  answered with long cache headers, a year's cache on versioned static files, and an
  access log that names the path, method, time and Lambda's status.
- **Phase 2** gives the bootstrap's execution role the Lambda version and alias rights
  that SnapStart needs.
- **Phase 3** publishes a version of the form on every deploy behind a `live` alias in
  both environments, and turns on SnapStart for it in prod only (the maintainer's
  choice), so a cold prod request restores a snapshot instead of starting Python. Stage
  exercises the version and alias deploy without SnapStart's cost.

[Decision 0010](../../docs/decisions/0010-the-form-starts-from-a-snapstart-snapshot.md)
(proposed, written with this plan) records the choice and the options that lost:
provisioned concurrency, a scheduled warm-up, a shorter init, and Lambda Web Functions.

## Domain model

No entity, state, rule or port changes. Drop-offs, loads, kilns, firing types, glaze
types, rejection reasons and the studio's settings stay as they are. The form's limits
(1 to 6 photos, 10 MB each, 10 submissions per device in 10 minutes, the per-address,
per-recipient and daily limits) stay in `domain/limits.py`, unchanged. The reserved
concurrency is a capacity setting of the function, not a studio setting: staff don't
manage it, and no story calls it one.

What changes at the edges:

- **Pages (web):**
  - the form's app answers three root icon paths;
  - every page's head links the icons;
  - static files get a year's cache;
  - the form reads its cookie key per request through the existing `Secrets` port
    (`ports/secrets.py`) rather than at start, so a SnapStart snapshot holds no key.
    `WebServices` gains that port and `WebSettings` loses `cookie_key`.

  No route decides a rule.
- **Ports:** none new and none changed. `Secrets` keeps its contract and its 5-minute
  cache, with `SsmSecrets` and the in-memory fake behind it.
- **Infrastructure:** the form function's reserved concurrency, SnapStart (prod
  only), its `live` alias, and the HTTP API's access-log format and integration target. The execution
  role gets version and alias rights.

Room to grow: the kiln schedule (#9) would be a public page on the form's function. It
gets the icons, the cache headers and the SnapStart start for free, with no change to
this plan's pieces. A glaze log would be a console feature and is untouched.

## Stories

Legacy mode: #64 is a bug, not a story of epic #1, so the phase documents carry no
frontmatter.

| Story | Title | Phases |
| --- | --- | --- |
| #64 | The drop-off form answers 503 on a phone's first load, and nearly every scan is a cold start | 1, 2, 3 |

Only the pull request that lands phase 3 says `Closes #64`. Earlier ones say `Refs #64`.

## Phase tracker

| Phase | Title | Domain | Size | Status |
| --- | --- | --- | --- | --- |
| [1](phase-1-concurrency-icons-caching-and-access-log.md) | Form concurrency, icons, caching and the access log | web, infra, docs | L (~600) | [~] In progress |
| [2](phase-2-deploy-rights-for-versions-and-aliases.md) | Deploy rights for Lambda versions and aliases | infra | S (~90) | [~] In progress |
| [3](phase-3-snapstart-for-the-form.md) | SnapStart for the form | app, web, infra, ci, docs | L (~500) | [~] In progress |

## Dependencies

- Phase 1 depends on nothing.
- Phase 2 depends on nothing.
- Phase 3 depends on phases 1 and 2:
  - on phase 1 for the form's reserved concurrency of 25 and the files it shares
    (`infra/app.yaml`, `web/app.py`, `tests/repo/test_app_template.py`,
    `docs/runbooks/operations.md`);
  - on phase 2 for the execution role's rights, **and on Claude having applied
    phase 2's bootstrap update in AWS before the merge** (see Admin actions).
- No other plan, issue or repository is needed.

## Parallelism

- **Phases 1 and 2: parallel-safe.** Phase 1 writes `infra/app.yaml`, `src/asmbly_ceramics/web/`
  (`app.py`, `security.py`, `templates/base.html`, `static/branding/`),
  `scripts/make_icons.py`, `scripts/smoke.py`, `tests/web/`, `tests/scripts/`,
  `tests/repo/test_app_template.py` and `docs/runbooks/operations.md`. Phase 2 writes
  `infra/bootstrap.yaml` and `tests/repo/test_bootstrap.py`. They share no file and no
  AWS resource, apart from this README's tracker, a trivial conflict.
- **Phase 3** runs after both.

## Admin actions

1. **Claude applies phase 2's bootstrap update.** After the pull request carrying
   phase 2 is green and reviewed, and **before it merges**, Claude runs
   [the bootstrap runbook's "Later changes to the bootstrap stack"](../../docs/runbooks/aws-bootstrap.md#later-changes-to-the-bootstrap-stack)
   with `--profile asmbly` from a checkout of the pull request's reviewed head commit:
   make the change set, check it, execute it.
   - Expected change set: one `Modify` of `ChangeOwnPolicy`
     (`asmbly-ceramics-cfn-exec-change`), `Replacement: False`, and nothing else.
     Anything else: Claude deletes the change set and stops.
   - Why not in a merge: the execution role and the deploy roles can't change their own
     rights, and nothing in a merge deploys the bootstrap stack (decisions 0002 and
     0003).
   - Where and how: in an ordinary session with the maintainer (never the `/offshore`
     run, whose guardrails block it), on the maintainer's word there, with `--profile asmbly --region us-east-2` on
     every command. First bring the branch up to date with `main` and check
     `git diff origin/main -- infra/bootstrap.yaml` shows only phase 2's lines; note the
     applied SHA and merge with `--match-head-commit`. Report the change set's
     `Action`/`LogicalResourceId`/`Replacement` table (no ARNs) and the check in a pull
     request comment.
   - One pull request carries phases 1 to 3: if stage still refuses phase 3, phase 1's
     fix doesn't reach prod either until a follow-up lands, and a revert removes all
     three.
   - If the merge happens without it, stage's deploy is refused
     `lambda:PublishVersion` and rolls back by itself. Prod's job never runs, and the
     live app stays as it was. The fix is to apply this update, then run **Deploy** on
     `main` by hand.
2. **Telling ceramics staff:** nothing to tell. The form looks the same apart from a
   tab and home-screen icon. The console is unchanged.

**Infrastructure clearance:** passed.

- Every change is in `infra/app.yaml`, which a merge deploys, or `infra/bootstrap.yaml`,
  which the runbook's section applies (here, Claude, at the maintainer's request).
- The new rights are tag-conditioned (`aws:ResourceTag/Project`) on
  `asmbly-ceramics-*` function names, and each Lambda action is listed under
  `aws:ResourceTag` in Lambda's ABAC support.
- No new resource name: the alias is `live` under the form function, and versions are
  numbered by Lambda.
- No secret, account ID or address is added. The one by-hand step is item 1, with its
  reason.

## Rollout

One pull request carries phases 1 to 3 (the maintainer's choice).

1. **Phase 2's bootstrap update, before the merge.** Claude applies it from the pull
   request's reviewed head (Admin action 1). A merge deploys nothing of it.
   - Check: the change set is only the expected `Modify`; afterwards the stack is
     `UPDATE_COMPLETE`, and the live `ChangeOwn` equals the template's (phase 2's
     Verification).
   - Undo: apply the same runbook section from the base commit (or, after the merge,
     revert and apply from the new `main`). The rights are unused until phase 3's alias
     is deployed; once it is, undo phases 1 and 3 first.
2. **The merge.** **Deploy** updates stage, then prod, with phases 1 and 3 together:
   the form's reserved concurrency of 25, the icons, the cache headers and the access
   log, then the form's first SnapStart version on prod (stage gets the published
   version and `live` alias without SnapStart) with the HTTP API moved to the `live`
   alias.
   - Check:
     - each smoke test, including its icon and cache checks and the `/health` version
       check that shows the alias serves the new commit;
     - `aws lambda get-function-concurrency --function-name asmbly-ceramics-<env>-form`
       shows 25, and the access log's next lines carry `path`, `httpMethod`,
       `requestTime` and `lambdaStatus`;
     - on prod, `aws lambda get-function-configuration --function-name asmbly-ceramics-prod-form --qualifier live`
       shows `SnapStart.OptimizationStatus: On`, and the form's log shows
       `Restore Duration` on cold requests;
     - `list-versions-by-function` shows `$LATEST` and one numbered version.
   - Undo: one revert pull request, which removes all three phases' app changes: it
     puts back 5 and the old log format, the icons go back to 404, the integration
     returns to the function and SnapStart goes off; CloudFormation removes the alias
     and the version. Then, if wanted, undo the bootstrap update as in step 1.
   - If stage refuses phase 3 (a right phase 2 left out), stage rolls back and prod's
     job doesn't run, so phase 1's fix doesn't reach prod either until a follow-up
     pull request lands.

Staff are not told. The maintainer watches both smoke tests to the end, as for every
deploy.

## Related work

- **#64**: the problem this plan fixes, used as its story.
- **[harden-outgoing-email](../harden-outgoing-email/README.md)** (done): it touched
  the same form function's rate limits and `infra/app.yaml`'s alarms. This plan
  leaves both alone, and the `api-5xx` alarm stays.
- **Open dependency pull requests #61, #62, #63, #41** (Dependabot): they rewrite
  `uv.lock` or the workflows' action pins. This plan adds no dependency (Pillow is
  already one) and touches `.github/workflows/deploy.yml` only in phase 3, so a rebase
  is all a collision would need.
- **The console's thumbnail throttles** (23 November): not in this plan. See Out of
  scope.

## Out of scope

- **The console's reserved concurrency and its thumbnail bursts.** #64 approves only
  the form's change. The console stays at 25 and without SnapStart (decision 0010 says
  why). A follow-up issue can size it if staff see throttled thumbnails.
- **The server-side rate limit** of 10 submissions per device in 10 minutes, and the
  API stage's throttles: unchanged.
- **Inlining the stylesheet or the script into the page** to cut the first load's
  requests. It would need CSP hashes, and SnapStart makes it unnecessary.
- **A CDN, provisioned concurrency, a scheduled warm-up, Lambda Web Functions:**
  considered and turned down in decision 0010.
- **SnapStart for the mailer and the close:** nobody waits on them.

## Security

- **Personal data:** no new field is stored, shown, logged or sent.
  - The access log gains the request's path. The app's paths hold drop-off IDs
    (`AC-12`), load and note IDs, catalog item IDs and photo numbers (1 to 6), never a
    person's details. A query string (the staff sign-in callback's `code`, for one)
    isn't part of `$context.path`.
  - The log still holds no source address, user agent, query string, authorizer field,
    or AWS's integration error text. A test pins the exact set of fields.
  - A path someone types by hand is logged as they typed it, as a 404, just as uvicorn
    would. The app itself never puts personal details in a URL.
- **Photos:** untouched. The bucket stays private. The icons are drawn from the brand
  (the studio's mark and colours) by a script, and no photo is committed;
  `tests/repo/test_personal_data.py` allows images only under a `branding` folder.
- **The public form:** every check stays on the server, unchanged. The reserved
  concurrency rises from 5 to 25, so up to 25 requests can be served at once; the
  rate limits, the daily email cap and the API stage's throttles still bound abuse.
- **Who can open the console:** unchanged. Every console request still checks the
  token and the `ceramics` group.
- **Email:** unchanged.
- **Secrets:**
  - With SnapStart, the form reads `form-key` per request (5-minute cache), not at
    start, so the snapshot holds no key and rotation still reaches every instance
    within 5 minutes.
  - The snapshot holds no request: Lambda takes it at publish, before any traffic.
- **AWS:** the execution role gains read and alias rights on its own tagged functions
  only. It gains no `Put*ProvisionedConcurrencyConfig` (a standing cost) and no right
  over another project. The deny statements, the boundaries and the deploy roles'
  trust are unchanged.
