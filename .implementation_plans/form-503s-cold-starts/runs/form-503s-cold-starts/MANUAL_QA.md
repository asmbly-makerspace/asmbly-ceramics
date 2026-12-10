# Manual QA: Form 503s and cold starts

Manual acceptance steps for `feat/form-503s-cold-starts`, organized by story so each
check maps back to an issue (#64).

> **Automated coverage** already passed the integration gate: 3954 tests passed, coverage
> 99.35% (the floor is in `pyproject.toml`), nothing skipped. One test, not identified,
> failed once and then passed on two full reruns. The domain's rules are tested against
> the in-memory fakes. The steps below cover what a person should confirm on a phone and
> in AWS (read only) before and after the merge.

## Prerequisites

- Where: steps 1 to 4 run locally (`uv run uvicorn asmbly_ceramics.web.local:app --reload`,
  then http://127.0.0.1:8000/). Steps 5 to 20 run on stage (`ceramics-stage.asmbly.org`)
  and prod (`ceramics.asmbly.org`) and need the merge's deploy to have finished.
- Admin action first, by Claude, before the merge: phase 2's bootstrap update (the
  bootstrap runbook's "Later changes to the bootstrap stack"), confirmed in a pull request
  comment. Without it stage's deploy is refused `lambda:PublishVersion` and rolls back,
  so the steps for stage and prod would show nothing new.
- Accounts: none for the public form. AWS read-only commands use `AWS_PROFILE=asmbly`,
  region us-east-2, and never read a drop-off or a photo.
- Data: none to prepare. Step 15 makes one made-up drop-off.
- Made-up details only: a name like "Test Potter", an address at `example.org` (or your own
  inbox, to receive the email), and a photo of a blank card you took for the purpose.
- Devices: an iPhone or other phone, with a data connection (not the studio's Wi-Fi, if
  you can) and a desktop browser with developer tools.

---

## #64: The drop-off form answers 503 on a phone's first load, and nearly every scan is a cold start (phases 1, 2, 3)

1. Locally, open http://127.0.0.1:8000/favicon.ico, `/apple-touch-icon.png` and
   `/apple-touch-icon-precomposed.png` → each shows an image (the studio's mark), not a 404.
2. Locally, view the form's page source → the head links a `favicon.ico`, an `icon.svg`
   and an `apple-touch-icon.png`, each under `/static/branding/` with `?v=` and a version.
3. Locally, in the browser's developer tools network tab, reload the form → `/static/app.css`
   and `/static/upload.js` carry `?v=` in their address and a `Cache-Control` of
   `public, max-age=31536000, immutable`.
4. Locally, request `/favicon.ico` in the network tab → its `Cache-Control` is
   `public, max-age=604800`.
5. After the deploy, in the pull request or the **Deploy** run, confirm the stage job's
   smoke test passed, then the prod job's → both green, including its icon, cache and
   `/health` checks.
6. On stage, open the form on a phone and reload it → the page loads styled, no
   "Service Unavailable", and the browser tab or home-screen icon shows the studio's mark.
7. On stage, run `aws lambda get-function-concurrency --function-name asmbly-ceramics-stage-form`
   → `ReservedConcurrentExecutions` is 25.
8. On prod, run `aws lambda get-function-concurrency --function-name asmbly-ceramics-prod-form`
   → 25.
9. On stage, run `aws lambda get-function-configuration --function-name asmbly-ceramics-stage-form --qualifier live --query '[Version,SnapStart,State]'`
   → a version number, `ApplyOn: None` with `OptimizationStatus: Off`, and `Active`.
10. On prod, run the same command with `asmbly-ceramics-prod-form` → a version number,
    `ApplyOn: PublishedVersions` with `OptimizationStatus: On`, and `Active`.
11. On stage and prod, run `aws lambda list-versions-by-function --function-name asmbly-ceramics-<env>-form --query 'Versions[].Version'`
    → `$LATEST` and exactly one numbered version.
12. On stage, open `/health` in a browser → it shows `ok` and the version of the commit
    just deployed (the alias serves the new code).
13. On stage, open the form with the developer tools network tab open and the cache disabled,
    after the function has been idle for an hour or more → the page, stylesheet, script and
    icons all answer 200; none answers 503.
14. On stage, from a desktop browser, open `/favicon.ico` → an image with a long
    `Cache-Control`; open `/apple-touch-icon-precomposed.png` → the same image.
15. On stage, submit one made-up drop-off ("Test Potter", an `example.org` address, a blank
    card photo) → the page shows an ID like `AC-<n>` and its received email arrives. This
    shows the per-request key read works through the alias.
16. On stage, submit a seventh photo, or one over 10 MB, on the form → the page refuses
    it with its message and stores nothing (the limits are unchanged).
17. On prod, scan the studio's QR code with a phone that has not opened the form for an
    hour or more → the form loads on the first try, styled, with no 503 and no blank
    page, in well under the 2 s it took before.
18. On prod, run the access-log query from the operations runbook's "Reading the API's
    access log" (`filter status = "503" | fields requestTime, httpMethod, path, lambdaStatus | sort @timestamp desc`)
    for the time since the deploy → no new 503s. Then look at the log group's latest
    lines without a filter → each holds `requestTime`, `httpMethod`, `path`, `lambdaStatus`
    and the older fields, and none holds a query string, source address or user agent.
19. On prod, after step 17, run the restore query from the operations runbook's "The
    form's versions and SnapStart" over prod's form log group → at least one
    `Restore Duration`, and the REPORT lines for the published version show no
    `Init Duration`.
20. On stage, run the same restore query over stage's form log group → no
    `Restore Duration` (stage has the version and alias without SnapStart). The
    `logged-errors` alarm and the `api-5xx` alarm stay quiet on both.

---

## Automated re-run (optional)

```bash
uv run ruff check . && uv run ruff format --check .
uv run mypy
uv run pytest --cov
uvx cfn-lint==1.57.1 infra/*.yaml
sam validate --lint -t infra/app.yaml && sam build -t infra/app.yaml
```
