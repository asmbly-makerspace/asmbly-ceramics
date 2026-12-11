# Phase 2: Colour roles: purple acts, pink shows state

> **Status:** [ ] Pending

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
.console button:disabled { background: var(--action-hover); }
.console a { color: var(--action); }
.console .button { color: var(--on-action); }
.console .button-quiet { color: var(--action); background: var(--surface); border-color: var(--control-edge); }
.console .button-danger { color: var(--on-accent); background: var(--danger); }
.console .button-danger-quiet { color: var(--danger); background: var(--surface); border-color: var(--danger); }
@media (hover: hover) {
  .console :is(button, .button):hover:not(:disabled) { background: var(--action-hover); }
  .console :is(button.button-quiet, .button.button-quiet):hover:not(:disabled) { color: var(--on-action); background: var(--action); }
  .console .button-danger:hover:not(:disabled) { background: var(--danger); }
  .console .button-danger-quiet:hover:not(:disabled) { color: var(--on-accent); background: var(--danger); }
  .console .list tbody tr:has(.row-link):hover :is(.row-link, .row-go) { color: var(--action); }
}
```

- **Specificity is the trap here.** `.console :is(button, .button)` is (0,1,1) and
  beats the bare `.button-danger` (0,1,0). That is why each danger rule is restated
  under `.console`, after the action rule. The existing `.console .button-quiet` rule
  merges into the one above.
- **The band** (pink, white text) keeps its "Sign out" readable. Add
  `.console-band .button-quiet` for that: white text and edge on the band, turning
  white with action text on hover. Band links stay `--on-accent`.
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
  - the bodies of `.console :is(button, .button)`, `.console a` and
    `.console .button-quiet` use `var(--action)`;
  - `.steps li[aria-current="step"]`, `.tabs a[aria-current="page"]` and
    `.segmented input:checked + label` use `var(--accent-strong)`;
  - no rule pairs `var(--action)` with `aria-current`.
- `test_console_danger_is_restated_after_the_action_rule`: `.console .button-danger`
  and `.console .button-danger-quiet` exist and come later in the file than
  `.console :is(button, .button)`.
- `test_the_public_form_keeps_its_buttons`: the bodies of the root-level
  `button, .button` and `a` rules still use `var(--accent-strong)`.

## Acceptance criteria

1. On a console page, the "Add", "Start firing", "Save" and quiet buttons and every
   link are Asmbly purple, and hover to `asmbly-purple-80`.
2. "Delete L-n" is red, solid or outlined, as today.
3. The current step, the current tab's underline, a chosen chip or segment, IDs and
   tags stay ceramics pink.
4. The public form, the received page and the error page look the same as before
   (same colours, same rules).
5. Every new text and background pair meets WCAG AA (4.5:1).

## Verification

- [ ] `uv run ruff check . && uv run ruff format --check .`
- [ ] `uv run mypy`
- [ ] `uv run pytest --cov`
- [ ] Locally, with the `run` skill on the fakes:
  - screenshots of `/console/waiting`, a load, a drop-off and `/console/settings`
    show purple actions, pink state, and red Delete;
  - a screenshot of `/` matches today's.
- [ ] After the merge, on stage: open the console. The Sign out button in the band is
      readable, the buttons are purple, and the current tab's underline is pink.

## Rollout

Nothing reaches AWS beyond the merge's deploy. CSS is served with `?v=<version>`, so
no stale copy is left behind. Undo: a revert pull request.

## Admin actions

None.

## Hand-off

- [ ] `--action`, `--action-hover` and `--on-action` exist in `:root`.
- [ ] Console buttons and links use the action tokens; the state tokens are unchanged.
- [ ] `test_console_actions_are_purple_and_state_is_pink` is where later phases add
      their selectors.
