# Phase 3: SnapStart for the form

> **Status:** [~] In progress

Closes #64.

**Do not merge this phase until Claude has applied phase 2's bootstrap update in AWS**
from the pull request's reviewed head and confirmed it (phase 2's Hand-off). Without
that update, stage's deploy is refused `lambda:PublishVersion` and rolls back. That is
safe, but nothing reaches production until the update is applied and **Deploy** runs
again (README, Admin actions).

## Required reading

- `CLAUDE.md`, the [plan's README](README.md), and
  [decision 0010](../../docs/decisions/0010-the-form-starts-from-a-snapstart-snapshot.md),
  all of it.
- `infra/app.yaml`: `FormFunction`, `FormIntegration`, `FormInvokePermission`, and
  `FunctionErrorsAlarm`, which counts the function's metric across all versions.
- `.github/workflows/deploy.yml` (Build, then Deploy, in both jobs) and
  `tests/repo/test_deploy_workflow.py`
  (`test_the_steps_run_in_order_and_the_mask_comes_before_any_aws_output`).
- `src/asmbly_ceramics/web/app.py`: `WebSettings` (`cookie_key`) and `WebServices`.
- `src/asmbly_ceramics/web/public.py`: the two reads of `_settings(request).cookie_key`
  (the submit's `sign(...)` and `received`'s `verify(...)`).
- `src/asmbly_ceramics/composition.py`: `build_form_services` reads `FORM_KEY` at
  start; `build_console_services` reads `SESSION_KEY` at start.
- `src/asmbly_ceramics/web/local.py`, `ports/secrets.py` (`Secrets`),
  `adapters/aws/secrets.py` (`SsmSecrets`, 5-minute cache, base64 and empty checks),
  `adapters/memory/secrets.py`, and `ports/errors.py` (`SecretsUnavailable` is an
  `Unavailable`; `SecretMissing` isn't).
- Tests: `tests/test_composition.py` (`len(web_settings.cookie_key) == 32` and the
  console's session-key line), `tests/web/conftest.py`, `tests/web/console/conftest.py`
  and `tests/web/test_security.py` (the `WebSettings` cases).
- `docs/runbooks/operations.md` ("Take the form offline at once", "Roll back a change",
  the alarm table), and `docs/runbooks/aws-bootstrap.md` step 6 (what rotating each key
  does).
- AWS's documentation, read on 9 December 2026:
  - "Improving startup performance with Lambda SnapStart": runtimes, limits, published
    versions only, pricing;
  - "Activating and managing Lambda SnapStart": states, container credentials, the
    14-day deletion for Java only;
  - "Handling uniqueness with Lambda SnapStart";
  - "Lambda SnapStart runtime hooks for Python": the 10-second restore limit;
  - SAM's `AWS::Serverless::Function`: `AutoPublishAlias`, `VersionDeletionPolicy`,
    and when a version is published;
  - "CloudFormation resources generated when AWS::Serverless::Function is specified"
    (`FormFunction.Alias`).
- The Lambda Web Adapter's README and v1.1.0 release notes: SnapStart support, the
  readiness check before the snapshot and again after a restore, the optional hooks
  this phase doesn't use.

## Goal

- Every deploy publishes a new version of the form function, in stage and prod. The
  HTTP API invokes the `live` alias, which points at it.
- SnapStart is on for that version **in prod only** (the maintainer's choice, decision
  0010's "SnapStart on prod only"). Stage keeps the same version, alias, integration
  and permission wiring without SnapStart, so each merge still exercises the version
  and alias deploy on stage before prod.
- A cold prod request restores the snapshot instead of starting Python, the app and the
  adapter.
- Only the live version exists after a deploy.
- The snapshot holds no key: the form reads `form-key` when a request needs it.
- The runbooks say what SnapStart changes for an operator.

## Files to create

None.

## Files to modify

| Path | Change |
| --- | --- |
| `infra/app.yaml` | `FormFunction`: `AutoPublishAlias: live`, `VersionDeletionPolicy: Delete`, `SnapStart` with `ApplyOn: !If [IsProd, PublishedVersions, None]`. `FormIntegration` and `FormInvokePermission` name `!Ref FormFunction.Alias`; `FormIntegration` `DependsOn: FormInvokePermission` |
| `.github/workflows/deploy.yml` | A step "Stamp the form's package" after Build, in both jobs |
| `tests/repo/test_deploy_workflow.py` | The new step's place and command |
| `tests/repo/test_app_template.py` | SnapStart, the alias, the deletion policy, the integration and permission on the alias |
| `src/asmbly_ceramics/web/app.py` | `WebSettings` without `cookie_key`; `WebServices.keys: Secrets` |
| `src/asmbly_ceramics/web/public.py` | `_cookie_key(request)` reads `FORM_KEY` through `WebServices.keys` |
| `src/asmbly_ceramics/composition.py` | The form reads no key at start; the console still reads its session key at start, but doesn't put it in `WebSettings` |
| `src/asmbly_ceramics/web/local.py` | The local form's `MemorySecrets` holds a `FORM_KEY`; `WebSettings` without `cookie_key` |
| `tests/test_composition.py`, `tests/web/conftest.py`, `tests/web/console/conftest.py`, `tests/web/test_security.py`, `tests/web/test_submit.py` (or wherever the received cookie is tested) | Follow the change; the new tests below |
| `docs/runbooks/operations.md` | SnapStart's notes |
| `docs/runbooks/aws-bootstrap.md` | Step 6: rotating `form-key` reaches every form instance within 5 minutes |
| `.implementation_plans/form-503s-cold-starts/README.md` | Phase 3's tracker row |

## Implementation details

### infra

**`FormFunction`** (after `ReservedConcurrentExecutions: 25`, from phase 1):

```yaml
      # Decision 0010: each deploy publishes a version and the API invokes the `live`
      # alias, in both environments. In prod only, Lambda snapshots the version's start
      # and a cold request restores the snapshot; stage runs the same version and alias
      # without SnapStart's cost. Only the live version is kept (old ones are deleted in
      # the update's cleanup, so their snapshots stop being charged). Reserved
      # concurrency covers every version.
      AutoPublishAlias: live
      VersionDeletionPolicy: Delete
      SnapStart:
        ApplyOn: !If [IsProd, PublishedVersions, None]
```

- `IsProd` is the template's existing condition (`AppEnv == prod`).

- No `AutoPublishAliasAllProperties`. The deploy's stamp (ci, below) changes the
  package on every deploy, so every deploy publishes.
- No `AWS_LWA_SNAPSTART_*` variable: decision 0010 uses no hook.
- No `ProvisionedConcurrencyConfig`.
- Ephemeral storage stays at the default 512 MB, which SnapStart allows.

**`FormInvokePermission`**: `FunctionName: !Ref FormFunction.Alias`. The SourceArn is
unchanged (`…:${ApiId}/*`). The FunctionName change replaces the permission: the new
one, on the alias, is created first, and the old one, on the function, is removed in
the cleanup.

**`FormIntegration`**:

```yaml
  FormIntegration:
    Type: AWS::ApiGatewayV2::Integration
    # The alias's permission exists before the API is pointed at the alias.
    DependsOn: FormInvokePermission
    Properties:
      ApiId:
        Fn::ImportValue: !Sub '${ProjectSlug}-${AppEnv}-api-id'
      IntegrationType: AWS_PROXY
      IntegrationUri: !Ref FormFunction.Alias
      PayloadFormatVersion: '2.0'
```

- `DependsOn` keeps the switch free of a window where the API can't invoke the form.
  The integration's update is in place (`apigateway:PATCH`, `ApisById`).
- The console's integration and permission stay on its function.
- The alarms stay as they are. `AWS/Lambda` metrics with only `FunctionName` count
  every version's invocations, so `function-errors` covers the alias.

**Rights:** phase 2's. The deploy checks them: a refusal names its action, and stage
rolls back by itself.

### ci

In both jobs of `deploy.yml`, right after **Build** and before **Compose check**:

```yaml
      # Decision 0010: SAM publishes a form version only when its package changes, so
      # every deploy's package carries its commit; the version then carries the deploy's
      # APP_VERSION, which the smoke test reads from /health through the alias.
      - name: Stamp the form's package
        if: steps.tip.outputs.tip == 'true'
        run: printf '%s\n' "${GITHUB_SHA::7} ${GITHUB_RUN_ID}.${GITHUB_RUN_ATTEMPT}" > .aws-sam/build/FormFunction/asmbly_ceramics/deployed-commit.txt
```

- Nothing reads the file; it only makes the package distinct.
- It holds a commit SHA and the run's ID and attempt, which are public. The run makes
  a rerun of the same commit publish too (review, 10 December 2026).
- It needs no credentials, and it runs before the AWS steps, so the step-order test
  sees it before the mask.

### app and web

The key move, so the snapshot holds no secret:

- `WebSettings` loses `cookie_key`, and with it the `COOKIE_KEY_MIN_BYTES` check.
- `WebServices` gains:

  ```python
  keys: Secrets  # FORM_KEY signs __Host-received; read per request (cached 5 minutes), never at start (decision 0010)
  ```
- `public.py`:

  ```python
  def _cookie_key(request: Request) -> bytes:
      """The form's cookie key, read when needed (decision 0010: never at start)."""
      key = _services(request).keys.get(SecretName.FORM_KEY)
      if len(key) < COOKIE_KEY_MIN_BYTES:
          raise SecretsUnavailable("SecretTooShort")
      return key
  ```

  The submit's `sign(...)` and `received`'s `verify(...)` call it in place of
  `_settings(request).cookie_key`. `COOKIE_KEY_MIN_BYTES` moves next to it.
- Failures go through the existing handlers:
  - `SecretsUnavailable`, an `Unavailable`, reaches the "try again" page (503). The
    `Secrets` adapter has already logged its code.
  - `SecretMissing` isn't an `Unavailable`. `public.py` catches it where the key is
    read, logs `form_key_missing` at ERROR with no value, and raises
    `SecretsUnavailable("SecretMissing")` so the person sees the same "try again" page.
    The `logged-errors` alarm fires.
  - Nothing is stored before the key is read on the received path. On the submit path,
    the key is read **before** the use case runs, so a missing key refuses the submit
    and leaves no drop-off without its ID page. The builder checks the order in
    `public.submit` and keeps it that way.
- `composition.build_form_services`:
  - passes `keys` (its `SsmSecrets`) into `WebServices`;
  - builds `WebSettings` without a key;
  - calls no AWS API. Its docstring says so, with decision 0010.
- `composition.build_console_services`: still calls `keys.get(SecretName.SESSION_KEY)`
  at start (the console has no SnapStart, so a missing key still fails its start), but
  discards the value. The console's routes already read it per request
  (`common.session_key`).
- `web/local.py`: `keys.set(SecretName.FORM_KEY, secrets.token_bytes(32))`, the same
  `keys` in `WebServices`, and `WebSettings` without `cookie_key`.
- Logging: no new line beyond `form_key_missing`, which carries `event` and `level`
  only.

Settled at prep (9 December 2026):

- `submit` reads the key inside its `try`, before the use case, so an unavailable or
  missing key re-renders the form with its fields, slots and token and the "try again"
  notice, as any other `Unavailable` does.
- `received` redirects before reading the key when there is no cookie.
- A short `form-key` logs `form_key_too_short` at ERROR (no value), like a missing one,
  so the `logged-errors` alarm fires.
- `build_console_services` keeps the 32-byte check on `session-key` that `WebSettings`
  used to make: a short key still fails the console's start (`ValueError`).
- `uuid.uuid4()` (`adapters/aws/records.py`) also reads the kernel's generator, which a
  restore reseeds; it goes on the Hand-off's grep list.
- The runbooks note that whether a SnapStart version can be published while the form is
  offline at reserved concurrency 0 is unconfirmed (if prod's deploy fails at the
  version then, put the concurrency back to 25 and run **Deploy** again), that the
  integration switch reaches the API through the stage's `AutoDeploy` within seconds,
  and that rotating `form-key` is best done at a quiet hour: for up to 5 minutes, an ID
  page opened right after a submit may go back to the form.

What needs no change, and why (decision 0010):

- `secrets.token_urlsafe` and the device cookie read the kernel's generator, which
  Lambda reseeds on restore. No `random` module use exists in `src/`.
- The boto3 clients open no connection at start, and the SDK's connections resume.
- Credentials come from Lambda's container credentials under SnapStart, and boto3
  refreshes them.
- `KeyHasher` reads `hash-key` on first use, never at start.
- `CurrentStudio` reads the studio on first use.

The builder confirms each of these with a grep and notes the result in the Hand-off.

### docs

`docs/runbooks/operations.md`:

- **"Take the form offline at once":** unchanged commands. One sentence: reserved
  concurrency is the function's, so `0` stops the `live` alias too.
- A new short section, **"The form's SnapStart versions"**:
  - **Check** (read only):
    - `aws lambda get-function-configuration --function-name asmbly-ceramics-<env>-form --qualifier live --query '[Version,SnapStart,State]'`
      shows a number and `State: Active`; prod shows `ApplyOn: PublishedVersions`,
      `OptimizationStatus: On`, stage `ApplyOn: None`, `OptimizationStatus: Off`;
    - `aws lambda list-versions-by-function --function-name asmbly-ceramics-<env>-form --query 'Versions[].Version'`
      shows `$LATEST` and one number.
  - **If prod's deploy fails at `FormFunctionVersion…`:** the snapshot's start failed (the
    version is `Failed`). The form's log group at that time shows the start's error.
    CloudFormation rolls back, and the alias keeps serving the previous version. Fix it
    and merge again.
  - **Restore times:** a Logs Insights query over the form's log group (read only;
    REPORT lines hold no personal data):

    ```
    filter @message like /Restore Duration/ | parse @message "Restore Duration: * ms" as restore | stats count(*), avg(restore), max(restore)
    ```
  - **Cost:** about $7.80 a month for prod while the version exists; stage has no
    snapshot and costs nothing extra. A
    hand-made version is never deleted by the stack: delete it with
    `aws lambda delete-function --function-name asmbly-ceramics-<env>-form --qualifier <n>`,
    a change, so run it only as a runbook step the maintainer asks for.
- **"Roll back a change":** one sentence: a revert publishes a new version from the
  reverted code. Old versions are gone, so pointing the alias back isn't a rollback
  path.
- **The `hash-key` row in the alarm table:** check its claim that rotating `hash-key`
  takes effect "as each of the form's instances is replaced". `KeyHasher` keeps the key
  once read, so with SnapStart a restore starts with no key, as a cold start did. The
  sentence stays true; add "(a restore from the snapshot counts as a cold start)".

`docs/runbooks/aws-bootstrap.md` step 6, `form-key`: "changing it only expires open ID
pages; every form instance uses the new key within 5 minutes (it is read per request,
cached for 5 minutes)."

## Tests

**`tests/repo/test_app_template.py`:**

- `test_the_form_starts_from_a_snapstart_snapshot_through_its_live_alias`:
  - `FormFunction` has `AutoPublishAlias == "live"`, `VersionDeletionPolicy ==
    "Delete"`, `SnapStart == {"ApplyOn": {"Fn::If": ["IsProd", "PublishedVersions",
    "None"]}}`, and no `ProvisionedConcurrencyConfig`;
  - `IsProd` is `AppEnv == prod`, so stage resolves to `None` and prod to
    `PublishedVersions`;
  - the console, mailer and close have no `SnapStart` and no `AutoPublishAlias`.
- `test_the_api_invokes_the_form_only_through_its_alias`:
  - `FormIntegration.IntegrationUri == {"Ref": "FormFunction.Alias"}` and its
    `DependsOn` holds `FormInvokePermission`;
  - `FormInvokePermission.FunctionName == {"Ref": "FormFunction.Alias"}`.
- Update `test_every_integration_is_a_lambda_proxy_to_this_stacks_own_functions` and
  `test_every_invoke_permission_is_for_api_gateway_on_this_api_only` to accept
  `FormFunction.Alias` for the form, and keep the console on `ConsoleFunction`.
- `test_no_web_adapter_snapstart_hook_is_configured`: no function's environment holds
  an `AWS_LWA_SNAPSTART_` variable.

**`tests/repo/test_deploy_workflow.py`:**

- `test_each_deploy_stamps_the_forms_package_with_its_commit`: both jobs have the step
  right after **Build**, with exactly that command, before the credentials step.
- The step-order test is updated with the new step's name.

**`tests/test_composition.py`:**

- `test_the_form_starts_without_calling_aws` (replaces the form-key `Stubber` response
  in the current test): `build_form_services` with `Stubber`s on all three clients and
  no responses added. It returns, and `assert_no_pending_responses` holds, so no call
  was made.
- `test_the_form_reads_its_cookie_key_when_a_request_needs_it`: with one
  `get_parameter` response for `form-key`, a request to `/drop-off/received` with no
  cookie makes no call (it redirects before any read). A request with a cookie makes
  exactly one call, and a second request within the cache makes none.
- The console's test still asserts that the session key is read at start, without
  `web_settings.cookie_key`.

**`tests/web/` (with the fakes):**

- `test_a_missing_form_key_refuses_the_submit_with_try_again_and_stores_nothing`:
  `MemorySecrets` without `FORM_KEY`. The submit answers the "try again" page (503).
  No drop-off, email or rate hit is stored. One `form_key_missing` ERROR line is
  logged, holding no value.
- `test_an_unavailable_form_key_shows_try_again_on_the_id_page`: the fake set to fail.
- `test_a_short_form_key_is_refused`: 16 bytes means the "try again" page.
- `test_the_received_cookie_still_round_trips`: the existing ID page test, through
  `WebServices.keys`.
- `test_websettings_holds_no_key`: `WebSettings` has no `cookie_key` field, and its
  `repr` is unchanged otherwise. This replaces the `cookie_key` cases in
  `test_security.py`.
- `tests/web/test_local.py` still passes: the local form signs and reads its cookie.

## Acceptance criteria

1. `FormFunction` publishes a version on every deploy behind the `live` alias in both
   environments, with SnapStart on in prod only, and keeps only that version (#64: "the chosen cold-start fix is in
   `infra/app.yaml`").
2. The HTTP API invokes only the `live` alias, and its permission is created before the
   integration switches.
3. Every deploy's form package carries its commit, so the alias serves that deploy's
   `APP_VERSION`; the smoke test's `/health` check passes.
4. Building the form's app calls no AWS API. `form-key` is read per request through
   `Secrets` and is never in `WebSettings`.
5. A missing, unavailable or short `form-key` shows "try again", stores nothing and
   logs no value.
6. The console, the mailer and the close are unchanged.
7. On prod after the merge, a cold form request logs `Restore Duration` and no
   `Init Duration`, and `OptimizationStatus` reads `On` (#64: "starts in well under the
   1.6 s average"). On stage, the live version's `SnapStart.ApplyOn` reads `None`.
8. The runbooks say how to check the versions, what a failed snapshot looks like, the
   restore query, and what rotating `form-key` now does.

## Verification

Before the pull request:

```bash
uv run ruff check . && uv run ruff format --check .
uv run mypy
uv run pytest --cov
uvx cfn-lint==1.57.1 infra/*.yaml
sam validate --lint -t infra/app.yaml && sam build -t infra/app.yaml
ls .aws-sam/build/FormFunction/asmbly_ceramics/   # the folder the stamp writes into exists
```

Checklists:

- [ ] `src/asmbly_ceramics/domain/` and `use_cases/` still import no `boto3`,
      `botocore`, `starlette` or `jinja2`. No domain change in this phase.
- [ ] No log line or error holds a key's value; `form_key_missing` holds none.
- [ ] No template or workflow holds an account ID, a secret or an address;
      `tests/repo/test_personal_data.py` passes.
- [ ] Only `deploy.yml`'s two jobs get AWS credentials, and the stamp step needs none.
- [ ] Phase 2's bootstrap update is confirmed applied (its Hand-off) before the merge.

After the merge, by the maintainer (all read only):

1. Both smoke tests pass. On stage, `health: ok` shows the alias serves the new commit
   (no snapshot is involved). On prod it shows more: the deploy only completes once the
   SnapStart version is `Active` (a failed snapshot fails the deploy and rolls back),
   so a passing smoke test shows the snapshot was taken and the published version
   answers through the alias with this deploy's commit. It can't show a cold restore:
   the smoke test may reach a warm environment.
2. For each environment,
   `aws lambda get-function-configuration --function-name asmbly-ceramics-<env>-form --qualifier live --query '[Version,SnapStart,State]'`
   shows a number and `Active`; prod shows `PublishedVersions` and `On`, stage `None`
   and `Off`. `list-versions-by-function` shows `$LATEST` and one number.
3. On stage, submit one made-up drop-off (a made-up name, an `example.org` address
   built for the test, and a photo of a pot or a blank card). It gets an ID, and its
   received email arrives. That shows the per-request key read works through the alias.
4. After an hour without use, open prod's form on a phone, then run the restore query
   (operations runbook). It shows at least one restore, and the REPORT lines show no
   `Init Duration` for the published version. The `logged-errors` alarm stays quiet,
   which shows the key read, the credentials and the AWS calls work after a restore.
5. After the **next** merge's deploy, `list-versions-by-function` on both environments
   still shows `$LATEST` and one number: the first deploy has no old version to delete,
   so only the second shows that deletion works. Two numbers means the cleanup's
   `DeleteFunction` on the old version was refused: read the stack's events for
   `DELETE_FAILED` (a leaked prod version costs about $7.80 a month).
6. The next morning, prod's first scan works. The `logged-errors` and `api-5xx` alarms
   stay quiet, which shows credentials don't expire in the snapshot. Over the first
   week, the restore query's average is under a second.

## Rollout

- **What is done:** the merge's **Deploy**, stage then prod. In each it:
  - updates the form function (SnapStart on in prod only);
  - publishes its first version. In prod, Lambda runs the form's start once and
    snapshots it; the deploy waits for `Active`, a minute or two;
  - creates the `live` alias and its invoke permission;
  - points the integration at the alias;
  - in the cleanup, removes the old permission. No old version exists yet.
- **Check:** Verification 1 to 3 on stage, then 1, 2, 4 and 6 on prod; 5 on both after
  the next merge.
- **Who confirms:** the maintainer, watching both smoke tests to the end.
- **Undo:** a revert pull request, merged on the maintainer's word. Its deploy points
  the integration back at the function, restores the old permission, turns SnapStart
  off and deletes the alias and the version (their policy is `Delete`), which stops
  the cache charge. Phase 1's concurrency and phase 2's rights stay.

  If stage's deploy fails instead (a refused right, a broken alias), CloudFormation
  rolls stage back by itself, and prod's job doesn't run. If prod's deploy fails at the
  snapshot, CloudFormation rolls prod back and the alias keeps serving the previous
  version; stage keeps the new code, which is safe since it runs without SnapStart.
  Read the error, fix it in a new pull request, or apply a missing right with a new phase-2-style bootstrap change.

## Admin actions

**Before the merge:** phase 2's bootstrap update applied by Claude, and
confirmed (phase 2's Admin actions and Hand-off). Nothing else.

## Hand-off

Built on branch `feat/form-503s-cold-starts` (10 December 2026); the rollout check waits
for the merge.

- [x] **The alias.** `FormFunction` has `AutoPublishAlias: live`,
      `VersionDeletionPolicy: Delete` and `SnapStart.ApplyOn: !If [IsProd,
      PublishedVersions, None]`. `FormIntegration` (`DependsOn: FormInvokePermission`)
      and `FormInvokePermission` name `!Ref FormFunction.Alias`; the console's stay on
      its function. Each deploy writes `deployed-commit.txt` into the form's built
      package ("Stamp the form's package", both jobs of `deploy.yml`), so every deploy
      publishes. Restore times: the Logs Insights query in the operations runbook's
      "The form's versions and SnapStart".
- [x] **The key.** `WebServices.keys: Secrets`; `public._cookie_key(request)` reads
      `SecretName.FORM_KEY` per request (5-minute cache), turns a missing key into
      `form_key_missing` and a short one into `form_key_too_short` (ERROR, no value),
      both `SecretsUnavailable`; a value that isn't base64 or is empty logs
      `form_key_unusable` (ERROR, its code only). `submit` reads it inside its `try`, before the use
      case; `received` reads it only when a cookie is present. `WebSettings` holds no
      key; `build_console_services` still reads `session-key` at start and refuses one
      under 32 bytes (`SESSION_KEY_MIN_BYTES`). A later public page (#9's kiln schedule)
      that signs anything reads its key the same way, never at start.
- [x] **Grep for "nothing unique or secret at start"** (`src/`, 10 December 2026): no
      `random` module use. Random values come from `secrets.token_urlsafe` /
      `token_hex` (`web/security.py`, `web/console/session.py`, `adapters/aws/photos.py`,
      `adapters/aws/keys.py`) and `uuid.uuid4()` (`adapters/aws/records.py`), all at
      request time and all from the kernel's generator, which a restore reseeds.
      `KeyHasher` reads `hash-key` on first use (`use_cases/keys.py`); `CurrentStudio`
      reads the studio on first use; `build_form_services` calls no AWS API
      (`tests/test_composition.py::test_the_form_starts_without_calling_aws`).
- [ ] After the next merge's deploy, both environments keep one numbered version
      (Verification 5), by the maintainer.
- [ ] Prod's first restore times and first week's average, with the date, so that
      decision 0010's "What has and has not been seen to work" can be updated (after
      the merge, by the maintainer).
