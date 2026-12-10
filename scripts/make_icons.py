"""Draws the site's icons from the studio's mark and colours (#64):

    uv run python scripts/make_icons.py               # writes src/asmbly_ceramics/web/static/branding/
    uv run python scripts/make_icons.py --check DIR   # writes them to DIR instead (the test)

The mark is the one path in `web/templates/partials/ceramics-icon.svg`, on a 38.4 square:
its first subpath is the square, filled with `brand.CERAMICS`; the others (the pot and
the two side pieces) are holes, filled with the background. It writes:

- `icon.svg`: the same path, filled with `CERAMICS`;
- `favicon.ico`: 16, 32 and 48 px, on transparency;
- `apple-touch-icon.png`: 180 x 180, RGB (iOS fills transparency with black), the mark
  144 px wide on `brand.ASMBLY_WHITE` with an 18 px margin.

Each bitmap is drawn at 8 times its size and downsampled. Nothing from a camera is
involved, and no metadata is written.
"""

import re
import sys
from collections.abc import Sequence
from pathlib import Path

from PIL import Image, ImageDraw

from asmbly_ceramics.brand import ASMBLY_WHITE, CERAMICS

WEB = Path(__file__).resolve().parent.parent / "src" / "asmbly_ceramics" / "web"
MARK = WEB / "templates" / "partials" / "ceramics-icon.svg"
BRANDING = WEB / "static" / "branding"
VIEWBOX = 38.4
OVERSAMPLE = 8
CURVE_SEGMENTS = 16
ICO_SIZES = (16, 32, 48)
TOUCH_SIZE = 180
TOUCH_MARGIN = 18  # the mark is TOUCH_SIZE - 2 * TOUCH_MARGIN = 144 px wide
SVG_NAME = "icon.svg"
ICO_NAME = "favicon.ico"
TOUCH_NAME = "apple-touch-icon.png"

_D = re.compile(r'<path d="([^"]+)"')
_TOKEN = re.compile(r"\s*,?\s*([A-Za-z]|[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)")
_ARGS = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "Z": 0}

Point = tuple[float, float]


def mark_path() -> str:
    """The `d` of the partial's one path."""
    found = _D.findall(MARK.read_text())
    if len(found) != 1:
        raise ValueError("the mark holds one path")
    return str(found[0])


def _tokens(d: str) -> list[str]:
    tokens: list[str] = []
    position = 0
    text = d.strip()
    while position < len(text):
        match = _TOKEN.match(text, position)
        if match is None:
            raise ValueError(f"unreadable path data at {position}")
        tokens.append(match.group(1))
        position = match.end()
    return tokens


def subpaths(d: str) -> list[list[Point]]:
    """Each subpath of `d` as a closed polygon, its curves flattened. Reads `M`, `L`,
    `H`, `V`, `C` and `Z`, absolute and relative, with implicit repeats; any other
    command is a `ValueError`, so a change to the mark that needs more fails loudly."""
    tokens = _tokens(d)
    paths: list[list[Point]] = []
    current: list[Point] = []
    x = y = 0.0
    start: Point = (0.0, 0.0)
    command = ""
    i = 0
    while i < len(tokens):
        if tokens[i].isalpha():
            command = tokens[i]
            i += 1
            if command.upper() not in _ARGS:
                raise ValueError(f"the path reader doesn't know {command!r}")
        elif not command or command.upper() == "Z":
            raise ValueError("a number with no command")
        upper, relative = command.upper(), command.islower()
        count = _ARGS[upper]
        given = tokens[i : i + count]
        if len(given) != count or any(t.isalpha() for t in given):
            raise ValueError(f"{command!r} needs {count} numbers")
        args = [float(t) for t in given]
        i += count
        dx, dy = (x, y) if relative else (0.0, 0.0)
        if upper == "M":
            if current:
                paths.append(current)
            x, y = args[0] + dx, args[1] + dy
            start = (x, y)
            current = [start]
            command = "l" if relative else "L"  # later pairs are lines
        elif upper == "L":
            x, y = args[0] + dx, args[1] + dy
            current.append((x, y))
        elif upper == "H":
            x = args[0] + dx
            current.append((x, y))
        elif upper == "V":
            y = args[0] + dy
            current.append((x, y))
        elif upper == "C":
            p0 = (x, y)
            p1 = (args[0] + dx, args[1] + dy)
            p2 = (args[2] + dx, args[3] + dy)
            p3 = (args[4] + dx, args[5] + dy)
            current.extend(_cubic(p0, p1, p2, p3))
            x, y = p3
        else:  # Z
            x, y = start
    if current:
        paths.append(current)
    return paths


def _cubic(p0: Point, p1: Point, p2: Point, p3: Point) -> list[Point]:
    points: list[Point] = []
    for step in range(1, CURVE_SEGMENTS + 1):
        t = step / CURVE_SEGMENTS
        u = 1 - t
        points.append(
            (
                u**3 * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t**3 * p3[0],
                u**3 * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t**3 * p3[1],
            )
        )
    return points


def _rgb(colour: str) -> tuple[int, int, int]:
    value = colour.lstrip("#")
    return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)


def draw(
    paths: Sequence[Sequence[Point]], size: int, margin: int, background: tuple[int, ...], mode: str
) -> Image.Image:
    """The mark on a `size` square, `margin` px in from each side."""
    scale = (size - 2 * margin) * OVERSAMPLE / VIEWBOX
    offset = margin * OVERSAMPLE
    big = Image.new(mode, (size * OVERSAMPLE, size * OVERSAMPLE), background)
    pen = ImageDraw.Draw(big)
    for index, path in enumerate(paths):
        polygon = [(offset + px * scale, offset + py * scale) for px, py in path]
        ink = (*_rgb(CERAMICS), 255)[: len(background)] if index == 0 else background
        pen.polygon(polygon, fill=ink)
    return big.resize((size, size), Image.Resampling.LANCZOS)


def svg(d: str) -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {VIEWBOX} {VIEWBOX}">'
        f'<path fill="{CERAMICS}" d="{d}"/></svg>\n'
    )


def write(directory: Path) -> list[Path]:
    """Writes the three icons into `directory` and returns their paths."""
    d = mark_path()
    paths = subpaths(d)
    directory.mkdir(parents=True, exist_ok=True)
    svg_file, ico_file, touch_file = directory / SVG_NAME, directory / ICO_NAME, directory / TOUCH_NAME
    svg_file.write_text(svg(d))
    clear = (0, 0, 0, 0)
    icons = [draw(paths, size, 0, clear, "RGBA") for size in ICO_SIZES]
    icons[-1].save(
        ico_file, format="ICO", sizes=[(size, size) for size in ICO_SIZES], append_images=icons[:-1]
    )
    draw(paths, TOUCH_SIZE, TOUCH_MARGIN, _rgb(ASMBLY_WHITE), "RGB").save(touch_file, format="PNG")
    return [svg_file, ico_file, touch_file]


def main(argv: list[str]) -> int:
    if argv == []:
        target = BRANDING
    elif len(argv) == 2 and argv[0] == "--check":
        target = Path(argv[1])
    else:
        print("usage: make_icons.py [--check DIR]", file=sys.stderr)
        return 2
    for path in write(target):
        print(f"wrote {path.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
