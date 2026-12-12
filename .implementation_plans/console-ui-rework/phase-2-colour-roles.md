# Phase 2: Colour roles: purple acts, pink shows state

> **Status:** [x] Complete — 2026-12-11 on branch feat/console-ui-rework. **After the
> merge:** the stage check under Verification, done by a person on stage and prod. The
> maintainer decided (2026-12-12) to merge and check after: stage is reached only by the
> merge, and prod follows it with no pause.

## Required reading

- [README](README.md), "Overview" (colour roles).
- `src/asmbly_ceramics/brand.py`: `COLOURS`, `DERIVED` and the tint and shade formula.
- `src/asmbly_ceramics/web/static/app.css`: `:root` (the brand colours, the derived
  colours, "What each colour is for"), the button rules (`button, .button`,
  `.button-quiet`, `.button-danger`, `.button-danger-quiet`, the `@media (hover: hover)`
  block), `a`, and the console's section from `.console {` on.
- `tests/web/test_style.py`: `test_colours_and_sizes_are_only_tokens`,
  `test_the_colours_are_brand_py_s`, `test_derived_colours_follow_the_formula`,
  `test_text_colour_pairs_meet_wcag_aa`, `test_console_rules_do_not_reach_the_public_form`.
- The design kit's colour roles: primary buttons are asmbly-purple with
  asmbly-purple-80 on hover; ceramics pink marks the studio and its state.

## Goal

In the console, everything you can act on is Asmbly purple: buttons, quiet buttons,
links, the chevron of a row that opens something. Everything that says where things
stand stays ceramics pink: the current step, IDs, the current tab's underline, a chosen
chip or segment, tags, the focus ring. Red stays for delete only. The public drop-off
form looks exactly as it does today. No `<details>` changes here; later phases use these
tokens.

## Files to create

None.

## Files to modify

- `src/asmbly_ceramics/brand.py`: `DERIVED` gains
  `"asmbly-purple-80": ("asmbly-purple", "tint", 0.8)`, which is `#515585`.
- `src/asmbly_ceramics/web/static/app.css`: the new colour and three role tokens in
  `:root`, and the console's action rules (below).
- `tests/web/test_style.py`: contrast pairs for the new roles, and a test that the
  console's action rules use the action tokens and its state rules use the state ones.

## Implementation details

### web

**Tokens (`:root`).**

- With the derived colours: `--asmbly-purple-80: #515585;`. The existing
  `test_derived_colours_follow_the_formula` checks it against `brand.py`.
- Under "What each colour is for":

  ```css
  --action: var(--asmbly-purple);        /* what you can do, in the console */
  --action-hover: var(--asmbly-purple-80);
  --on-action: var(--asmbly-white);
  ```

  `--accent`, `--accent-strong` and `--accent-hover` keep their values and stay the
  public form's button colours and the console's state colours.

**Console rules.** Add them in the console's section, after `.console {`, so every
selector starts at `.console` and `test_console_rules_do_not_reach_the_public_form`
still passes.

```css
.console :is(button, .button) { color: var(--on-action); background: var(--action); }
.console :where(button):disabled { background: var(--action-hover); }
.console :where(a) { color: var(--action); }
.console .button { color: var(--on-action); }
.console .button-quiet { color: var(--action); background: var(--surface); border-color: var(--control-edge); }
.console .button-quiet:disabled { color: var(--muted); background: var(--surface); border-color: var(--control-edge); }
.console .button-danger { color: var(--on-accent); background: var(--danger); }
.console .button-danger-quiet { color: var(--danger); background: var(--surface); border-color: var(--danger); }
@media (hover: hover) {
  .console :is(button, .button):hover:not(:disabled) { background: var(--action-hover); }
  .console :is(button.button-quiet, .button.button-quiet):hover:not(:disabled) { color: var(--on-action); background: var(--action); }
  .console .button-danger:hover:not(:disabled) { background: var(--danger); }
  .console .button-danger-quiet:hover:not(:disabled) { color: var(--on-accent); background: var(--danger); }
}
```

- **Specificity is the trap here.** `.console :is(button, .button)` is (0,2,0) (`:is()`
  takes its most specific argument, `.button`). It beats the bare `.button-quiet`,
  `.button-danger` and `.button-danger-quiet` (0,1,0), and ties with their `.console`
  versions, so those must come **after** it in the file. That is why each is restated
  under `.console`, after the action rule. The existing `.console .button-quiet` rule
  merges into the one above.
- **Disabled.** `.console :where(button):disabled` is (0,2,0) too, so the quiet and
  danger rules after it keep their own backgrounds when disabled. (A plain
  `.console button:disabled` would be (0,2,1) and paint a disabled quiet button purple
  under purple text.) `.console .button-quiet:disabled` restates the public form's
  readable disabled quiet button for the console.
- **Links.** `.console :where(a)` is (0,1,0): it beats the root `a` (0,0,1), but every
  link rule that already says otherwise keeps winning: `.error-summary a` (text), `.chip`
  (text, later in the file), `.tabs a`, `.attention a`, `.page-head nav.actions a` and
  `.list .row-link`. A plain `.console a` (0,1,1) would turn the unchosen chips and the
  error summary's links purple.
- **Rows that open something.** The existing hover rules
  `.list tbody tr:has(.row-link):hover .row-link` and `... .row-go` change from
  `var(--accent-strong)` to `var(--action)` in place (`.list` is the console's only), not
  restated.
- **The band** (pink, white text) keeps its "Sign out" readable. Add
  `.console .console-band .button-quiet` (0,3,0): white text and edge on the band's
  colour, and, in the hover block after the quiet hover rule,
  `.console .console-band :is(button.button-quiet, .button.button-quiet):hover:not(:disabled)`
  (0,6,0), turning white with action text. The band has no links today.
- **Links inside a row** (`.row-link`) keep `--text`. Only their hover colour moves to
  the action colour.
- **These stay pink, as state:** `.steps li[aria-current="step"]`, `.tabs
  a[aria-current="page"]`, `.chip[aria-current="true"]`,
  `.segmented input:checked + label`, `.drop-off-title`, `.drop-off-id`, tags, the
  meter, `.notice`'s edge and `--focus`.
- **The public form's rules aren't touched:** `button, .button`, `a`, `.button-quiet`
  and their hover all keep `--accent-strong`.

Templates don't change. The page looks right on a phone without a change: colour only.

## Tests

In `tests/web/test_style.py`:

- `test_derived_colours_follow_the_formula[asmbly-purple-80]`: the existing
  parametrised test, now over the new name.
- New pairs in `test_text_colour_pairs_meet_wcag_aa`:
  - `("on-action", "action", 4.5)`: buttons.
  - `("on-action", "action-hover", 4.5)`
  - `("action", "surface", 4.5)`: quiet buttons, links on cards.
  - `("action", "canvas", 4.5)`: links on the canvas.
  - `("action", "row-hover", 4.5)`
- `test_console_actions_are_purple_and_state_is_pink`: in the console's section,
  - the bodies of `.console :is(button, .button)`, `.console :where(a)` and
    `.console .button-quiet` use `var(--action)`;
  - `.steps li[aria-current="step"]`, `.tabs a[aria-current="page"]` and
    `.segmented input:checked + label` use `var(--accent-strong)`;
  - no rule pairs `var(--action)` with `aria-current`.
- `test_console_danger_is_restated_after_the_action_rule`: `.console .button-quiet`,
  `.console .button-danger` and `.console .button-danger-quiet` exist and come later in
  the file than `.console :is(button, .button)`, and the band's quiet hover comes after
  the console's quiet hover.
- `test_a_disabled_quiet_button_is_readable` also checks `.console .button-quiet:disabled`
  (muted text on the surface).
- `test_the_public_form_keeps_its_buttons`: the bodies of the root-level
  `button, .button` and `a` rules still use `var(--accent-strong)`.

## Acceptance criteria

1. On a console page, the "Add", "Start firing" and "Save" buttons and every link are
   Asmbly purple; solid buttons hover to `asmbly-purple-80`, quiet buttons hover to
   solid Asmbly purple with white text, and links have no hover colour of their own
   (a hovered table row turns its link and chevron purple).
2. "Delete L-n" is red, solid or outlined, as today.
3. The current step, the current tab's underline, a chosen chip or segment, IDs and
   tags stay ceramics pink.
4. The public form, the received page and the error page look the same as before
   (same colours, same rules).
5. Every new text and background pair meets WCAG AA (4.5:1).

## Verification

- [x] `uv run ruff check . && uv run ruff format --check .`: clean (2026-12-11, run
      again at the branch's head after the whole-branch review's fixes).
- [x] `uv run mypy`: no issues in 234 source files (same run).
- [x] `uv run pytest --cov`: 4237 passed, coverage 99.40% (floor 90%), same run; the 3
      `[awk]` cases of `tests/repo/test_offshore_guardrails.py` fail in this
      container and on `origin/main` too; the cause is not established (suspected
      session tooling) and this branch doesn't touch them. CI's PR check decides.
- Not runnable locally: `.claude/skills/` has no `run` skill, and
  `src/asmbly_ceramics/web/local.py` serves only the drop-off form, not the console.
  The tests read `app.css` as text and cannot compute a cascade, so the check below is
  done by a person after the merge, on stage and prod (decided 2026-12-12).
- [ ] **After the merge, on stage and prod** (not a gate: stage is reached only by the
      merge and prod follows with no pause; decided 2026-12-12): open the console. The
      Sign out button in the band is readable, the buttons and links are purple, Delete
      is red, the current tab's underline is pink, and `/` looks as before.

## Rollout

Nothing reaches AWS beyond the merge's deploy. CSS is served with `?v=<version>`, so
no stale copy is left behind. Undo: a revert pull request.

## Admin actions

None.

## Hand-off

- [x] `--action`, `--action-hover` and `--on-action` exist in `:root`
      (`--asmbly-purple`, `--asmbly-purple-80`, `--asmbly-white`); `brand.py`'s
      `DERIVED` has `asmbly-purple-80`.
- [x] Console buttons and links use the action tokens; the state tokens are unchanged.
      The rules sit right after `.console {` in `app.css`: `.console :is(button, .button)`,
      `.console :where(button):disabled`, `.console :where(a)`, then the quiet, disabled
      quiet and danger rules, then `.console .console-band .button-quiet` (Sign out on the
      band; it is (0,3,0), so it doesn't depend on order), and their hover rules.
      A new console control that wants its own colours needs a rule of at least (0,2,0)
      after these, or a `:where()` link rule's (0,1,0), at rest only. Its hover must
      beat `.console :is(button, .button):hover:not(:disabled)`, which is (0,4,0): give
      it a hover rule of at least (0,4,0) after that one.
- [x] `test_console_actions_are_purple_and_state_is_pink` (in `tests/web/test_style.py`)
      is where later phases add their selectors.
- `test_console_rules_do_not_reach_the_public_form` now splits a selector list only on
  its top-level commas (`_top_level`), so `:is(a, b)` is one selector.
- Not done here: the screenshots on the fakes. They cannot be taken as the plan wrote
  them: `.claude/skills/` has no `run` skill, and `web/local.py` serves only the
  drop-off form, not the console. A static page with the console's markup and
  `app.css`, rendered in headless Chrome, showed purple actions, pink state, red delete
  and the public form's buttons unchanged. The tests match strings and cannot compute
  a cascade, so the stage check (Verification) is done by a person after the merge, on
  stage and prod (decided 2026-12-12).
- `test_only_console_rules_use_the_action_colours` fails on any rule painting with
  `--action` that doesn't start at `.console` or a console-only class;
  `test_classes_on_console_links_beat_the_link_rule_by_order` keeps every one-class
  colour rule (`.chip`) after `.console :where(a)`.
