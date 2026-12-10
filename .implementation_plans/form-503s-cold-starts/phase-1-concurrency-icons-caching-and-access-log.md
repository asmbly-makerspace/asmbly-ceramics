# Phase 1: Form concurrency, icons, caching and the access log

> **Status:** [~] In progress

Refs #64. This phase stops the 503s. It doesn't touch the cold start itself; phase 3
does.

## Required reading

- `CLAUDE.md`, and [the plan's README](README.md): the Overview's numbers, and the
  Security section.
- [Decision 0010](../../docs/decisions/0010-the-form-starts-from-a-snapstart-snapshot.md),
  its section "The icons and static files are answered by the app, with long cache
  headers".
- `infra/app.yaml`: `FormFunction` (`ReservedConcurrentExecutions: 5`), `HttpApiStage`
  (`AccessLogSettings.Format`, `DefaultRouteSettings`), and the comment above it.
- `src/asmbly_ceramics/web/app.py`:
  - `SecurityHeaders`: how `CACHE_STATIC` replaces `no-store` on `STATIC_PATHS` for a
    200 or 304;
  - `create_app`: the form's routes, the console's `/console/static` mount, and
    `/static`.
- `src/asmbly_ceramics/web/security.py` (`CACHE_STATIC`, `security_headers`), and
  `web/templates/base.html` (`static_root`, `?v={{ version }}`).
- `src/asmbly_ceramics/web/templates/partials/ceramics-icon.svg`, the studio's mark
  (one path on a 38.4 square), and `src/asmbly_ceramics/brand.py` (`CERAMICS`,
  `ASMBLY_WHITE`). The icons are drawn from these two.
- `tests/repo/test_personal_data.py`: images are allowed only under a folder named
  `branding` (`ARTWORK`). `.ico` isn't in its list, but it goes there too.
- `tests/repo/test_app_template.py`:
  - `test_access_logs_hold_no_address_agent_or_query`: it forbids `path` today, and
    this phase replaces it;
  - `test_the_console_routes_go_to_the_console_function_only`;
  - `test_every_console_path_reaches_the_console_function_and_no_form_path_does`.
- `tests/web/test_security.py`, `tests/web/console/test_own_assets.py`: the current
  cache assertions.
- `scripts/smoke.py` (`run`, `check_form`), `tests/scripts/test_smoke.py`.
- `docs/runbooks/operations.md`: "Take the form offline at once" (the undo sets 5, and
  the paragraph after it says "puts it back to 5"), and the `api-5xx` row in "When an
  alarm fires".
- AWS's documentation:
  - "Customize HTTP API access logs" (the `$context` variables: `$context.path` is the
    request path; `$context.integrationStatus` is Lambda's own status for a proxy
    integration, 429 for a throttle; `$context.requestTimeEpoch`);
  - "Lambda reserved concurrency" (it caps and guarantees, and `0` stops every
    invoke).
- Apple's "Configuring Web Applications" (`<link rel="apple-touch-icon">`: without one,
  Safari asks for `/apple-touch-icon.png` and `/apple-touch-icon-precomposed.png` at
  the root).

## Goal

- A cold phone's first load never meets a throttle: the form function has 25 reserved
  environments in stage and prod.
- Browsers are pointed at real icons, linked from every page's head. The three root
  icon paths answer 200 with an image and a week's cache instead of a 404.
- A versioned static file is cached for a year, so a returning phone asks only for the
  page.
- Each access log line names the method, the path, the time and Lambda's status, so a
  503 can be tied to a file and to a throttle. It still holds nothing personal.
- The runbook says 25 wherever it said 5.

## Files to create

| Path | What |
| --- | --- |
| `scripts/make_icons.py` | Draws the icons from `brand.py` and `partials/ceramics-icon.svg` and writes the three files below. `--check DIR` writes them to `DIR` instead, for the test |
| `src/asmbly_ceramics/web/static/branding/icon.svg` | The mark as a standalone SVG: `viewBox="0 0 38.4 38.4"`, the partial's path `d` unchanged, `fill` set to `CERAMICS`. Written by the script |
| `src/asmbly_ceramics/web/static/branding/favicon.ico` | 16, 32 and 48 px, the mark in `CERAMICS` on transparency. Written by the script |
| `src/asmbly_ceramics/web/static/branding/apple-touch-icon.png` | 180 × 180, RGB with no alpha (iOS fills transparency with black), the mark in `CERAMICS` on `ASMBLY_WHITE`, 144 × 144 with an 18 px margin on every side. Written by the script |
| `tests/web/test_icons.py` | The icons' tests (Tests below) |

## Files to modify

| Path | Change |
| --- | --- |
| `infra/app.yaml` | `FormFunction.ReservedConcurrentExecutions`: 5 to 25, with a comment. `HttpApiStage.AccessLogSettings.Format`: the new fields. The comment above `HttpApiStage` updated |
| `src/asmbly_ceramics/web/security.py` | `CACHE_STATIC_VERSIONED`, `CACHE_ICON`; `CACHE_STATIC` keeps `public, max-age=3600` for an unversioned request; `security_headers`' docstring names the three |
| `src/asmbly_ceramics/web/app.py` | `ICON_FILES` and the form's three root icon routes; `SecurityHeaders` picks the cache value per path and query |
| `src/asmbly_ceramics/web/templates/base.html` | Three `<link>`s for the icons, under `static_root`, each with `?v={{ version }}` |
| `scripts/smoke.py` | `check_icons(site, version)`, run after `check_form` in `run` (not with `--form-offline`) |
| `tests/scripts/test_smoke.py` | Tests for `check_icons` and its place in `run` |
| `tests/web/test_security.py` | The cache assertions: versioned, unversioned, icons |
| `tests/web/console/test_own_assets.py` | The console's static file cache with `?v=` |
| `tests/repo/test_app_template.py` | The access log's exact fields; the form's reserved concurrency |
| `docs/runbooks/operations.md` | 25 in the undo and the paragraph after it; the `api-5xx` row; reading the access log |
| `.implementation_plans/form-503s-cold-starts/README.md` | Phase 1's tracker row |

## Implementation details

### infra

**`FormFunction`**:

```yaml
      MemorySize: 2048 # Pillow decodes up to six 10 MB photos on submit
      Timeout: 29
      # One request per environment behind the Web Adapter: a phone's first load asks
      # for the page, its stylesheet, its script and its icons at once, so a cold form
      # needs several environments together (#64: 5 throttled into 503s).
      ReservedConcurrentExecutions: 25
```

What it changes and costs:

- An update in place (`PutFunctionConcurrency`, which the execution role already has
  in `ChangeOwn`).
- Reserved concurrency costs nothing. It takes 20 more from the account's unreserved
  pool in each environment (910 unreserved today, so 870 after both).
- The console stays at 25, the mailer at 2 and the close at 1.

**`HttpApiStage`**: the access log format becomes exactly this (one line in the
template, shown wrapped here):

```yaml
      # Access logs hold no source address, user agent, query string, authorizer field
      # or integration error text. `path` is `$context.path`, which excludes the query
      # string; the app's paths hold drop-off, load and note IDs and photo numbers at
      # most, never a person's details. `lambdaStatus` is Lambda's own answer: 429 is a
      # throttle (#64).
      AccessLogSettings:
        DestinationArn: !GetAtt HttpApiLogGroup.Arn
        Format: '{"requestId":"$context.requestId","requestTime":"$context.requestTimeEpoch","httpMethod":"$context.httpMethod","path":"$context.path","routeKey":"$context.routeKey","status":"$context.status","lambdaStatus":"$context.integrationStatus","responseLength":"$context.responseLength","integrationLatency":"$context.integrationLatency","responseLatency":"$context.responseLatency"}'
```

- The change is a stage update in place: `apigateway:PATCH` on the API's stage, which
  `ApisById` already allows. The log delivery already exists (`ApiAccessLogDelivery`).
- No new resource, name or tag, and no IAM change.
- `DefaultRouteSettings` (burst 20, rate 5) stays: a phone's six-request burst fits
  under it.

### web

**Cache values** (`security.py`):

```python
CACHE_STATIC = "public, max-age=3600"  # a static file asked for without the current ?v=
CACHE_STATIC_VERSIONED = "public, max-age=31536000, immutable"  # ?v=<this deploy's version>
CACHE_ICON = "public, max-age=604800"  # the three root icon paths: a week
```

**`SecurityHeaders`** (`app.py`) keeps `no-store` on everything else. For a 200 or 304
it sets `Cache-Control`:

- on a path under `STATIC_PATHS` whose query string is exactly `v=<settings.version>`:
  `CACHE_STATIC_VERSIONED`;
- under `STATIC_PATHS` otherwise: `CACHE_STATIC`. A stale `?v=` gets an hour, never a
  year, so new content is never pinned under an old URL;
- on a path in `ICON_FILES`: `CACHE_ICON`.

The middleware needs the version: pass `version=settings.version` to it in
`create_app` beside `policy`. A 404 under `/static/` stays `no-store`, as today.

**The icons:**

```python
BRANDING = STATIC / "branding"
ICON_FILES: Mapping[str, tuple[str, str]] = MappingProxyType(
    {
        "/favicon.ico": ("favicon.ico", "image/x-icon"),
        "/apple-touch-icon.png": ("apple-touch-icon.png", "image/png"),
        "/apple-touch-icon-precomposed.png": ("apple-touch-icon.png", "image/png"),
    }
)
```

- Each path is a `Route(path, icon, methods=["GET"])`; Starlette adds HEAD. The routes
  are added **in the form's block only** (`if services is not None`), because the API
  sends root paths to the form's function. The console's app never sees them, which
  keeps `test_every_console_path_reaches_the_console_function_and_no_form_path_does`
  true.
- `icon(request)` returns `FileResponse(BRANDING / file, media_type=type)`. It reads
  nothing from the request but its path, logs nothing, and calls no use case.
- `/static/branding/...` is served by the existing `StaticFiles` mounts for both apps.
  The console's pages link `/console/static/branding/...`, so they keep their icons
  while the form is offline.

**`base.html`**, after the stylesheet's link:

```html
<link rel="icon" href="{{ static_root }}/branding/favicon.ico?v={{ version }}" sizes="16x16 32x32 48x48">
<link rel="icon" href="{{ static_root }}/branding/icon.svg?v={{ version }}" type="image/svg+xml">
<link rel="apple-touch-icon" href="{{ static_root }}/branding/apple-touch-icon.png?v={{ version }}">
```

- The CSP already allows `img-src 'self'`. Every page, the form's and the console's,
  inherits these links from `base.html`. That includes the error page, which extends
  `console/page.html` under `/console` and `base.html` elsewhere; check that
  `console/page.html` extends `base.html` too.
- On a phone: Safari uses the linked touch icon for the home screen and stops asking
  for the root paths. Chrome and Firefox use the linked icon and stop asking for
  `/favicon.ico`. The root routes are for clients that ask anyway (some crawlers,
  share sheets, older browsers).

**`scripts/make_icons.py`:**

- No new dependency: Pillow is already one (`pyproject.toml`), and the script runs with
  `uv run python scripts/make_icons.py`.
- Reads the `d` attribute from `partials/ceramics-icon.svg` with a small path reader.
  It handles the commands that path uses (`M`, `L`, `H`, `V`, `C`, `Z`, absolute and
  relative, with implicit repeats; the mark uses `M`, `h`, `v`, `H`, `V`, `c`, `l` and
  `Z`), and refuses any other command so that a future change to the mark fails loudly.
  Numbers are read with a regular expression, not by splitting on commas or spaces: the
  mark writes `-.4-3.3.8` for −0.4, −3.3, 0.8. It flattens each cubic Bézier into 16
  segments.
- Draws at 8× size and downsamples with `Image.Resampling.LANCZOS`. Subpath 1 (the
  square) is filled with `CERAMICS`. Subpaths 2 onward (the pot and the two side
  pieces, the holes) are filled with the background: transparency for the ICO,
  `ASMBLY_WHITE` for the touch icon.
- `icon.svg` is written as text from the same `d` and `brand.CERAMICS`.
- With `--check DIR` it writes into `DIR`. Without it, into
  `src/asmbly_ceramics/web/static/branding/`.
- No metadata: no EXIF, no text chunks, no timestamps. Nothing from a camera is
  involved.
- The builder runs it once and commits the three outputs.

### ci

None. `scripts/smoke.py` runs in **Deploy** as today, and the new check needs no
workflow change.

**`check_icons(site, version)`** in `scripts/smoke.py`:

- `GET {site}/favicon.ico` and `GET {site}/apple-touch-icon.png`: each must answer 200
  with a `Content-Type` starting `image/` and `Cache-Control` equal to
  `public, max-age=604800`.
- `GET {site}/static/app.css?v={version}`: must answer 200 with
  `public, max-age=31536000, immutable`.
- Each failure raises `SmokeError("icons", ...)` naming the path and what was wrong.
- `run` calls it right after `check_form`, and reports `icons: ok`. It isn't called
  with `--form-offline`, because those paths are the form function's.

### docs

`docs/runbooks/operations.md`:

- "Take the form offline at once": the undo sets `--reserved-concurrent-executions 25`.
  The paragraph after it says "puts it back to 25".
- The `api-5xx` row says "the form's 25". It also says how to tell a throttle:
  `lambdaStatus` `429` beside `status` `503` in the API's access log, and `path` names
  the file. Add a read-only Logs Insights query over the API's log group,
  `/aws/apigateway/asmbly-ceramics-<env>`:

  ```
  filter status = "503" | fields requestTime, httpMethod, path, lambdaStatus | sort @timestamp desc
  ```

  With what `lambdaStatus` means beside a 503: `429`, Lambda throttled (reserved
  concurrency used up); `200`, the app itself answered 503 (its deadline, or an AWS
  service unavailable); `-`, API Gateway answered without invoking Lambda (its own
  throttle answers 429, a timeout 504).
- "Take the form offline at once" also says that a deploy which changes the form's
  `ReservedConcurrentExecutions` in the template sets it again, so it brings an offline
  form back.
- One sentence on what the access log holds and what it never holds: the path, never
  the query string, address or user agent.

## Tests

**`tests/repo/test_app_template.py`:**

- `test_access_logs_hold_exactly_the_fields_that_name_a_request_without_a_person`
  (replaces `test_access_logs_hold_no_address_agent_or_query`):
  - `json.loads` of the format equals the exact dict of ten fields above;
  - no `$context.` variable in it names `identity`, `sourceIp`, `userAgent`,
    `querystring`, `authorizer`, `error` or `integrationErrorMessage`;
  - `DefaultRouteSettings` is unchanged.
- `test_the_form_has_room_for_a_phones_first_load`: `FormFunction`'s
  `ReservedConcurrentExecutions == 25`, and the console's stays 25.

**`tests/web/test_security.py`** (updated and new):

- `test_a_versioned_static_file_is_cached_for_a_year`:
  `/static/app.css?v=<VERSION>` and `/static/upload.js?v=<VERSION>` carry
  `public, max-age=31536000, immutable` with the other security headers.
- `test_an_unversioned_or_stale_static_file_is_cached_for_an_hour`: no query, and
  `?v=old`.
- `test_a_static_file_that_isnt_there_isnt_cached` (exists): a 404 under `/static/`
  stays `no-store`, also with `?v=<VERSION>`.
- `test_a_revalidated_static_file_keeps_its_cache_header` (exists): unversioned, keeps
  the hour; add a versioned 304 that keeps the year.
- `test_pages_are_never_cached` (new): `/` stays `no-store`, also with `?v=<VERSION>`.

**`tests/web/console/test_own_assets.py`:**
`/console/static/app.css?v=<VERSION>` is cached for a year;
`/console/static/branding/icon.svg` answers 200.

**`tests/web/test_icons.py`:**

- `test_the_root_icons_answer_with_an_image_and_a_weeks_cache`: for each of the three
  paths on the form's app, a 200 with the right `Content-Type`, `CACHE_ICON`, the CSP
  and `nosniff`, and a body equal to the file's bytes. HEAD answers 200 with no body.
- `test_the_console_app_has_no_root_icon_route`: the console's app answers 404 for
  `/favicon.ico`. The API never sends it there.
- `test_every_page_links_its_icons_as_versioned_static_files`:
  - the form page, the ID page (`received.html`), a console page (signed in with the
    fakes) and the error page, both as a form page and as a console page
    (`error.html` extends `console/page.html` under `/console`), each hold the three
    `<link>`s;
  - each `href` starts with that page's `static_root` and ends `?v=<VERSION>`.
- `test_every_static_reference_in_a_template_is_versioned`: every `/static/` or
  `{{ static_root }}/` reference in `web/templates/**` is followed by
  `?v={{ version }}`, so no future link escapes the year's cache rule.
- `test_the_icons_are_drawn_from_the_brand`:
  - the PNG is 180 × 180 with no alpha;
  - the corner pixel (0, 0) equals `ASMBLY_WHITE` (the margin);
  - a pixel just inside the square's corner, (22, 22), equals `CERAMICS`;
  - the pot's centre, the mark's (19.2, 20) scaled by 144 / 38.4 and offset by the
    18 px margin, equals `ASMBLY_WHITE`;
  - the ICO holds 16, 32 and 48;
  - `icon.svg`'s `d` equals the partial's and its fill is `CERAMICS`.
- `test_the_committed_icons_are_what_the_script_draws`: runs
  `scripts/make_icons.py --check <tmp>` and compares the decoded pixels (not the
  bytes, which a Pillow upgrade may change) of each output with the committed file,
  within a per-channel tolerance of 8 so a resampling change in a Pillow upgrade doesn't
  fail it for nothing visible.
- `test_the_icons_live_where_artwork_may`: every file under `static/branding/` has a
  `branding` path part (the rule in `test_personal_data.py`), and nothing else under
  `static/` is an image.
- `test_the_path_reader_refuses_a_command_it_does_not_know`: an `a` (arc) command
  raises `ValueError`.
- `test_the_path_reader_reads_the_real_mark`: the partial's `d` gives four subpaths,
  the first the 38.4 square, and numbers written without separators (`-.4-3.3.8`) read
  as three.

**`tests/scripts/test_smoke.py`:**

- `test_check_icons_passes_on_the_expected_answers`;
- `test_check_icons_fails_on_a_404_a_non_image_or_a_wrong_cache` (one case each);
- `test_run_checks_the_icons_after_the_form`;
- `test_run_with_the_form_offline_does_not_check_the_icons`.

## Acceptance criteria

1. `FormFunction.ReservedConcurrentExecutions` is 25. The console's is still 25 (#64:
   "reserved concurrency is 25 in stage and prod").
2. The access log's format is exactly the ten fields above: `path`, `httpMethod`,
   `requestTime` and `lambdaStatus` are added, and nothing names an address, agent,
   query string, authorizer or error text (#64: "Every access log line holds …").
3. `/favicon.ico`, `/apple-touch-icon.png` and `/apple-touch-icon-precomposed.png` on
   the form's app answer 200 with an image and `public, max-age=604800` (#64).
4. Every page's head links the three icons under its own static root with
   `?v=<version>` (#64).
5. A static file asked for with the current `?v=` is served with
   `public, max-age=31536000, immutable`. Without it, or with another version, it
   keeps the hour. A 404 is never cached (#64).
6. The icons are drawn by `scripts/make_icons.py` from `brand.CERAMICS`, `ASMBLY_WHITE`
   and the studio's mark, and live under `static/branding/`.
   `tests/repo/test_personal_data.py` passes (#64).
7. The runbook's undo for "take the form offline" sets 25, and no document says the
   form has 5 (#64).
8. The smoke test checks the icons and the versioned stylesheet's cache on every
   deploy where the form is online.

## Verification

Before the pull request:

```bash
uv run ruff check . && uv run ruff format --check .
uv run mypy
uv run pytest --cov
uvx cfn-lint==1.57.1 infra/*.yaml
sam validate --lint -t infra/app.yaml && sam build -t infra/app.yaml
grep -rn "reserved-concurrent-executions 5\|form's 5\|back to 5" docs/ README.md CLAUDE.md   # expect nothing
```

Checklists:

- [ ] Every route has a test through the app's test client. The icon routes have no
      field to refuse; their 404 on the console's app and their HEAD are tested.
- [ ] No template uses `|safe` or `Markup` on anything typed; the new links hold only
      `static_root` and `version`.
- [ ] No template or test holds an account ID, an email address or a photo;
      `tests/repo/test_personal_data.py` passes.
- [ ] The response headers (CSP, `nosniff`, HSTS, `Referrer-Policy`) are on the icon
      responses.
- [ ] No IAM change; `uv run pytest tests/repo` passes with the new pins.

After the merge (stage, then prod), by the maintainer:

1. **Deploy**'s smoke tests pass, with `icons: ok`.
2. `aws lambda get-function-concurrency --function-name asmbly-ceramics-<env>-form`
   shows `25` (read only).
3. On a phone, private window, form cold (no visit for an hour), open the form:
   - it loads styled, with no 503;
   - the tab shows the studio's mark;
   - "Add to Home Screen" shows the touch icon.
4. Read only, in the API's log group: the newest lines carry `path`, `httpMethod`,
   `requestTime` and `lambdaStatus`, and no line holds a `?`.
5. Over the next week, the `api-5xx` alarm stays quiet, and the form's `Throttles`
   metric stays at 0.

## Rollout

- **What is done:** the merge's **Deploy** updates `asmbly-ceramics-stage`, then
  `asmbly-ceramics-prod`. In each it changes:
  - the form function's reserved concurrency;
  - the API stage's access-log format;
  - the form function's code (the icon routes, the cache headers and the icons).
- **Precondition:** neither environment has its form offline (`FORM_OFFLINE` unset,
  reserved concurrency not 0). This deploy changes `ReservedConcurrentExecutions`, so
  CloudFormation sets it to 25 and would bring an offline form back. If one is offline,
  hold the merge until it is back online.
- **Check:** each smoke test, including `icons: ok`. Then steps 2 and 4 of
  Verification.
- **Who confirms:** the maintainer, watching both smoke tests to the end.
- **Undo:** a revert pull request, merged on the maintainer's word. Its deploy puts
  back 5, the old log format and the 404s. Nothing is stored, so nothing is lost.
  Phones keep their cached icons and files until their cache expires; harmless.

## Admin actions

None. Phase 2's bootstrap update is not needed for this phase. Before the merge the
maintainer checks the Rollout's precondition (no form offline).

## Risk notes for the pull request

- 25 reserved environments at 2 GB raise the worst-case cost of sustained abuse about
  fivefold. The per-device rate limit, the daily email cap and the stage throttle
  (burst 20, rate 5 per second) still bound it.
- During a deploy, CloudFormation may update the function's code and its `APP_VERSION`
  in separate calls. A request in that window could cache an old file under the new
  `?v=` until the next deploy. Phase 3's published versions close the window.
- Whether API Gateway JSON-escapes `$context.path` isn't confirmed. A hand-typed path
  holding `"` could break that one log line, which Logs Insights then skips.

## Hand-off

Built on branch `feat/form-503s-cold-starts` (10 December 2026); the rollout checks wait for the merge. Phase 3 relies on:

- [x] `FormFunction.ReservedConcurrentExecutions: 25` in `infra/app.yaml`, pinned by
      `test_the_form_has_room_for_a_phones_first_load`.
- [x] The access log's `lambdaStatus` and `path`. Phase 3's rollout reads them to show
      no throttle after the switch to the alias.
- [x] `SecurityHeaders(app, policy=..., version=...)`, `ICON_FILES` and the form-only
      icon routes in `web/app.py`. Phase 3 edits the same file (`WebSettings`).
- [x] The smoke test's `check_icons`, unchanged by phase 3.
- [x] `docs/runbooks/operations.md` saying 25. Phase 3 adds its SnapStart notes there.
