# Phase 5: Settings: sections, lists, emails, history

> **Status:** [x] Complete — 2026-12-11 on branch feat/console-ui-rework

## Required reading

- [README](README.md), "Overview" (settings A).
- [Phase 2](phase-2-colour-roles.md), and phase 3's `.read-line`, `.edit-panel` and
  Cancel pattern (its hand-off).
- The design canvas's "Settings-A (chosen)" artboard
  (https://claude.ai/artifact/Jo23jYGs7qHJ4dQZj11YiJ): the section nav, Active · n /
  Retired · n, "Add <noun>", the tables, and the emails and pickup cards.
- `src/asmbly_ceramics/web/console/settings.py`: `LISTS`, `SLUGS`, `TITLES`, `DONE`,
  the forms, `_settings_page`, `settings_page`, `history_page`, and every POST handler
  with its redirect.
- `src/asmbly_ceramics/web/console/__init__.py`: the settings routes.
- `src/asmbly_ceramics/web/templates/console/settings.html`, `history.html`,
  `_history.html`, `layout.html` (the Settings tab).
- `scripts/smoke.py`'s `check_console_pages`: `/console/settings` without a session must
  stay a 302 to `/console/auth/sign-in?next=%2Fconsole%2Fsettings`.
- `tests/web/console/test_settings.py` (59 tests) and the settings parts of
  `tests/web/console/test_auth.py`.

## Goal

Settings is no longer one long page. A section nav on the left (above the content on a
phone) lists:

- **Studio lists:** Kilns, Firing types, Glaze types, Rejection reasons, Cones, Clay
  bodies.
- **Studio:** Emails and pickup, Change history.

Each section has its own address, `/console/settings/<section>`, and `/console/settings`
goes to Kilns.

- Every list section has an Active · n / Retired · n switch, one "Add <noun>" button
  that opens the add form in place, and a table:
  - **Active:** name, tags, in use, Retire;
  - **Retired:** Bring back, and Delete when unused.
- **Emails and pickup** has two cards and one Save.
- **Change history** is its own section, paged as today.

Kilns and firing types keep their counts and program forms as they are now, inside
their sections; phase 6 turns those into Edit rows. No JavaScript.

## Files to create

- `src/asmbly_ceramics/web/templates/console/settings/_layout.html`: extends
  `console/layout.html`, with the section nav and a `section` block.
- `src/asmbly_ceramics/web/templates/console/settings/list.html`: a list section, with
  kilns' and firing types' extra rows as today's `settings.html` has them.
- `src/asmbly_ceramics/web/templates/console/settings/emails.html`
- `src/asmbly_ceramics/web/templates/console/settings/history.html`: replaces
  `console/history.html`.

## Files to modify

- `src/asmbly_ceramics/web/console/settings.py`:
  - `SECTIONS`, `section_page`, `_section_page` (replacing `_settings_page`);
  - `settings_page` redirects;
  - `history_page` renders the history section;
  - every POST's redirect goes to its section.
- `src/asmbly_ceramics/web/console/__init__.py`: add
  `Route("/console/settings/{section}", settings.section_page, methods=["GET"])` after
  the `history` route.
- `src/asmbly_ceramics/web/static/app.css`: `.settings-layout`, `.section-nav`,
  `.view-switch`, `.section-head`. Remove `.settings-grid` and `.lists-grid` once
  unused.
- `tests/web/console/test_settings.py`, `test_auth.py`, `tests/web/test_style.py`:
  below.
- Delete `src/asmbly_ceramics/web/templates/console/settings.html` and
  `console/history.html`; the new templates replace them.

## Implementation details

### web

**Who may reach it:** every GET runs `require_staff(request)` first, before any
redirect or 404. So someone not signed in is sent to sign in with `next=` the address
they asked for, which the smoke test checks for `/console/settings`. Every POST stays
`require_staff_post` (session and CSRF). Routes are unchanged except the new GET.

**Sections.**

```python
class Section(StrEnum):
    KILNS = "kilns"; FIRING_TYPES = "firing-types"; GLAZE_TYPES = "glaze-types"
    REASONS = "reasons"; CONES = "cones"; CLAY_BODIES = "clay-bodies"
    EMAILS = "emails"; HISTORY = "history"

SECTION_TITLES = {..., Section.EMAILS: "Emails and pickup", Section.HISTORY: "Change history"}
NOUNS = {CatalogList.KILNS: "kiln", CatalogList.FIRING_TYPES: "firing type",
         CatalogList.GLAZE_TYPES: "glaze type", CatalogList.REASONS: "rejection reason",
         CatalogList.CONES: "cone", CatalogList.CLAY_BODIES: "clay body"}
```

The six list sections' values are `LISTS`'s keys, so the POST paths don't change.

- `GET /console/settings` → `require_staff`, then 303 to `/console/settings/kilns`,
  keeping a known `done` (`DONE` keys only).
- `GET /console/settings/{section}`:
  - an unknown section is a 404 `PageError` ("No such settings section."), with the
    value never echoed;
  - `history` keeps its own route and handler, rendering the history section.
- The Settings tab stays `aria-current="page"` on every section. The nav link of the
  open section carries `aria-current="page"`, styled as state (pink edge on the left,
  `--tag-bg`).

**Nav (`_layout.html`).** `<nav class="section-nav" aria-label="Settings sections">`
holds two groups, each a heading (`Studio lists`, `Studio`) and a `<ul>` of links. A
list's link shows its active count, "Kilns 3" (the count in a muted `<span>`).

- **Wide screen** (`60rem` and up): a `14rem` column beside the section.
- **Phone:** a wrapping row of links above the section.

**List section (`list.html`).** Its head is `<h3>` with the title, then:

- **The switch:** `<nav class="view-switch" aria-label="Show">`, two links, "Active ·
  3" (`?view=active`, the default) and "Retired · 1" (`?view=retired`). The current
  one carries `aria-current="true"` and is styled as a chip. `view` is exactly `active`
  or `retired`; anything else means active.
- **"Add kiln"** (the noun from `NOUNS`): a purple button-styled link to
  `?add=1#add`. Shown in the active view only.
- **Add open** (`?add=1`, or a refused add for this list):
  `<section class="edit-panel" id="add">` above the table holds the existing add
  form. Its parts:
  - the name field, with `autofocus`;
  - "Needs a glaze type" for firing types, or "Needs a message" for reasons;
  - the button "Add kiln" and a Cancel link back to the section.

  The error shows in the field (`field-invalid`, `aria-describedby`), not only in a
  banner.
- **Active table:**
  - columns: name, tags (the existing tags), "In use" or "Not used yet", and Retire (a
    quiet button);
  - kilns and firing types keep their extra rows as today, until phase 6.
- **Retired table:**
  - columns: name, "In use" or "Not used yet", Bring back, and Delete (shown when
    `can_delete`);
  - Delete is a `button-danger-quiet`, the one red control.
- **Empty views:**
  - active: "No kilns yet. Add the first with Add kiln.";
  - retired: "Nothing retired."

**Emails and pickup (`emails.html`).** One `<form>` (POST
`/console/settings/email`), two cards side by side on a wide screen and stacked on a
phone, then one "Save" button.

- **Sending:** the sending address with its hint; "Send a test email to me" (the
  existing `formaction`) with its hint; and "Received emails a day, at most" with its
  hint.
- **Pickup:** the pickup window (days) and the pickup hours text.

The hidden default button stays first, so Enter saves. Field ids, hints and error
wiring stay as they are.

**History (`history.html`).** `_history.html`'s list, then "Newest changes" and "Older
changes" as today. "Back to settings" is dropped, since the nav replaces it. Paging
uses `?before=` on `/console/settings/history`, unchanged.

**Redirects and refusals.**

| Handler | Success goes to | A refusal shows |
| --- | --- | --- |
| `save_email_settings` | `/console/settings/emails?done=email` | emails, the typed form |
| `send_test_email` | as today's outcome, on emails | emails |
| `add_item` | `/console/settings/<slug>?done=added` | `<slug>` with the add form open |
| retire, restore | `/console/settings/<slug>?done=<action>` | `<slug>`, error banner; retire in the active view, restore in the retired view (where its button was) |
| delete | `/console/settings/<slug>?view=retired&done=deleted` | `<slug>`, retired view, error banner |
| program | `/console/settings/firing-types?done=program` | firing-types, the program open |
| counts, new elements | `/console/settings/kilns?done=<counts\|elements>` | kilns, the counts open |

A `Conflict` shows `CHANGED_ELSEWHERE` on the same section. `_section_page(request,
staff, section, *, view=..., add_open=..., email=..., list_form=..., program_form=...,
counts_form=..., notice=..., problem=..., status=...)` builds only what its section
needs, from one `view_studio` call. History still asks for `RECENT_CHANGES` only on
its own page.

**CSS** (console section):

- `.settings-layout`: grid, `14rem 1fr` from `60rem`, one column below.
- `.section-nav a`: block, at least `--tap-target` high.
- `.section-nav a[aria-current="page"]`: `--tag-bg`, a left edge of `--accent-strong`,
  `--text`.
- `.view-switch a[aria-current="true"]`: as `.chip[aria-current="true"]`.
- `.section-head`: a flex row, the title on the left and "Add" on the right, wrapping.

## Tests

**`tests/web/console/test_settings.py`.** Update every expected `Location` and every
GET to the section's address. Keep each test's intent. New:

- `test_settings_redirects_to_kilns`, `test_settings_keeps_a_known_done_on_redirect`
- `test_settings_without_a_session_goes_to_sign_in_with_next` for `/console/settings`
  and `/console/settings/cones`, each with its own `next`.
- `test_unknown_section_is_404_and_not_echoed`
- `test_each_section_marks_itself_in_the_nav[<section>]`
- `test_the_nav_shows_active_counts`
- `test_active_and_retired_views[<list>]`: the counts in the switch, and only items of
  that state in the table.
- `test_unknown_view_is_active`
- `test_add_opens_in_place_and_cancel_closes_it`
- `test_a_refused_add_reopens_the_add_form_with_its_error_in_the_field`
- `test_delete_is_offered_only_for_unused_retired_items`
- `test_emails_section_has_sending_and_pickup_and_one_save`
- `test_history_section_pages_as_before`
- `test_every_post_redirects_to_its_section`: parametrised over the table above.

**`tests/web/console/test_auth.py`.** Its settings checks keep `/console/settings` and
add one section address. Every section requires the `ceramics` group (`not_allowed`
for another group), and every POST still checks CSRF. `tests/scripts/test_smoke.py`
needs no change: the smoke test still asks for `/console/settings`.

**`tests/web/test_style.py`**

- `test_console_actions_are_purple_and_state_is_pink`: add `.section-nav
  a[aria-current="page"]` and `.view-switch a[aria-current="true"]` (state).
- `test_summaries_and_action_links_are_at_least_44px`: add `.section-nav a`.

## Acceptance criteria

1. `/console/settings` opens Kilns. Each section has its own address, and the nav marks
   where you are.
2. Someone not signed in, at any settings address, is sent to sign in and back. Someone
   outside `ceramics` sees "not allowed".
3. Each list section switches between Active · n and Retired · n. "Add <noun>" opens one
   add form in place, with Cancel.
4. Retire, Bring back and Delete work as today and come back to their own section and
   view. Only Delete is red.
5. Emails and pickup saves in one Save, and the test email works as today.
6. Change history pages as today.
7. No setting's data or rule changes, and no POST route changes.

## Verification

- [x] `uv run ruff check . && uv run ruff format --check .`: all checks passed, 353
      files already formatted.
- [x] `uv run mypy`: no issues in 234 source files.
- [x] `uv run pytest --cov`: 4203 passed, coverage 99.39% (floor 90%); the 3 `[awk]`
      cases of `tests/repo/test_offshore_guardrails.py` fail in this
      container and on `origin/main` too; the cause is not established (suspected
      session tooling) and this branch doesn't touch them. CI's PR check decides.
- [x] `uv run python scripts/smoke.py` is not run locally (it needs a site). Instead,
      `test_settings_without_a_session_goes_to_sign_in_with_next` pins what it checks.
- [x] Locally on the fakes: each section (the six lists, a retired view, an open add
      form, emails and pickup, the history) rendered through the console's test client
      and shot in headless Chrome at 390px and 1280px. The section nav, the Active ·
      Retired chips and the add form's edit panel render as designed; no sideways
      scroll on the phone.
- [ ] After the merge, the deploy's smoke test passes on stage and prod
      (`console-pages`). On stage:
  - add and retire a made-up glaze type;
  - bring it back and delete it;
  - save the pickup window unchanged;
  - send a test email;
  - page the history.

## Rollout

Nothing reaches AWS beyond the merge's deploy. Bookmarks of `/console/settings` keep
working through the redirect. Undo: a revert pull request.

## Admin actions

After it reaches prod, tell ceramics staff that settings are now in sections (README,
with phase 3).

## Hand-off

- [x] `web/console/settings.py`: `Section` (the eight slugs; the six lists' are `LISTS`'s
      keys), `View` (`active`, `retired`), `SECTION_TITLES`, `NOUNS`, `FLAGS` (the add
      form's box per list), `NAV_GROUPS`, `_section_href(section, **query)`, and
      `_section_page(request, staff, section, *, view, add_open, email, list_form,
      program_form, counts_form, notice, problem, status)`, which makes one `view_studio`
      call (history limit 1; `with_used=False` for emails and pickup) and renders
      `console/settings/list.html` or `emails.html`. `_list_context` builds a list's
      rows for the view shown; a refused program or counts form of a retired item opens
      the retired view.
- [x] Templates: `console/settings/_layout.html` (the nav, the notice and problem
      banners, a `section` block), `list.html` (the switch, `#add` as
      `.edit-panel`, the active and retired tables; kilns' and firing types' extra rows
      are still the `<details>` forms, with `colspan="{{ columns }}"`), `emails.html`
      (one form, `.settings-cards`, one Save) and `history.html`. Context keys added:
      `section`, `section_title`, `nav`, `catalog`, `view`, `rows`, `active_count`,
      `retired_count`, `active_href`, `retired_href`, `add_href`, `add_open`, `form`;
      none is one `layout.html` or the Jinja globals read.
      *Superseded by phase 6:* kilns and firing types no longer use `<details>` forms
      in `list.html`; their rows open in place in their own table partials
      (`_kilns_table.html`, `_firing_types_table.html`, chosen by `EDIT_TABLES`).
- [x] The add-in-place pattern (`?add=1`, `.settings-section .edit-panel`, Cancel back to
      the section) is what phase 6's `?edit=<item>` can reuse. Phase 6 gives kilns and
      firing types their own table partials, chosen by `catalog.slug`. *Superseded by
      phase 6:* the partials are chosen by `EDIT_TABLES` (`edit_table`).
- [x] CSS: `.settings-layout` (`minmax(0, 1fr)`; `var(--section-nav) 1fr` from `60rem`),
      `.section-nav`, `.section-head`, `.view-switch` (its links are `.chip`s),
      `.settings-cards`. `.settings-grid`, `.lists-grid` and `--settings-col` are gone.
- Decided in the build: a refused restore shows the retired view (the table above), and
  a refused add keeps its "Needs a …" box ticked (`ListForm.flag`).
- Not done here: `RECENT_CHANGES` is gone with the history panel; the section pages
  still read one history change (`view_studio` needs a limit of at least 1).
- Checked on the fakes with headless Chromium at 390, 768 and 1280px (no screenshot
  committed): no page is wider than the screen; at 390px the nav wraps above the
  section and a retired row's Bring back and Delete wrap. The stage check after the
  merge (Verification) is still to do.
