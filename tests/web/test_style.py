"""`app.css`: tokens only in `:root`, the brand's values, tap targets, and contrast."""

import re
from pathlib import Path

import pytest

import asmbly_ceramics.web
from asmbly_ceramics.brand import COLOURS, DERIVED

WEB = Path(asmbly_ceramics.web.__file__).parent
CSS = re.sub(r"/\*.*?\*/", "", (WEB / "static" / "app.css").read_text(), flags=re.DOTALL)
ROOT_MATCH = re.search(r":root\s*\{(.*?)\}", CSS, flags=re.DOTALL)
assert ROOT_MATCH is not None
ROOT = ROOT_MATCH.group(1)
REST = CSS[ROOT_MATCH.end() :]
TOKENS: dict[str, str] = dict(re.findall(r"--([a-z0-9-]+):\s*([^;]+);", ROOT))
LITERAL = re.compile(r"#[0-9a-fA-F]{3,8}\b|\brgba?\(|\bhsla?\(|(?<![\w-])\d*\.?\d+(px|rem|em|%|vh|vw|pt)\b")


def colour(name: str) -> str:
    """A token's colour, following `var(--other)` references."""
    value = TOKENS[name].strip()
    while value.startswith("var(--"):
        value = TOKENS[value[len("var(--") : -1]].strip()
    return value


def rgb(hex_colour: str) -> tuple[int, int, int]:
    value = hex_colour.lstrip("#")
    return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)


def luminance(hex_colour: str) -> float:
    def channel(c: int) -> float:
        s = c / 255
        return s / 12.92 if s <= 0.04045 else ((s + 0.055) / 1.055) ** 2.4

    r, g, b = (channel(c) for c in rgb(hex_colour))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: str, b: str) -> float:
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def test_colours_and_sizes_are_only_tokens() -> None:
    declarations = re.findall(r"([a-z-]+)\s*:\s*([^;{}]+);", REST)
    assert len(declarations) > 50
    problems = [f"{name}: {value}" for name, value in declarations if LITERAL.search(value)]
    assert problems == []


def test_the_colours_are_brand_py_s() -> None:
    for name, value in COLOURS.items():
        assert TOKENS[name].lower() == value.lower(), name


@pytest.mark.parametrize("name", sorted(DERIVED))
def test_derived_colours_follow_the_formula(name: str) -> None:
    base, how, share = DERIVED[name]
    other = COLOURS["midnight-black"] if how == "shade" else COLOURS["asmbly-white"]
    expected = [share * a + (1 - share) * b for a, b in zip(rgb(COLOURS[base]), rgb(other), strict=True)]
    actual = rgb(COLOURS[name])
    assert all(abs(e - a) <= 2 for e, a in zip(expected, actual, strict=True)), name


def test_buttons_and_inputs_are_at_least_44px() -> None:
    assert TOKENS["tap-target"].strip() == "2.75rem"
    rules = dict(re.findall(r"([^{}]+)\{([^{}]*)\}", REST))
    for selector in ("button, .button", 'input[type="file"]', ".choice", ".segmented label"):
        body = next(body for sel, body in rules.items() if sel.strip() == selector)
        assert "min-height: var(--tap-target)" in body, selector
    text_inputs = next(body for sel, body in rules.items() if sel.strip().startswith('input[type="text"]'))
    assert "min-height: var(--tap-target)" in text_inputs
    assert "font-size: var(--font-size-body)" in text_inputs  # 16px: iOS doesn't zoom
    assert TOKENS["font-size-body"].strip() == "1rem"


def test_cancel_links_are_at_least_44px() -> None:
    rules = dict(re.findall(r"([^{}]+)\{([^{}]*)\}", REST))
    body = next(body for sel, body in rules.items() if sel.strip() == ".cancel")
    assert "min-height: var(--tap-target)" in body
    for template in ("drop_off.html", "reject_preview.html"):
        page = (WEB / "templates" / "console" / template).read_text()
        assert '<a class="cancel" href="/console/drop-offs/{{ drop_off.id }}">Cancel</a>' in page, template


def test_action_links_are_at_least_44px() -> None:
    """The settings section nav, the view switch and the weeks' links are tapped at the
    kiln, as the buttons are. No drop-down is left, so no `summary` rule either."""
    rules = dict(re.findall(r"([^{}]+)\{([^{}]*)\}", REST))
    for selector in (".actions a", ".section-nav a", ".chip"):
        body = next(body for sel, body in rules.items() if sel.strip() == selector)
        assert "min-height: var(--tap-target)" in body, selector
    assert not any(re.search(r"(^|[\s,>])(summary|details)\b", sel) for sel in rules), (
        "a drop-down rule is left"
    )
    assert "row-extra" not in CSS
    settings = (WEB / "templates" / "console" / "settings" / "list.html").read_text()
    assert '<a class="chip" href="{{ active_href }}"' in settings  # the view switch's links are chips
    layout = (WEB / "templates" / "console" / "settings" / "_layout.html").read_text()
    assert '<nav class="section-nav" aria-label="Settings sections">' in layout
    counts = (WEB / "templates" / "console" / "counts.html").read_text()
    assert '<nav class="actions" aria-label="Weeks">' in counts


@pytest.mark.parametrize(
    ("foreground", "background", "minimum"),
    [
        ("text", "page-bg", 7.0),  # readable in sunlight
        ("text", "error-bg", 4.5),
        ("text", "notice-bg", 4.5),
        ("text", "field-bg", 4.5),
        ("accent-strong", "page-bg", 4.5),  # the ID, links
        ("on-accent", "accent-strong", 4.5),  # buttons
        ("on-accent", "accent-hover", 4.5),
        ("on-accent", "danger", 4.5),  # "Delete L-4"
        ("danger", "surface", 4.5),  # the red-outlined "Delete L-4…" at the top of the page
        ("on-band", "band-bg", 4.5),  # the logo band
        ("on-accent", "accent", 3.0),  # large h1 and the icon only
        ("error-edge", "page-bg", 3.0),
        ("error-edge", "error-bg", 3.0),
        ("focus", "page-bg", 3.0),
        ("line", "page-bg", 3.0),  # input edges
        ("text", "canvas", 7.0),  # the console's canvas
        ("muted", "canvas", 4.5),  # the console's secondary text
        ("muted", "surface", 4.5),
        ("accent-strong", "canvas", 4.5),  # IDs and the current step on the canvas
        ("tag-text", "tag-bg", 4.5),
        ("line", "canvas", 3.0),
        ("control-edge", "surface", 3.0),  # quiet buttons, chips, the weeks
        ("control-edge", "canvas", 3.0),
        ("accent-strong", "row-hover", 4.5),  # an ID on a hovered row
        ("muted", "row-hover", 4.5),
        ("on-action", "action", 4.5),  # the console's buttons
        ("on-action", "action-hover", 4.5),
        ("action", "surface", 4.5),  # quiet buttons, links on cards
        ("action", "canvas", 4.5),  # links on the canvas
        ("action", "row-hover", 4.5),  # a hovered row's link and chevron
        ("action", "error-bg", 4.5),  # a link in an error message
        ("action", "notice-bg", 4.5),  # a link in a notice, or an edit panel's Cancel
        ("accent-strong", "surface", 4.5),  # a done status step's tick and label
        ("muted", "notice-bg", 4.5),  # a hint in an edit panel
        ("control-edge", "notice-bg", 3.0),  # the waiting tray's dashed edge
    ],
)
def test_text_colour_pairs_meet_wcag_aa(foreground: str, background: str, minimum: float) -> None:
    assert contrast(colour(foreground), colour(background)) >= minimum


def test_no_template_has_inline_style_or_script() -> None:
    for path in (WEB / "templates").rglob("*"):
        if path.is_file():
            text = path.read_text().lower()
            assert "style=" not in text, path
            assert "<style" not in text, path
            assert not re.search(r"<script(?![^>]*\bsrc=)", text), path


def _public_classes() -> set[str]:
    """Every class the public form's pages and script use."""
    names: set[str] = set()
    sources = [
        *(WEB / "templates").glob("*.html"),
        *(WEB / "templates" / "partials" / name for name in ("field.html", "logo.svg", "ceramics-icon.svg")),
        WEB / "static" / "upload.js",
    ]
    for path in sources:
        text = re.sub(r"\{[%{#].*?[%}#]\}", " ", path.read_text())
        for value in re.findall(r'class="([^"]*)"', text):
            names |= set(value.split())
        for value in re.findall(r"class(?:Name\s*=|List\.add\()\s*[\"']([^\"']+)", text):
            names |= set(value.split())
    return names


def _top_level(selectors: str) -> list[str]:
    """A selector list split on its own commas, not those inside `:is()` or `:where()`."""
    parts: list[str] = []
    depth = start = 0
    for i, char in enumerate(selectors):
        depth += {"(": 1, ")": -1}.get(char, 0)
        if char == "," and depth == 0:
            parts.append(selectors[start:i])
            start = i + 1
    return [*parts, selectors[start:]]


def test_console_rules_do_not_reach_the_public_form() -> None:
    """A rule in the console's section starts at .console, .page-console, or a class
    only the console uses, so the public form looks as it did."""
    assert _top_level(".photos, .console :is(button, .button)") == [
        ".photos",
        " .console :is(button, .button)",
    ]
    public = _public_classes()
    assert {"photos", "photo-item", "field", "notice"} <= public
    section = REST[REST.index(".console {") :]
    problems = []
    for selectors, _ in re.findall(r"([^{}]+)\{([^{}]*)\}", section):
        for selector in _top_level(selectors):
            first = re.search(r"\.([a-z][a-z0-9-]*)", selector)
            if first is not None and first.group(1) in public:
                problems.append(selector.strip())
    assert problems == []


def test_rows_that_open_something_are_one_link_with_a_chevron() -> None:
    """A table row that opens a drop-off or a load is one stretched link (.row-link) and
    ends in a chevron cell (.row-go); no row carries a bare underlined "Open" link."""
    rules = dict(re.findall(r"([^{}]+)\{([^{}]*)\}", REST))
    stretched = next(body for sel, body in rules.items() if sel.strip() == ".list .row-link::after")
    assert "position: absolute" in stretched
    assert "inset: var(--none)" in stretched
    lifted = next(body for sel, body in rules.items() if ":is(form, button, input, select)" in sel)
    assert "z-index" in lifted  # a row's own buttons stay clickable above the link
    pages = {
        "loads.html": 2,
        "waiting.html": 1,
        "load.html": 1,
        "counts.html": 1,
        "emails.html": 1,
        "firing_log.html": 1,
    }
    for name, tables in pages.items():
        page = (WEB / "templates" / "console" / name).read_text()
        assert page.count('class="row-link') == tables, name
        assert page.count('<td class="row-go"></td>') == tables, name
        assert ">Open</a>" not in page, name


def test_a_hidden_file_input_stays_hidden() -> None:
    """`input[type="file"]` sets `display: block`, which would beat the `hidden` attribute
    and show the camera input as a second, unlabeled picker."""
    rules = dict(re.findall(r"([^{}]+)\{([^{}]*)\}", REST))
    body = next(body for sel, body in rules.items() if sel.strip() == 'input[type="file"][hidden]')
    assert "display: none" in body
    assert REST.index('input[type="file"][hidden]') > REST.index('input[type="file"] {')


def test_a_disabled_quiet_button_is_readable() -> None:
    """`button:disabled` paints the accent-hover background; the quiet button must set its
    own, or its accent text sits on it at about 1.3:1."""
    rules = dict(re.findall(r"([^{}]+)\{([^{}]*)\}", REST))
    for selector in (".button-quiet:disabled", ".console .button-quiet:disabled"):
        body = next(body for sel, body in rules.items() if sel.strip() == selector)
        assert "background: var(--surface)" in body, selector
        assert "color: var(--muted)" in body, selector
    # The console's disabled rule stays at (0,2,0), so the quiet rule after it wins.
    assert REST.index(".console :where(button):disabled") < REST.index(".console .button-quiet {")


def test_the_hidden_take_a_photo_button_stays_hidden() -> None:
    """`button, .button` sets `display: inline-flex`; the button stays hidden until the
    script shows it only because the global `[hidden]` rule comes after it."""
    assert REST.index("button, .button {") < REST.index("\n[hidden] { display: none; }")


def _console_rules() -> list[tuple[str, str]]:
    """The console section's rules, as (selector, body), media blocks flattened."""
    section = REST[REST.index(".console {") :]
    return [(sel.strip(), body) for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", section)]


def _body(rules: list[tuple[str, str]], selector: str) -> str:
    return next(body for sel, body in rules if sel.split("\n")[-1].strip() == selector)


def test_console_actions_are_purple_and_state_is_pink() -> None:
    """In the console, what you can do is Asmbly purple and where things stand is
    ceramics pink. Later phases add their selectors here."""
    rules = _console_rules()
    for selector in (".console :is(button, .button)", ".console :where(a)", ".console .button-quiet"):
        assert "var(--action)" in _body(rules, selector), selector
    for selector in (
        '.steps li[aria-current="step"]',
        ".steps .step-done",
        '.tabs a[aria-current="page"]',
        '.chip[aria-current="true"]',
        ".segmented input:checked + label",
        ".load-card",  # the load's top edge: this is the load
        '.section-nav a[aria-current="page"]',  # the open settings section
        ".console .edit-panel",  # an edit panel is state, wherever it opens
    ):
        assert "var(--accent-strong)" in _body(rules, selector), selector
    # What is only waiting is a tinted, dashed box, never the load's pink edge.
    for selector in (".waiting-tray", ".waiting-folded"):
        body = _body(rules, selector)
        assert "var(--notice-bg)" in body, selector
        assert "dashed var(--control-edge)" in body, selector
        assert "accent" not in body, selector
    for selector in (
        ".list tbody tr:has(.row-link):hover .row-link",
        ".list tbody tr:has(.row-link):hover .row-go",
    ):
        assert "color: var(--action)" in _body(rules, selector), selector
    # The next status step is the one action among the steps: its button keeps the console's
    # purple, so its rule sets the shape only, never a colour.
    next_step = _body(rules, ".steps .step-next button")
    assert "color" not in next_step
    assert "background" not in next_step
    assert "min-height: var(--tap-target)" in next_step
    # One rule colours every edit panel; the places that open one set only their margin.
    painted = [sel.split("\n")[-1].strip() for sel, body in rules if "edit-panel" in sel and "accent" in body]
    assert painted == [".console .edit-panel"]
    assert colour("action") == COLOURS["asmbly-purple"]
    assert colour("action-hover") == COLOURS["asmbly-purple-80"]
    assert [sel for sel, body in rules if "aria-current" in sel and "var(--action" in body] == []


def test_console_danger_is_restated_after_the_action_rule() -> None:
    """`.console :is(button, .button)` is (0,2,0): the quiet and danger rules tie with it,
    so they must come after it or a delete button turns purple."""
    action = REST.index(".console :is(button, .button) {")
    for selector in (
        ".console .button-quiet {",
        ".console .button-danger {",
        ".console .button-danger-quiet {",
    ):
        assert REST.index(selector) > action, selector
    hover = REST.index(".console :is(button.button-quiet, .button.button-quiet):hover:not(:disabled)")
    for selector in (
        ".console .button-danger:hover:not(:disabled)",
        ".console .button-danger-quiet:hover:not(:disabled)",
    ):
        assert REST.index(selector) > REST.index(".console :is(button, .button):hover:not(:disabled)"), (
            selector
        )
    band = REST.index(
        ".console .console-band :is(button.button-quiet, .button.button-quiet):hover:not(:disabled)"
    )
    assert band > hover
    rules = _console_rules()
    assert "var(--danger)" in _body(rules, ".console .button-danger")
    assert "var(--danger)" in _body(rules, ".console .button-danger-quiet")
    sign_out = _body(rules, ".console .console-band .button-quiet")
    assert "color: var(--on-accent)" in sign_out
    assert "background: var(--accent-strong)" in sign_out


def test_the_load_page_steps_read_without_colour() -> None:
    """A done step carries a tick from a token (and a hidden word in the page), a later one
    a dashed edge: neither is said by colour alone. The steps' old drop-downs are gone."""
    rules = _console_rules()
    assert TOKENS["glyph-done"].strip() == '"✓"'
    assert "content: var(--glyph-done)" in _body(rules, ".steps .step-done::before")
    assert "border-style: dashed" in _body(rules, ".steps .step-later")
    for gone in (".step-correct", ".steps-who", ".step-who", ".step-when", ".step-icon", ".record-edit"):
        assert gone not in CSS, gone
    assert "details.panel" not in CSS
    for selector in (".timeline li > a", ".read-edit a"):  # an Edit is tapped at the kiln
        assert "min-height: var(--tap-target)" in _body(rules, selector), selector
    steps = (WEB / "templates" / "console" / "_steps.html").read_text()
    assert '<span class="visually-hidden">, done</span>' in steps


def test_the_public_form_keeps_its_buttons() -> None:
    """The root-level button and link rules keep the ceramics shade: the drop-off form,
    the received page and the error page look as they did."""
    rules = dict(re.findall(r"([^{}]+)\{([^{}]*)\}", REST[: REST.index(".console {")]))
    for selector in ("button, .button", "a", ".button-quiet"):
        body = next(body for sel, body in rules.items() if sel.strip() == selector)
        assert "var(--accent-strong)" in body, selector
        assert "var(--action" not in body, selector
    assert "var(--action" not in REST[: REST.index(".console {")]


def test_only_console_rules_use_the_action_colours() -> None:
    """Every rule that paints with `--action` starts at `.console` or at a class only the
    console uses. A bare `a { ... }` or `button:hover { ... }` anywhere in the file would
    repaint the public form purple."""
    public = _public_classes()
    problems = []
    for selectors, body in re.findall(r"([^{}]+)\{([^{}]*)\}", REST):
        if "var(--action" not in body:
            continue
        for selector in _top_level(selectors):
            first = re.match(r"\.([a-z][a-z0-9-]*)", selector.strip())
            if first is None or (first.group(1) != "console" and first.group(1) in public):
                problems.append(selector.strip())
    assert problems == []
    assert "list" not in public  # the row-hover rules start at .list


def test_classes_on_console_links_beat_the_link_rule_by_order() -> None:
    """`.console :where(a)` is (0,1,0), the same as `.chip` or any one-class rule on a
    link, so each of those must come after it or the link turns purple."""
    link = REST.index(".console :where(a) {")
    later = [
        (match.start(), selector.strip())
        for match in re.finditer(r"([^{}]+)\{([^{}]*)\}", REST[REST.index(".console {") :])
        for selector in _top_level(match.group(1))
        if re.fullmatch(r"\.[a-z][a-z0-9-]*", selector.strip()) and "color:" in match.group(2)
    ]
    assert ".chip" in [selector for _, selector in later]
    start = REST.index(".console {")
    assert [selector for position, selector in later if start + position < link] == []


def test_a_table_box_holds_its_hidden_labels() -> None:
    """`.table-box` is the containing block of its `.visually-hidden` labels (absolute), so
    a label far down a long table can't widen a phone's page past the box that scrolls."""
    rules = _console_rules() + list(re.findall(r"([^{}]+)\{([^{}]*)\}", REST))
    body = next(body for sel, body in rules if sel.strip() == ".table-box")
    assert "position: relative" in body
    assert "overflow-x: auto" in body


def test_the_waiting_tray_s_rows_fit_the_tray() -> None:
    """The tray is narrow beside the load (and on a phone): each row is a grid that stacks
    its ID, name, pieces and firing type, so no Add is past the tray's edge; the load and
    the tray sit side by side only from 64rem, where the load's Remove fits its column."""
    rules = [(sel.strip(), body) for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", REST)]
    row = _body(rules, ".tray-list tbody tr")
    assert "display: grid" in row
    assert "minmax(var(--none), 1fr)" in row
    assert "white-space: nowrap" not in _body(rules, ".tray-list td")
    assert "overflow-wrap: anywhere" in _body(rules, ".tray-list td")
    for area in ("select", "photo", "id", "name", "pieces", "firing", "add"):
        assert f"grid-area: {area}" in _body(rules, f".tray-list .tray-{area}"), area
    assert "clip-path: inset(50%)" in _body(rules, ".tray-list thead")  # kept for a screen reader
    wide = REST[REST.index("@media (min-width: 64rem)") :]
    assert wide.index(".load-columns") < wide.index("}")
    assert (
        ".load-columns {"
        not in REST[REST.index("@media (min-width: 48rem)") : REST.index("@media (min-width: 64rem)")]
    )
    tray = (WEB / "templates" / "console" / "_waiting_tray.html").read_text()
    assert '<table class="list tray-list" role="table">' in tray
    assert tray.count('role="cell"') == 7


def test_settings_tables_line_up_their_numbers_and_keep_edit_on_a_phone() -> None:
    """Kilns' counts are right-aligned in tabular figures; on a phone "In use" gives way so
    each row's Edit stays on screen, and from 48rem it is back. An edit row's panel sets only
    its margin: its colour is the one `.console .edit-panel` rule's."""
    rules = _console_rules()
    number = _body(rules, ".settings-section .list .num")
    assert "text-align: right" in number
    assert "font-variant-numeric: tabular-nums" in number
    assert "display: none" in _body(rules, ".settings-section .list .use-col")
    wide = REST[REST.index("@media (min-width: 48rem)") :]
    wide = wide[: wide.index("\n}\n")]
    assert ".settings-section .list .use-col { display: table-cell; }" in wide
    panel = _body(rules, ".edit-row .edit-panel")
    assert panel.strip().startswith("margin:")
    assert panel.count(":") == 1
    for table in ("_kilns_table.html", "_firing_types_table.html", "_clay_bodies_table.html"):
        page = (WEB / "templates" / "console" / "settings" / table).read_text()
        assert page.count("use-col") == 2, table  # its header and its cell
