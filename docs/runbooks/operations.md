# Operations: the app stacks

The app's stacks, `asmbly-ceramics-stage` and `asmbly-ceramics-prod`, come from
`infra/app.yaml` and change only through a merge to `main` and its **Deploy** run
(`.github/workflows/deploy.yml`). This runbook says what a merge does, how to roll one
back, and the few steps the maintainer takes by hand. Run a by-hand step only when the
maintainer asks for it, in the conversation, for that step; they need his own
credentials (`AWS_PROFILE=asmbly`, us-east-2), since the deploy roles can't do them.

Never read a drop-off's details or photos with the CLI. Counts and names only.

## What a merge deploys

1. **Deploy stage**: builds the functions (`sam build`), checks the built mailer
   composes every email (`scripts/compose_check.py`), stamps the form's package with
   the commit and run so a new form version is published behind its `live` alias
   (decision 0010), deploys `asmbly-ceramics-stage`,
   then runs `scripts/smoke.py` against `https://ceramics-stage.asmbly.org`.
2. **Deploy prod**: the same against `asmbly-ceramics-prod` and
   `https://ceramics.asmbly.org`, only after stage's smoke test passed.

Only the newest commit on `main` deploys: an older run notices a newer commit and
stops with "A newer commit is on main; it deploys itself." The run's summary shows each
environment's site, version and smoke result. Check: both smoke tests pass, and
`/health` shows the merge's short commit.

The smoke test never submits a drop-off and never sends an email. It prints S3's answer
to an oversized upload (the first run settles what that answer is).

## What to check on stage after a merge

The smoke tests don't open a load or a note. After a merge that changes loads, the
firing log or notes, walk this on stage (`https://ceramics-stage.asmbly.org/console`)
with made-up drop-offs only, before staff rely on prod:

1. A load page and the settings page open. A load started with a made-up drop-off can
   start firing and be marked fired; its emails are queued as before.
2. A test load with no drop-offs starts, fires with no email, takes a firing record, and
   has its fired time corrected; the load's history shows each change.
3. Settings › Kilns takes a kiln's counts; a made-up load fired afterwards suggests the
   next firing numbers. The firing log filters to tests, and its CSV opens in a
   spreadsheet.
4. A note with a glaze type, a clay body and a ruling is written on a load, edited and
   removed. The notes search finds it by glaze type, and the firing log's notes column
   counts it.
5. Settings › Clay bodies takes a status for one clay body: the change history names the
   clay, the old and new status, and who, and the status shows beside its name in a
   note's tags and in the notes search.

**Undo:** revert, as below. Event and note items already written stay in the table,
unread. A revert that predates the studio's new lists drops them on the next settings
save; staff set any they changed again. So does one that predates the clay bodies'
statuses (#79) with every status.
A revert that predates test drop-offs (#77) drops a drop-off's tick and note when the old
code saves it (puts it in a load, fires, rejects or closes it). A closed drop-off isn't
saved again, so its note stays in the table, with no page to see or remove it until the
feature is back.

## Roll back a change

**Do:** open a pull request that reverts the change, and merge it on the maintainer's
word. Its **Deploy** run puts the previous version back.
**Check:** both smoke tests pass, with the revert's commit in `/health`.
**Undo:** revert the revert.

A revert publishes a new version of the form from the reverted code. The form's old
versions are deleted at each deploy (decision 0010), so pointing its `live` alias back
isn't a rollback path. A revert of the change that put the form behind its `live` alias
can answer a few 5xx while it deploys: the API's integration can move back to the bare
function before CloudFormation has put back the permission that lets API Gateway call it.

The table and the photo bucket are never deleted by a deploy (`Retain`), so a rollback
loses no data. A revert of the pull request that added `deploy.yml` itself (phase 7)
removes the workflow, so no Deploy runs after it and the stacks stay as they are: take
the form offline (below) instead.

## Take the form offline at once

When the form must stop taking drop-offs now (abuse, a leak, a bad deploy that a revert
can't fix quickly). Reserved concurrency is the function's, so `0` stops its `live`
alias too:

**Do:** `aws lambda put-function-concurrency --function-name asmbly-ceramics-<env>-form --reserved-concurrent-executions 0`,
then set the GitHub environment `<env>`'s variable `FORM_OFFLINE` to `true`.
**Check:** `curl -s -o /dev/null -w '%{http_code}\n' https://<site>/health` no longer
answers 200 (API Gateway can't invoke the function; note the code it gives), and
`https://<site>/console/health` still does: the console has its own function, health
check and stylesheet (every `/console` path goes to it), so staff keep working.
**Undo:** `aws lambda put-function-concurrency --function-name asmbly-ceramics-<env>-form --reserved-concurrent-executions 25`,
then delete the variable `FORM_OFFLINE` (or set it to anything but `true`); check
`/health` answers 200.

While `FORM_OFFLINE` is `true`, each **Deploy**'s smoke test for that environment runs
only the console's checks and then checks the form's `/health` is *not* 200
(`scripts/smoke.py --form-offline`); without the variable, the smoke test fails at its
first check, `health`, on every deploy. Forgetting to delete it after the undo fails the
next smoke test at `form-offline`, which is how it is noticed. Whether a **Deploy** puts it back to 25 isn't known yet
(every deploy updates the function): the smoke test's `form-offline` check fails if
it did. While the form is meant to stay offline, check after each Deploy with
`aws lambda get-function-concurrency --function-name asmbly-ceramics-<env>-form` and set
it to 0 again if it changed. The first time on stage settles it; write the answer here.
A deploy that changes the form's `ReservedConcurrentExecutions` in `infra/app.yaml`
does set it again, and so brings an offline form back: don't merge one while the form
is offline.

Whether a prod deploy can publish the form's SnapStart version while its concurrency is
0 isn't known yet. If prod's deploy fails at `FormFunctionVersion…` while the form is
offline, that may be why: once it is safe to bring the form back, do the undo above,
then run **Deploy** again. Write the answer here the first time it happens.

The mailer keeps sending emails already queued. To stop it too, do the same for
`asmbly-ceramics-<env>-mailer`; the stream keeps its records for 24 hours, and the
mailer sends them if it's back within that time. After that the emails stay pending
until staff send them again from the console (phase 8).

## The form's versions and SnapStart

Each deploy publishes a version of the form function, and the HTTP API invokes its
`live` alias, in both environments. SnapStart is on in prod only (decision 0010): a
cold prod request restores a snapshot of the form's start instead of starting Python.
Stage runs the same version and alias without SnapStart.

**Check** (read only):

- `aws lambda get-function-configuration --function-name asmbly-ceramics-<env>-form --qualifier live --query '[Version,SnapStart,State]'`
  shows a number and `Active`; prod shows `ApplyOn: PublishedVersions` and
  `OptimizationStatus: On`, stage `ApplyOn: None` and `OptimizationStatus: Off`.
- `aws lambda list-versions-by-function --function-name asmbly-ceramics-<env>-form --query 'Versions[].Version'`
  shows `$LATEST` and one number.

**If prod's deploy fails at `FormFunctionVersion…`:** the snapshot's start failed (the
version is `Failed`). The form's log group at that time shows the start's error.
CloudFormation rolls back, and the alias keeps serving the previous version. Stage
keeps the new code, which runs without SnapStart. Fix it and merge again.

**Restore times:** a Logs Insights query over prod's form log group (read only; REPORT
lines hold no personal data):

```
filter @message like /Restore Duration/ | parse @message "Restore Duration: * ms" as restore | stats count(*), avg(restore), max(restore)
```

The integration's switch to the alias, and any later change to it, reaches the API
through the stage's `AutoDeploy`, within seconds of the stack's update.

**Cost:** about $7.80 a month for prod while its version exists; stage has no snapshot
and costs nothing extra. A version someone made by hand is never deleted by the stack:
delete it with `aws lambda delete-function --function-name asmbly-ceramics-<env>-form --qualifier <n>`,
a change, so run it only as a runbook step the maintainer asks for. Never leave out
`--qualifier`: without it the command deletes the whole function. **Check:**
`list-versions-by-function` (above) shows `$LATEST` and the live number only.
**Undo:** none; the stack's next deploy publishes a new version anyway.

## If the first create of a stack fails

A first create that is refused (a right the bootstrap lacks, decision 0003's
fail-closed cases) rolls back to `ROLLBACK_COMPLETE`. That stack can't be updated, only
deleted, and the deploy roles have no `cloudformation:DeleteStack` and no import. The
rollback keeps the table and the bucket (`Retain`), whose fixed names make the next
create fail too. So the maintainer recovers by hand, with his own credentials, one step
at a time as he asks for it. The examples are stage; prod is the same with `prod`.

### 1. Read why it failed

**Do:** `aws cloudformation describe-stack-events --stack-name asmbly-ceramics-stage --query "StackEvents[?ResourceStatus=='CREATE_FAILED'].[LogicalResourceId,ResourceStatusReason]"`
and `aws cloudformation describe-stacks --stack-name asmbly-ceramics-stage --query "Stacks[0].StackStatus"`.
**Check:** the status is `ROLLBACK_COMPLETE`, and the events name the refused resource.
**Who confirms:** the maintainer. **Undo:** none: read only.

### 2. Check the retained table and bucket are empty

**Do:** `aws dynamodb scan --table-name asmbly-ceramics-stage-records --select COUNT` and
`aws s3api list-objects-v2 --bucket <the photo bucket> --max-keys 1 --query KeyCount`.
**Check:** `Count: 0` and `0`. A first create stores nothing; if either isn't empty,
stop and write it up: nothing below runs.
**Who confirms:** the maintainer. **Undo:** none: read only, counts only.

### 3. Delete the failed stack

**Do:** `aws cloudformation delete-stack --stack-name asmbly-ceramics-stage`, then
`aws cloudformation wait stack-delete-complete --stack-name asmbly-ceramics-stage`.
**Check:** `describe-stacks` says the stack doesn't exist.
**Who confirms:** the maintainer. **Undo:** none needed: it held nothing; the next
Deploy creates it again.

### 4. Delete the empty table and bucket

Only after step 2 found both empty.

**Do:** `aws dynamodb update-table --table-name asmbly-ceramics-stage-records --no-deletion-protection-enabled`,
`aws dynamodb delete-table --table-name asmbly-ceramics-stage-records`, then
`aws s3api delete-bucket --bucket <the photo bucket>`.
**Check:** `describe-table` and `head-bucket` say they don't exist.
**Who confirms:** the maintainer. **Undo:** none needed: both were empty; the next
create makes them again.

### 5. Fix the cause

**Do:** a reviewed pull request: to the bootstrap (then deployed by
[Later changes to the bootstrap stack](aws-bootstrap.md#later-changes-to-the-bootstrap-stack)), or to `infra/app.yaml`.
**Check:** its checks are green and it is merged on the maintainer's word.
**Who confirms:** the maintainer. **Undo:** revert that pull request.

### 6. Run Deploy again

**Do:** run **Deploy** (a merge to `main`, or by hand on `main`).
**Check:** the change set is all `Add`, and the smoke test passes.
**Who confirms:** the maintainer. **Undo:** [roll back](#roll-back-a-change).

### When the API's tags were refused

When decision 0003's API fallback applies (an integration, route or stage refused on
the API's tags), steps 1 to 4 are the same; then:

**Do:** recreate the stack by hand with rollback disabled (`sam deploy --disable-rollback`,
passing the execution role), so it stops at `CREATE_FAILED` with its API kept, and read
the API's ID from the stack's resources. The fix (step 5) is then the reviewed bootstrap
change that allows that ID, and the next **Deploy** updates the stack in place (a stack
whose create failed with rollback disabled can be updated). It isn't deleted again,
since a new API would have a new ID.
**Check:** the next Deploy's smoke test passes.
**Who confirms:** the maintainer. **Undo:** delete the stack and its empty table and
bucket (steps 3 and 4).

## Remove an environment

**Do:** `aws cloudformation delete-stack --stack-name asmbly-ceramics-<env>`, then
`aws cloudformation wait stack-delete-complete --stack-name asmbly-ceramics-<env>`.
**Check:** `describe-stacks` says the stack doesn't exist.
**Undo:** run **Deploy** again; it creates the stack and finds the retained table and
bucket in the way (see [the failed first create](#if-the-first-create-of-a-stack-fails)), so decide about them first.

The table and the bucket stay after the stack is gone, with any personal details and
photos in them, until they are deleted on purpose. Delete them only if the data is
truly not wanted: `aws dynamodb update-table --table-name asmbly-ceramics-<env>-records --no-deletion-protection-enabled`,
`aws dynamodb delete-table --table-name asmbly-ceramics-<env>-records`, then empty and
delete the photo bucket. Nothing in the workflow deletes data.

The same holds when a change replaces the table or the bucket (a new `TableName`, key
schema or `PhotoBucketSuffix`): the old one is retained, still holding what it held,
and #7's deletion doesn't reach it. Delete it by hand once its data has moved or closed.
Point-in-time recovery keeps a closed drop-off's details for up to 7 days more
(decision 0002), and the table's stream holds each change for 24 hours.

## When an alarm fires

Each alarm's name says the environment (`asmbly-ceramics-<env>-<name>`). Read the logs
by drop-off ID only; never open a drop-off's details with the CLI.

| Alarm | Look at | Then |
| --- | --- | --- |
| `email-failures` | the mailer's log group, `email_failed` lines: the drop-off's ID and the SES error code | staff use "Try sending again" in the console (phase 8) once the cause is fixed; a refused address is the person's to correct |
| `email-volume` | the mailer's log group, `email_sent` lines and `email_unrecorded` lines with `outcome` `sent` (each a drop-off's ID and `kind`), and the form's, `drop_off_submitted` and `drop_off_refused` lines | ready emails just after a fired load are normal (a full load sends up to 48 at once); a flood of `received` emails means the form is being abused: staff can lower "Received emails a day, at most" in Settings › Emails and pickup, and the maintainers look in the form's log for `drop_off_refused` with `reason=daily_cap` (WARNING). The cap counts every attempt of the last 24 hours, so a number at or below that count refuses the next at once. A lowered number trims the day's counted attempts to that many at the first attempt counted while it is lowered (not when it is saved), so setting it back to 300 after one has arrived forgets the flood and lets up to 300 more in within the same 24 hours. The alarm counts the mailer's sends only (not the console's test email) per clock hour, so a burst that straddles the hour can stay under 100 in each |
| `logged-errors` | the form's, the console's and the mailer's log groups, `level` `ERROR` lines: the event and `error_code` | a code that names AWS (`ThrottlingException`, `AccessDenied`) points at the stack; `photos_not_deleted` names a drop-off for the backstop (#19); the mailer's `mailer_start_failed` means it can't start (a `SettingsError.<variable>` code names the variable; Lambda retries the batch); the console's `jwks_unavailable` or `sign_in_unavailable` means the staff sign-in can't be reached (asmbly-staff-login's). The daily cap's refusal is not an ERROR line, so it never holds this alarm in ALARM (see the next row). `form_key_missing` or `form_key_unusable` (the form, no value logged): the form's `form-key` is missing, or set but unusable (`error_code` `SecretNotBase64`, `SecretEmpty` or `SecretTooShort`, under 32 bytes), so every submit and ID page answers "try again"; `hash_key_missing` or `hash_key_unusable` (same codes): the form's `hash-key` is, so every upload and submit answers "try again" (a 503). Set the key again as [the bootstrap runbook's step 6](aws-bootstrap.md#6-the-apps-keys) says |
| no alarm: the form's `drop_off_refused` with `reason=daily_cap` (WARNING, no `error_code`) | the form's log group; staff hearing from people the form turns away; `email-volume` if it was a fast flood | the daily cap on received emails is reached and the form is turning every drop-off away: each attempt, refused ones too, counts against the cap, so attempts keep it closed until 24 hours pass with fewer; staff raising "Received emails a day, at most" in Settings › Emails and pickup reopens it (see `email-volume` first if it is a flood). It is logged below ERROR on purpose (decision 0008): at ERROR a reached cap would keep `logged-errors` in ALARM and hide the errors it is for. Meanwhile staff take drop-offs by hand, outside the system (no ID, no emails) |
| no alarm: the form's `drop_off_refused` with `reason=recipient_limit` (INFO) | the form's log group; the line holds no address and no hash, by design | one address was given three times in 24 hours (decision 0008), so the form turned the fourth away; refused attempts count too, so someone who keeps sending to one address keeps it refused. Nothing in the console lifts it: it lifts once 24 hours pass with fewer than three attempts to that address. Rotating `hash-key` resets the hashed counts, this one among them, as each of the form's instances is replaced (a cold start, a restore from the snapshot counting as one, or a deploy that changes the form function; until then a warm instance keeps the old key and counts split), and never the daily cap; it has the side effects in [the bootstrap runbook](aws-bootstrap.md#6-the-apps-keys) (open ID pages expire, a resent form makes a second drop-off), so do it only when the studio is closed. Meanwhile staff take the person's drop-off by hand, outside the system (it gets no ID and no emails) |
| `mailer-dead-letters` | the mailer's log group around the alarm's time (`mailer_crashed` with the drop-off's ID, and beside it any `email_claim_unknown` with `outcome` `not_held` or `unreadable`: the claim's commit outcome was unknown) | the email stays pending, or stays sending when a claim landed after the mailer read it again or couldn't be read; either shows in the console once stuck; fix the cause, then staff retry it |
| `function-errors` | the function's log group around the alarm's time | a deploy's bad version: roll back |
| `close-errors` | the close's log group, `close_failed` lines (a drop-off's ID and an error code) or `close_aborted` (a code) | Lambda runs it again (closing is idempotent), and the next daily run tries every drop-off still due, so fix the cause; a lone `Conflict` in `close_failed` is a console edit racing the close (#78), and the next run closes that drop-off; a drop-off that keeps failing keeps its details past #7's close until it is fixed |
| `close-dead-letters` | the close's log group around the alarm's time; the dead-letter queue `asmbly-ceramics-<env>-close-dlq`'s message count (`aws sqs get-queue-attributes`) | the run gave up after its retries, or the scheduler couldn't invoke the close: fix the cause; the next daily run closes what is due |
| `api-5xx` | the API's access log group (`/aws/apigateway/asmbly-ceramics-<env>`) and the form's and console's log groups | as for `function-errors`; with no errors logged, many people at once may have used up the form's 25 or the console's 25 reserved executions (the console's thumbnails are each a request; API Gateway answers for it). The access log tells them apart: see [Reading the API's access log](#reading-the-apis-access-log) |

Each returns to OK by itself when the next five minutes are quiet; `email-volume`, which
counts by the clock hour, when the next hour is quiet.

### Reading the API's access log

Each line of the API's access log (`/aws/apigateway/asmbly-ceramics-<env>`) holds the
request's ID, its time (`requestTime`, epoch time), `httpMethod`, `path`, `routeKey`,
`status`, Lambda's own answer (`lambdaStatus`), the response's length and the latencies.
`path` never holds the query string, and no line holds the caller's address or user
agent. A `path` is whatever the caller typed, so it can hold any text, and a line whose
path breaks its JSON may not parse. To find the 503s and what they asked for, run this read-only Logs Insights query
over that log group:

```
filter status = "503" | fields requestTime, httpMethod, path, lambdaStatus | sort @timestamp desc
```

`lambdaStatus` beside a `503` says who answered:

- `429`: Lambda throttled the request: the function's reserved executions were used up.
- `200`: the app itself answered 503 (its request deadline, or an AWS service it calls
  was unavailable); its own log group says which.
- `-`: Lambda gave no answer of its own: API Gateway answered by itself (its stage
  throttle answers 429; an integration timeout or failure can show as a 5xx). Check the
  form's or the console's log group for the same time.

## Things that don't change with a deploy

- `/asmbly-ceramics/<env>/initial-sending-address` is read only the first time the
  studio is stored (its first-use seeding). Changing it afterwards doesn't change the
  sending address (staff do that in the console), but the parameter must stay, and stay
  an `asmbly.org` address: every deploy resolves it, and all four functions (the form,
  the console, the mailer and the close) check it when they start.
- The alarm topic's email subscription is confirmed once, from the email AWS sends to
  `/asmbly-ceramics/<env>/alert-email`. Stage's and prod's alarms both go there; the
  alarm's name says which.
