"""The web app on the in-memory fakes: the `site` fixture and helpers for the form.

Made-up details are built in code (`tests/domain/builders.py`), never written whole in a
file. The client talks `https`, so `Secure` and `__Host-` cookies come back.
"""

import re
from collections.abc import Iterator
from dataclasses import dataclass

import httpx2
import pytest
from starlette.testclient import TestClient

from asmbly_ceramics.domain.ids import ItemId
from asmbly_ceramics.domain.studio import CatalogList
from asmbly_ceramics.ports.staff import StaffMember
from asmbly_ceramics.web.app import WebServices, WebSettings, create_app
from asmbly_ceramics.web.security import DEVICE_COOKIE
from tests.domain.builders import STAFF, TEST_NAME, TEST_PHONE, a_recipient
from tests.use_cases.conftest import World
from tests.use_cases.conftest import world as world  # the fakes and use cases
from tests.use_cases.flows import STAFF_MEMBER

SITE = "https://testserver"
BUCKET_ORIGIN = "https://made-up-bucket.s3.us-east-2.amazonaws.com"
VERSION = "test-1"
COOKIE_KEY = b"k" * 32  # for sign and verify on their own; the app reads world.secrets
ADDRESS = "203.0.113.9"  # TEST-NET-3, a documentation address
SAME_ORIGIN = {"origin": SITE, "x-forwarded-for": ADDRESS}
_TOKEN = re.compile(r'name="submission" value="([A-Za-z0-9_-]+)"')
PHOTO = b"\xff\xd8made-up-photo-bytes"


def settings() -> WebSettings:
    return WebSettings(site_url=SITE, photo_upload_origin=BUCKET_ORIGIN, version=VERSION)


def services(world: World) -> WebServices:
    return WebServices(
        view_studio_choices=world.choices,
        request_upload_slots=world.upload_slots,
        submit_drop_off=world.submit,
        received_summary=world.received,
        clock=world.clock,
        keys=world.secrets,
    )


@dataclass
class Site:
    client: TestClient
    world: World
    made: int = 0  # `details` given so far: each gets its own recipient (`a_recipient`)

    def form(self) -> str:
        """Loads the form (setting the device cookie) and returns its submission token."""
        page = self.client.get("/")
        assert page.status_code == 200
        match = _TOKEN.search(page.text)
        assert match is not None
        return match.group(1)

    def device(self) -> str:
        value = self.client.cookies.get(DEVICE_COOKIE)
        assert value is not None
        return value

    def details(self, **overrides: str | list[str]) -> dict[str, str | list[str]]:
        """A valid drop-off's fields, with a fresh token, one uploaded photo and a
        recipient of its own, so only the limit a test is about refuses it."""
        self.made += 1
        fields: dict[str, str | list[str]] = {
            "submission": self.form(),
            "name": TEST_NAME,
            "email": a_recipient(self.made),
            "phone": TEST_PHONE,
            "pieces": "2",
            "firing_type": "bisque",
            "slot": list(self.world.uploaded(PHOTO)),
        }
        fields.update(overrides)
        return fields

    def retire(self, which: CatalogList, id: str) -> None:
        """Staff retire a firing or glaze type in the console (#6)."""
        studio = self.world.studio()
        self.world.retire_item(which, ItemId(id), studio.version, STAFF_MEMBER)

    def submit(
        self, fields: dict[str, str | list[str]], headers: dict[str, str] | None = None
    ) -> httpx2.Response:
        return self.client.post(
            "/drop-off", data=fields, headers=headers or SAME_ORIGIN, follow_redirects=False
        )


@pytest.fixture
def site(world: World) -> Iterator[Site]:
    with TestClient(create_app(services(world), settings()), base_url=SITE) as client:
        yield Site(client, world)


def set_cap(site: Site, per_day: int) -> None:
    """Sets the studio's daily cap on received emails (#30) as staff would."""
    studio = site.world.studio()
    site.world.change_email_settings(
        sending_address=studio.sending_address,
        pickup_window_days=str(studio.pickup_window_days),
        pickup_hours_text=studio.pickup_hours_text,
        received_emails_per_day=str(per_day),
        version=studio.version,
        staff=StaffMember(STAFF, None),
    )
