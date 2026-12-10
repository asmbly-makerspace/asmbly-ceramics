"""The site's icons (#64): the form's app answers the root paths browsers ask for on
their own, every page links the icons as versioned static files, and the icons are
drawn by `scripts/make_icons.py` from the studio's mark and colours."""

import re
from pathlib import Path

import pytest
from PIL import IcoImagePlugin, Image

from asmbly_ceramics.brand import ASMBLY_WHITE, CERAMICS
from asmbly_ceramics.web.app import BRANDING, ICON_FILES, STATIC
from asmbly_ceramics.web.security import CACHE_ICON
from scripts import make_icons
from tests.web.conftest import VERSION, Site
from tests.web.console.conftest import Console
from tests.web.console.conftest import console as console  # the console's app on the fakes
from tests.web.test_security import assert_secure

TEMPLATES = Path(make_icons.WEB) / "templates"
_LINKS = re.compile(r'<link rel="(?:icon|apple-touch-icon)" href="([^"]+)"')
_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".ico", ".heic", ".bmp", ".tif", ".tiff"}


def rgb(colour: str) -> tuple[int, int, int]:
    value = colour.lstrip("#")
    return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)


def test_the_root_icons_answer_with_an_image_and_a_weeks_cache(site: Site) -> None:
    assert set(ICON_FILES) == {"/favicon.ico", "/apple-touch-icon.png", "/apple-touch-icon-precomposed.png"}
    for path, (name, media_type) in ICON_FILES.items():
        answer = site.client.get(path)
        assert answer.status_code == 200
        assert answer.headers["content-type"] == media_type
        assert answer.content == (BRANDING / name).read_bytes()
        assert_secure(answer, cache=CACHE_ICON)
        head = site.client.head(path)
        assert head.status_code == 200
        assert head.content == b""
        assert_secure(head, cache=CACHE_ICON)


def test_a_root_icon_cannot_be_posted(site: Site) -> None:
    answer = site.client.post("/favicon.ico")
    assert answer.status_code == 405
    assert_secure(answer)


def test_the_console_app_has_no_root_icon_route(console: Console) -> None:
    for path in ICON_FILES:
        answer = console.get(path)
        assert answer.status_code == 404
        assert answer.headers["cache-control"] == "no-store"


def assert_links_icons(html: str, static_root: str) -> None:
    hrefs = _LINKS.findall(html)
    assert sorted(hrefs) == sorted(
        f"{static_root}/branding/{name}?v={VERSION}"
        for name in ("favicon.ico", "icon.svg", "apple-touch-icon.png")
    )


def test_every_page_links_its_icons_as_versioned_static_files(site: Site, console: Console) -> None:
    assert_links_icons(site.client.get("/").text, "/static")
    site.submit(site.details())
    received = site.client.get("/drop-off/received")
    assert received.status_code == 200
    assert_links_icons(received.text, "/static")
    form_error = site.client.get("/no-such-page")
    assert form_error.status_code == 404
    assert_links_icons(form_error.text, "/static")
    console.sign_in()
    waiting = console.get("/console")
    assert waiting.status_code == 200
    assert_links_icons(waiting.text, "/console/static")
    console_error = console.get("/console/no-such-page")
    assert console_error.status_code == 404
    assert_links_icons(console_error.text, "/console/static")


def test_every_static_reference_in_a_template_is_versioned() -> None:
    """So no link escapes the rule that only `?v=<this deploy's version>` is cached for a year."""
    references = 0
    for template in TEMPLATES.rglob("*.html"):
        text = template.read_text()
        for match in re.finditer(r"(?:/static/|\{\{ static_root \}\}/)[^\"']*", text):
            references += 1
            assert match.group(0).endswith("?v={{ version }}"), f"{template.name}: {match.group(0)}"
    assert references >= 5  # the stylesheet, the upload script and the three icons


def test_the_icons_are_drawn_from_the_brand() -> None:
    touch = Image.open(BRANDING / "apple-touch-icon.png")
    assert touch.size == (180, 180)
    assert touch.mode == "RGB"
    assert touch.getpixel((0, 0)) == rgb(ASMBLY_WHITE)  # the margin
    assert touch.getpixel((22, 22)) == rgb(CERAMICS)  # just inside the square's corner
    scale = (make_icons.TOUCH_SIZE - 2 * make_icons.TOUCH_MARGIN) / make_icons.VIEWBOX
    pot = (round(make_icons.TOUCH_MARGIN + 19.2 * scale), round(make_icons.TOUCH_MARGIN + 20 * scale))
    assert touch.getpixel(pot) == rgb(ASMBLY_WHITE)
    favicon = Image.open(BRANDING / "favicon.ico")
    assert favicon.info["sizes"] == {(16, 16), (32, 32), (48, 48)}
    assert favicon.convert("RGBA").getpixel((0, 0)) == (*rgb(CERAMICS), 255)
    svg = (BRANDING / "icon.svg").read_text()
    assert f'd="{make_icons.mark_path()}"' in svg
    assert f'fill="{CERAMICS}"' in svg
    assert 'viewBox="0 0 38.4 38.4"' in svg


def pixels(path: Path, size: tuple[int, int] | None = None) -> list[tuple[int, ...]]:
    opened = Image.open(path)
    image: Image.Image = opened
    if size is not None:
        assert isinstance(opened, IcoImagePlugin.IcoImageFile)
        image = opened.ico.getimage(size)  # one of the ICO's frames
    data = image.convert("RGBA")
    return [tuple(data.getpixel((x, y))) for y in range(data.height) for x in range(data.width)]  # type: ignore[arg-type]


def test_the_committed_icons_are_what_the_script_draws(tmp_path: Path) -> None:
    """Compared by decoded pixels within a small tolerance, not bytes, so a Pillow
    upgrade's encoding or resampling change doesn't fail it for nothing visible."""
    assert make_icons.main(["--check", str(tmp_path)]) == 0
    assert (tmp_path / "icon.svg").read_text() == (BRANDING / "icon.svg").read_text()
    frames: list[tuple[int, int] | None] = [(size, size) for size in make_icons.ICO_SIZES]
    for name, sizes in (("apple-touch-icon.png", [None]), ("favicon.ico", frames)):
        for size in sizes:
            drawn, committed = pixels(tmp_path / name, size), pixels(BRANDING / name, size)
            assert len(drawn) == len(committed)
            worst = max(
                abs(a - b)
                for one, two in zip(drawn, committed, strict=True)
                for a, b in zip(one, two, strict=True)
            )
            assert worst <= 8, f"{name} {size}: off by {worst}"


def test_the_script_takes_check_and_a_directory_or_nothing(capsys: pytest.CaptureFixture[str]) -> None:
    assert make_icons.main(["--check"]) == 2
    assert make_icons.main(["--other", "x"]) == 2
    assert "usage" in capsys.readouterr().err


def test_the_icons_live_where_artwork_may() -> None:
    """`tests/repo/test_personal_data.py` allows images only under a `branding` folder."""
    images = [path for path in STATIC.rglob("*") if path.suffix.lower() in _IMAGE_SUFFIXES]
    assert {path.name for path in images} == {"icon.svg", "favicon.ico", "apple-touch-icon.png"}
    for path in images:
        assert "branding" in path.relative_to(STATIC).parts


def test_the_path_reader_reads_the_real_mark() -> None:
    paths = make_icons.subpaths(make_icons.mark_path())
    assert len(paths) == 4  # the square, the pot and the two side pieces
    assert paths[0] == [(0.0, 0.0), (0.0, 38.4), (38.4, 38.4), (38.4, 0.0), (0.0, 0.0)]
    # numbers written with no separator between them
    [line] = make_icons.subpaths("M1,1l-.4-3.3.8,2")
    assert [c for point in line for c in point] == pytest.approx([1.0, 1.0, 0.6, -2.3, 1.4, -0.3])
    [box] = make_icons.subpaths("M0 0 L2 0 2 2 H0 Z")
    assert box == [(0.0, 0.0), (2.0, 0.0), (2.0, 2.0), (0.0, 2.0)]


@pytest.mark.parametrize(
    "d", ["M0,0a1,1,0,0,1,2,2Z", "M0,0q1,1,2,2", "M0,0h", "1,2", "M0,0Z1", "M0,0 h1 % 2", "M0,0hv1"]
)
def test_the_path_reader_refuses_what_it_does_not_know(d: str) -> None:
    with pytest.raises(ValueError, match=r"path|command|number"):
        make_icons.subpaths(d)


def test_the_mark_holds_one_path(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    two = tmp_path / "two.svg"
    two.write_text('<svg><path d="M0,0Z"/><path d="M1,1Z"/></svg>')
    monkeypatch.setattr(make_icons, "MARK", two)
    with pytest.raises(ValueError, match="one path"):
        make_icons.mark_path()
