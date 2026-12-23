"""The form page (#2): what it offers, the device cookie, a token per load."""

import html
import re

from asmbly_ceramics.domain.limits import TEST_NOTE_MAX
from asmbly_ceramics.domain.studio import Approval, CatalogList
from asmbly_ceramics.web.security import DEVICE_COOKIE, DEVICE_COOKIE_MAX_AGE
from tests.domain.builders import STAFF
from tests.use_cases.flows import STAFF_MEMBER
from tests.web.conftest import Site


def test_the_form_lists_the_active_firing_and_glaze_types(site: Site) -> None:
    site.retire(CatalogList.GLAZE_TYPES, "commercial-glaze")
    page = site.client.get("/").text
    assert 'value="bisque"' in page
    assert ">Bisque<" in page
    assert 'value="glaze"' in page
    assert 'data-needs-glaze="true"' in page
    assert ">House dip glaze<" in page
    assert "Commercial glaze" not in page
    assert STAFF not in page


def test_the_public_form_shows_no_clay_status(site: Site) -> None:
    world = site.world
    for clay, approval in zip(world.studio().clay_bodies, (*Approval, *Approval), strict=False):
        world.set_clay_approval(clay.id, approval, world.studio().version, STAFF_MEMBER)
    answer = site.submit(site.details())
    assert answer.status_code == 303
    for page in (site.client.get("/"), site.client.get(answer.headers["location"])):
        assert page.status_code == 200
        assert "pproved" not in page.text
        for clay in world.studio().clay_bodies:
            assert clay.name not in page.text


def test_the_form_s_body_has_no_console_class(site: Site) -> None:
    """The console's styles hang on <body class="console">; the public form never gets it."""
    page = site.client.get("/").text
    assert "<body>" in page
    assert 'class="console"' not in page


def test_the_form_sets_a_device_cookie_once(site: Site) -> None:
    first = site.client.get("/")
    [cookie] = first.headers.get_list("set-cookie")
    assert cookie.startswith(DEVICE_COOKIE + "=")
    parts = {part.strip().lower() for part in cookie.split(";")}
    assert {"secure", "httponly", "samesite=lax", "path=/", f"max-age={DEVICE_COOKIE_MAX_AGE}"} <= parts
    value = cookie.split(";")[0].split("=", 1)[1]
    assert len(value) == 43  # 32 random bytes
    second = site.client.get("/")
    assert second.headers.get_list("set-cookie") == []


def test_a_malformed_device_cookie_is_replaced(site: Site) -> None:
    site.client.cookies.set(DEVICE_COOKIE, "short")
    page = site.client.get("/")
    assert any(cookie.startswith(DEVICE_COOKIE + "=") for cookie in page.headers.get_list("set-cookie"))


def test_each_page_load_has_a_new_submission_token(site: Site) -> None:
    tokens = {site.form() for _ in range(3)}
    assert len(tokens) == 3
    assert all(re.fullmatch(r"[A-Za-z0-9_-]{32}", token) for token in tokens)


def test_the_photo_field_accepts_only_jpeg_png_and_webp_and_doesnt_force_the_camera(site: Site) -> None:
    page = site.client.get("/").text
    [photo_input] = re.findall(r'<input id="photos"[^>]*>', page)
    assert 'accept="image/jpeg,image/png,image/webp"' in photo_input
    assert "multiple" in photo_input
    assert "capture" not in photo_input  # the library picker never forces the camera
    assert "name=" not in photo_input  # only the slots post, never a file or its name


def test_the_camera_input_takes_one_photo_from_the_rear_camera_and_posts_nothing(site: Site) -> None:
    page = site.client.get("/").text
    [camera_input] = re.findall(r'<input id="photos-camera"[^>]*>', page)
    assert 'capture="environment"' in camera_input
    assert 'accept="image/jpeg,image/png,image/webp"' in camera_input  # the same types as the library
    assert "multiple" not in camera_input  # a camera returns one photo per tap
    assert "name=" not in camera_input  # only the slots post
    assert " hidden" in camera_input
    [button] = re.findall(r'<button[^>]*id="take-photo"[^>]*>[^<]*</button>', page)
    assert 'type="button"' in button  # it can't submit the form
    assert " hidden" in button  # the script shows it on a touch screen
    assert 'aria-describedby="photos-hint photos-error"' in button
    assert "Take a photo</button>" in button
    assert "Take a photo or choose from your library." in page


def test_the_form_says_it_needs_javascript_for_photos(site: Site) -> None:
    page = site.client.get("/").text
    noscript = page[page.index("<noscript>") : page.index("</noscript>")]
    assert "This form needs JavaScript to upload photos." in noscript


def test_the_fields_have_labels_and_phone_keyboards(site: Site) -> None:
    page = site.client.get("/").text
    for name in ("name", "email", "phone", "pieces"):
        assert f'<label for="{name}">' in page
    assert 'type="email"' in page
    assert 'autocomplete="email"' in page
    assert 'inputmode="email"' in page
    assert 'type="tel"' in page
    assert 'autocomplete="tel"' in page
    assert 'inputmode="numeric" min="1" max="50"' in page
    assert 'autocomplete="name" maxlength="100"' in page
    assert '<meta name="viewport" content="width=device-width, initial-scale=1">' in page


def test_the_form_asks_whether_it_is_a_test(site: Site) -> None:
    page = html.unescape(site.client.get("/").text)
    [box] = re.findall(r'<input type="checkbox"[^>]*>', page)
    assert 'id="test" name="test" value="1"' in box
    assert "checked" not in box
    assert 'aria-describedby="test-hint"' in box
    assert "<span>This is a test</span></label>" in page
    assert (
        '<p class="hint" id="test-hint">Tick this if you\'re trying something out, like a new glaze or clay. '
        "It covers every piece in this drop-off, so drop off test pieces separately.</p>"
    ) in page
    assert '<label for="test_note">What are you testing? (optional)</label>' in page
    assert (
        '<p class="hint" id="test_note-hint">'
        "Staff keep this note, so leave out names and contact details.</p>"
    ) in page
    [note] = re.findall(r"<textarea[^>]*>[^<]*</textarea>", page)
    assert 'id="test_note" name="test_note"' in note
    assert f'maxlength="{TEST_NOTE_MAX}"' in note  # the domain's limit
    assert 'aria-describedby="test_note-hint"' in note
    assert note.endswith("></textarea>")  # empty: a space inside would be posted
    assert page.index('id="glaze_type"') < page.index('id="test"') < page.index('id="photos"')


def test_the_page_shows_the_logo_and_the_ceramics_band(site: Site) -> None:
    page = site.client.get("/").text
    assert 'aria-label="Asmbly Makerspace"' in page
    assert 'class="ceramics-band"' in page
    assert "<h1>Drop off for firing</h1>" in page
    assert page.count("<h1>") == 1


def test_the_form_answers_503_when_the_studio_cant_be_read(site: Site, caplog: object) -> None:
    from asmbly_ceramics.ports.errors import RecordsUnavailable

    site.world.records.fail_reads_with = RecordsUnavailable("ThrottlingException")
    page = site.client.get("/")
    assert page.status_code == 503
    assert "Something went wrong on our side. Please try again." in page.text
    assert "ThrottlingException" not in page.text


def test_no_form_control_shadows_the_forms_submit_method(site: Site) -> None:
    """A control named or with the id `submit` replaces `form.submit` in the browser."""
    page = site.client.get("/").text
    assert not re.search(r'\b(id|name)="submit"', page)


def test_the_script_reads_its_limits_and_messages_from_the_page(site: Site) -> None:
    from pathlib import Path

    import asmbly_ceramics.web
    from asmbly_ceramics.domain.limits import PHOTO_MAX_BYTES, PHOTOS_MAX

    page = site.client.get("/").text
    assert f'data-photos-max="{PHOTOS_MAX}"' in page
    assert 'data-photos-min="1"' in page
    assert f'data-photo-max-bytes="{PHOTO_MAX_BYTES}"' in page
    assert 'data-message-count="Add 1 to 6 photos."' in page
    script = (Path(asmbly_ceramics.web.__file__).parent / "static" / "upload.js").read_text()
    numbers = re.findall(r"(?<![\w.])\d+(?![\w.])", script)
    # indexes, AT_ONCE, parseInt's radix, HTTP statuses and the decision's number only
    assert set(numbers) <= {"0", "1", "2", "10", "200", "429", "0002"}, numbers
    assert "total < 1" not in script
    assert "MB" not in script


def test_the_script_locks_the_photo_list_while_it_uploads() -> None:
    """A photo removed or added mid-upload would leave the slots out of step with the
    list: the picker and every Remove are disabled while uploading, and the uploads and
    the submit use the list as it was when Send was pressed."""
    from pathlib import Path

    import asmbly_ceramics.web

    script = (Path(asmbly_ceramics.web.__file__).parent / "static" / "upload.js").read_text()
    assert "picker.disabled = busy || full;" in script
    assert "camera.disabled = busy || full;" in script
    assert "takePhoto.disabled = busy || full;" in script
    assert (
        'list.querySelectorAll(".remove").forEach(function (button) { button.disabled = value; });' in script
    )
    assert "var sending = chosen.slice();" in script
    assert "chosen[i]" not in script
    assert "setBusy(true);" in script
    assert script.count("if (busy) {") >= 4  # submit, addFiles, a chosen photo's and a kept photo's Remove


def test_both_inputs_feed_one_list_that_stops_at_the_limit() -> None:
    """The library picker and the camera add to the same list through one function, a full
    list disables both and the button, and the camera button shows only on a touch screen."""
    from pathlib import Path

    import asmbly_ceramics.web

    script = (Path(asmbly_ceramics.web.__file__).parent / "static" / "upload.js").read_text()
    assert "addFiles(picker, false)" in script
    assert "addFiles(camera, true)" in script
    assert script.count("function addFiles(") == 1
    assert "keptCount() + chosen.length >= PHOTOS_MAX" in script
    assert 'matchMedia("(pointer: coarse)")' in script
    assert script.count("sizeMessages()") >= 4  # add, both Removes, submit: one place builds them
    assert "var tooLarge = sizeMessages();" in script
    assert "getUserMedia" not in script  # the phone's own camera app, not a viewfinder
    assert "Remove photo " in script  # each Remove names its photo
