# 0010: The drop-off form starts from a SnapStart snapshot, through a `live` alias

Status: proposed. It adds to [0002](0002-how-the-app-is-built-and-deployed.md)'s
"Hosting" (Lambda behind one HTTP API, one function per job) and changes nothing else
it chose. The deploy role keeps its tag conditions
([0003](0003-one-function-boundary-per-environment.md)), and the HTTP API stays the
bootstrap's ([0005](0005-the-http-apis-are-the-bootstraps.md)). Planned in
[form-503s-cold-starts](../../.implementation_plans/form-503s-cold-starts/README.md),
for #64.

The public drop-off form is scanned a few times a day, hours apart, so nearly every
scan starts its function cold. Over the 30 days to 9 December 2026, prod's form had 750
cold starts in about 4,000 invocations. Init averaged 1.6 s and took up to 2.4 s
(read-only checks of `asmbly-ceramics-prod`).

Behind the Lambda Web Adapter, one execution environment serves one request at a time.
A phone's first load sends the page, then its stylesheet, its script and its icons in
parallel. When the form is cold, each of those requests waits for an environment of
its own to start. The reserved concurrency of 5 then throttled the rest, which API
Gateway answered with a 503 (#64). Phase 1 of the plan raises the reserved concurrency
to 25 and caches the static files, which stops the 503s. People still wait about 2 s on
a first visit, though. The maintainer asked for the cold starts to be fixed so that
nobody has to think about them, at a minimal AWS cost.

## SnapStart on the form's published versions, behind a `live` alias

**Chosen:** `FormFunction` sets `SnapStart: {ApplyOn: PublishedVersions}` and
`AutoPublishAlias: live`, in stage and prod:

- Each deploy publishes a new version. Lambda runs the form's start (Python, the
  imports, the boto3 clients, uvicorn and the Lambda Web Adapter's readiness check on
  `/health`) once, at publish time, and keeps a snapshot of it.
- A cold request restores that snapshot instead of starting from nothing.
- The HTTP API's `FormIntegration` and `FormInvokePermission` name the alias's ARN
  (`!Ref FormFunction.Alias`), not the function. SnapStart applies only to published
  versions and the aliases that point to them, never to `$LATEST`.
- The reserved concurrency (25) stays on the function and covers every version, so the
  runbook's "take the form offline" (`put-function-concurrency … 0`) works as before.

**Why:** it is the only option that takes the start off every cold request, the
parallel ones included, with no warm-up code and no capacity to size. What AWS's
documentation says, read on 9 December 2026:

- SnapStart supports the managed Python runtimes from 3.12, and Lambda's Python 3.14
  base images on arm64 ("Improving startup performance with Lambda SnapStart"; "Get
  started with AWS Lambda SnapStart for container images").
- It doesn't work with provisioned concurrency, EFS or more than 512 MB of ephemeral
  storage. The form uses none of them.
- The Lambda Web Adapter supports SnapStart from v1.1.0, which is layer 30, the one
  both environments run today (`get-function-configuration`, read only). The adapter
  waits for the app's readiness check before the snapshot is taken. After a restore,
  it refreshes its connection to the app and runs the readiness check again before any
  request.

The alternatives, compared on latency and standing cost. The rates are those on AWS's
Lambda pricing page, and the form has 2 GB:

| Option | A cold first load | Standing cost per environment | Why it lost, or didn't |
| --- | --- | --- | --- |
| **SnapStart (chosen)** | Each request restores a snapshot instead of starting Python, typically well under a second; the parallel requests restore in parallel | Snapshot cache at $0.0000015046 per GB-second: 2 GB for a 30-day month is **about $7.80**. Restores at $0.0001397998 per GB: prod's 750 cold starts a month cost about $0.21 | Chosen |
| Provisioned concurrency | One environment ready, in milliseconds; each request beyond it starts cold | Its rate per GB-second is about twice SnapStart's cache rate: roughly $15 to $20 a month for one 2 GB environment, and six times that to cover a phone's burst | A standing cost several times SnapStart's, and it still starts the burst's other requests cold. It can't be combined with SnapStart |
| A scheduled warm-up (EventBridge Scheduler every 5 minutes) | The page is warm; its stylesheet, script and icons, asked for in parallel, still start new environments cold, so the page waits about 2 s to be styled | About $0.03 a month | It doesn't cover the burst. It needs code that exists only to keep the function warm (a pass-through path for the scheduler's event), plus a scheduler role, and Lambda still recycles environments. Keeping six warm would mean six overlapping invokes every 5 minutes, which nothing guarantees |
| A shorter init (lazy imports, fewer clients) | Measured on a developer laptop on 9 December 2026: importing the composition root and uvicorn takes 0.27 s, and building three boto3 clients 0.12 s. Lambda's 1.6 s also counts the runtime, the adapter, uvicorn's start and an SSM read. A third off is plausible; under a second isn't | None | Every parallel request would still wait for a full start. Worth doing only if SnapStart is turned down |
| Lambda Web Functions (many requests per environment) | One start serves the whole burst | Priced by requests and active CPU time | Python is only in preview there (`python3.15`), and it is a different way of hosting than 0002's and 0005's HTTP API integration. Revisit when Python is generally available |

**Consequence, accepted:**

- A standing cost of about $7.80 a month per environment, $15.60 for stage and prod,
  plus a few cents for restores and for the three hours of cache that each deploy's new
  version is charged at least.
- Each deploy runs the form's start once more, at publish time, so it takes a minute or
  two longer.
- A start that fails at publish fails that environment's deploy. CloudFormation rolls
  back, and the alias keeps serving the previous version. For stage, prod's job never
  runs.

**Revisit if:**

- Restore times in the form's log stay above a second.
- The cost matters more than the first load. Turning SnapStart off on stage only
  (`ApplyOn: !If [IsProd, PublishedVersions, None]`) halves the cost, but stage would
  then no longer prove the snapshot before prod.
- Lambda Web Functions support Python in general availability.

## SnapStart on both environments, and not on the console

**Chosen:** SnapStart is on for the form in stage and prod. The console, the mailer and
the close stay as they are.

**Why:**

- Stage is where a deploy proves a change before prod. With SnapStart on stage, the
  stage deploy and its smoke test exercise the snapshot, the restore and the alias,
  instead of prod being the first place they run.
- The console is for staff: they open it, wait for one cold start, and work in a warm
  session. Its thumbnails burst onto a reserved concurrency of 25 (#64 notes 59
  throttles on 23 November), which is a sizing question, not a start-time one.
- SnapStart on the console would cost about $3.90 a month per environment (1 GB). The
  mailer and the close are invoked from a stream and a schedule, where nobody waits.

**Consequence, accepted:** a staff member's first console page of the day still takes
about 2 s.

**Revisit if:** staff find the console's first page too slow, or its thumbnails keep
being throttled.

## Only the live version is kept

**Chosen:** `FormFunction` sets `VersionDeletionPolicy: Delete`. When a deploy publishes
a new version, CloudFormation deletes the previous one in the update's cleanup, after
the alias has moved.

Each deploy also writes the commit's short SHA into the form's built package
(`.aws-sam/build/FormFunction/asmbly_ceramics/deployed-commit.txt`) before `sam deploy`.
That way every deploy uploads a different package and publishes a version, with that
deploy's `APP_VERSION`.

**Why:**

- SAM keeps old versions by default (`Retain`), and for Python, Lambda keeps a
  snapshot cached and charged for as long as its version exists. It deletes idle
  snapshots after 14 days only for Java ("Activating and managing Lambda SnapStart").
  So without this, every deploy would add $7.80 a month.
- SAM publishes a version only when the package or a literal value in the template
  changes. A parameter that changes (`AppVersion`, the commit) isn't enough
  (`AutoPublishAlias`, in SAM's `AWS::Serverless::Function` reference). A commit that
  changes no code would then leave the alias on the previous version, still reporting
  the previous commit on `/health`, and the smoke test would fail.
- SAM's other workaround, the `AWS::LanguageExtensions` transform, would need new
  change-set rights for a second transform in both deploy roles and the execution
  role. It would also change how CloudFormation resolves the whole template.

**Consequence, accepted:**

- A rollback is a revert pull request, as today. Its deploy publishes a new version
  from the reverted code; an old version can't be pointed back to.
- A version that someone created by hand would be left alone. Only the stack's own
  versions are deleted.

**Revisit if:** SAM resolves parameter values before deciding to publish.

## Nothing unique or secret is made at the form's start

**Chosen:**

- The form reads its cookie key (`form-key`) through the `Secrets` port when a request
  needs it, with the port's existing 5-minute cache, and no longer at start.
  `WebSettings.cookie_key` goes. The form's `WebServices` holds the `Secrets` port.
- The console still reads its session key at start, so that a missing key still fails
  its start. The console doesn't use SnapStart.
- A test pins that building the form's app calls no AWS API.
- No restore hook is used: neither the adapter's `AWS_LWA_SNAPSTART_*` paths nor
  `snapshot_restore_py`.

**Why:**

- A snapshot is shared by every environment restored from it. A key read at start
  would sit in it until the next deploy, and rotating `form-key` would stop reaching
  new instances.
- The app makes nothing at start that must be unique. Its random values come from
  `secrets`, which reads the kernel's generator, and Lambda reseeds that generator on
  every restore ("Handling uniqueness with Lambda SnapStart").
- boto3 opens no connection until its first call, and Lambda says the SDK's connections
  resume after a restore.
- Under SnapStart, Lambda gives the function container credentials
  (`AWS_CONTAINER_CREDENTIALS_FULL_URI`) instead of access-key variables, and boto3
  refreshes them, so credentials don't expire inside a snapshot ("Activating and
  managing Lambda SnapStart").

**Consequence, accepted:**

- A missing `form-key` is found at the first submit or ID page, as an ERROR line and the
  "try again" page, instead of at the form's start. The key has existed in both
  environments since the bootstrap's step 6.
- The first request in each restored environment that needs the key makes one SSM read.

**Revisit if:** the form ever needs per-instance unique state, or another key, at start.

## The icons and static files are answered by the app, with long cache headers

**Chosen:**

- The form's app answers `/favicon.ico`, `/apple-touch-icon.png` and
  `/apple-touch-icon-precomposed.png`. The answers are files drawn from the brand, kept
  under `web/static/branding/`, with `Cache-Control: public, max-age=604800`.
- Every page's head links the icons as versioned static files.
- `/static/` and `/console/static/` files asked for with this deploy's `?v=<version>`
  are served with `Cache-Control: public, max-age=31536000, immutable`; without it, or
  with another version, they keep `public, max-age=3600`. Every page links them with
  `?v=<version>`.

**Why:**

- An HTTP API can't answer from a private S3 bucket. Its AWS service integrations
  don't include S3. A plain HTTP proxy to S3 would need a public object, which
  CLAUDE.md forbids.
- An HTTP API also has no fixed (mock) response.
- A CDN in front would be a new standing piece of infrastructure.
- With the icons linked in the page head, browsers stop asking for the root paths. With
  the cache headers, a returning phone asks for none of these files again until a
  deploy changes the version.

**Consequence, accepted:** a first visit still sends the page's files to the form
function, one environment each. The reserved concurrency of 25 and SnapStart's restores
absorb that.

**Revisit if:** the app gets a CDN for another reason.

## What has and has not been seen to work

Checked on 9 December 2026, read only:

- Both environments' form functions are `python3.14` on arm64 with 2 GB and the
  adapter's layer 30, with SnapStart off.
- CloudFormation's handler permissions for `AWS::Lambda::Version` and
  `AWS::Lambda::Alias` (`describe-type`) name the Lambda actions the bootstrap's
  execution role lacks today: `PublishVersion`, `ListVersionsByFunction`, the alias
  actions and `GetProvisionedConcurrencyConfig`. Lambda's ABAC support lists each of
  them under `aws:ResourceTag`. Phase 2 of the plan adds them, under the role's
  existing name and tag conditions.

Not yet seen:

- That SnapStart takes a snapshot of this exact zip, managed `python3.14` arm64 with the
  adapter as an exec wrapper. AWS's documentation lists the runtime, and the adapter's
  release notes claim the support, but only stage's first deploy shows it: the version's
  `SnapStart.OptimizationStatus` reads `On`, and the form's log shows `Restore Duration`
  in place of `Init Duration`.
- How long restores take for this app. Prod's log shows that over the first week.
