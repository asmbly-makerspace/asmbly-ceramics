"""The web app: `create_app(services, settings, console)` builds the public form's routes
(given `WebServices`), the staff console's (given `ConsoleServices`), the templates and
static files, the headers every response carries, and the error pages.

`create_from_environment` is what a deployed function runs (`entry/run.sh`): `APP_ROLE`
picks the form or the console, built on the AWS adapters (`composition.py`), with each
request under its deadline. The tests and `local.py` build them on the in-memory fakes.
"""

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType

from jinja2 import Environment, PackageLoader, StrictUndefined
from starlette.applications import Starlette
from starlette.exceptions import HTTPException
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import FileResponse
from starlette.routing import BaseRoute, Mount, Route
from starlette.staticfiles import StaticFiles
from starlette.templating import Jinja2Templates
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from asmbly_ceramics import deadline
from asmbly_ceramics.domain import limits
from asmbly_ceramics.ports.clock import Clock
from asmbly_ceramics.ports.errors import Unavailable
from asmbly_ceramics.use_cases.received import ReceivedSummary
from asmbly_ceramics.use_cases.studio import ViewStudioChoices
from asmbly_ceramics.use_cases.submit import SubmitDropOff
from asmbly_ceramics.use_cases.uploads import RequestUploadSlots
from asmbly_ceramics.web import errors, public
from asmbly_ceramics.web.console import ConsoleServices, console_routes
from asmbly_ceramics.web.console.common import Answer, answer
from asmbly_ceramics.web.security import (
    CACHE_ICON,
    CACHE_STATIC,
    CACHE_STATIC_VERSIONED,
    csp,
    origin_of,
    security_headers,
)

COOKIE_KEY_MIN_BYTES = 32
APP_ROLES = ("form", "console")
STATIC = Path(__file__).parent / "static"
CONSOLE_PREFIX = "/console"
STATIC_PATHS = ("/static/", CONSOLE_PREFIX + "/static/")  # the form's, the console's
BRANDING = STATIC / "branding"  # drawn by scripts/make_icons.py
# The root paths browsers ask for on their own (iOS asks for both touch icons when a
# page links none): the form's app answers them, since the API sends root paths there.
ICON_FILES: Mapping[str, tuple[str, str]] = MappingProxyType(
    {
        "/favicon.ico": ("favicon.ico", "image/x-icon"),
        "/apple-touch-icon.png": ("apple-touch-icon.png", "image/png"),
        "/apple-touch-icon-precomposed.png": ("apple-touch-icon.png", "image/png"),
    }
)
_CSP = b"content-security-policy"


@dataclass(frozen=True)
class WebSettings:
    site_url: str  # "https://ceramics.asmbly.org"; its scheme and host are the only allowed Origin
    photo_upload_origin: str  # "https://<bucket>.s3.us-east-2.amazonaws.com", for connect-src
    version: str  # shown by /health and on static URLs
    # Signs __Host-received: SecretName.FORM_KEY on the form's app (phase 7). The console's
    # app sets the session key here, which it reads at start so a missing key fails then.
    cookie_key: bytes = field(repr=False)

    def __post_init__(self) -> None:
        origin_of(self.site_url)  # ValueError when it has no scheme and host
        csp(self.photo_upload_origin)  # ValueError on a separator in the source
        if (
            origin_of(self.photo_upload_origin) != self.photo_upload_origin.lower()
            or "*" in self.photo_upload_origin
        ):
            raise ValueError("the photo upload origin is one scheme and host, no wildcard")
        if len(self.cookie_key) < COOKIE_KEY_MIN_BYTES:
            raise ValueError("the cookie key is too short")
        if not self.version or not self.version.isprintable() or len(self.version) > 64:
            raise ValueError("a version is a short printable string")


@dataclass(frozen=True)
class WebServices:
    view_studio_choices: ViewStudioChoices  # active firing types (with needs_glaze_type) and glaze types
    request_upload_slots: RequestUploadSlots
    submit_drop_off: SubmitDropOff
    received_summary: ReceivedSummary  # the ID page's summary, no contact details
    clock: Clock  # the __Host-received cookie's expiry


class SecurityHeaders:
    """Adds `security_headers` to every response, errors and 404s included, and turns
    any exception the routes and handlers didn't answer into the plain 500 page, inside
    this middleware so that page carries the headers too (Starlette's own `Exception`
    handler runs outside every middleware). A response that sets its own
    `Content-Security-Policy` keeps it: only the console's rejection preview does, with
    `csp(..., email_preview=True)`.

    A 200 or 304 under `STATIC_PATHS` is cached: for a year when its query string is
    exactly `v=<version>` (this deploy's), for an hour otherwise, so a stale `?v=` never
    pins new content under an old address. A root icon (`ICON_FILES`) is cached for a
    week. Everything else, a static 404 included, is `no-store`."""

    def __init__(self, app: ASGIApp, *, policy: str, version: str) -> None:
        self.app = app
        self.versioned = f"v={version}".encode()
        self.headers = [
            (name.lower().encode(), value.encode()) for name, value in security_headers(policy).items()
        ]

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        cache = self.cache_for(scope)
        started = False

        async def send_with_headers(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                cached = cache if message["status"] in (200, 304) else None
                own = {name for name, _ in message.get("headers", []) if name == _CSP}
                names = {name for name, _ in self.headers} - own
                kept = [(name, value) for name, value in message.get("headers", []) if name not in names]
                added = [
                    (name, cached if cached is not None and name == b"cache-control" else value)
                    for name, value in self.headers
                    if name not in own
                ]
                message = {**message, "headers": kept + added}
            await send(message)

        try:
            await self.app(scope, receive, send_with_headers)
        except Exception as exc:
            if started:
                raise
            response = await errors.crashed(Request(scope, receive), exc)
            await response(scope, receive, send_with_headers)

    def cache_for(self, scope: Scope) -> bytes | None:
        """The `Cache-Control` value a 200 or 304 at this path gets, or `None` for `no-store`."""
        path = scope["path"]
        if path.startswith(STATIC_PATHS):
            versioned = scope.get("query_string", b"") == self.versioned
            return (CACHE_STATIC_VERSIONED if versioned else CACHE_STATIC).encode()
        if path in ICON_FILES:
            return CACHE_ICON.encode()
        return None


class RequestDeadline:
    """Runs each HTTP request under `deadline.request_deadline`, so the AWS clients stop
    sending once it has passed and the page answers 503 before the function's timeout."""

    def __init__(self, app: ASGIApp, *, seconds: float = deadline.REQUEST_BUDGET_SECONDS) -> None:
        self.app = app
        self.seconds = seconds

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        with deadline.request_deadline(self.seconds):
            await self.app(scope, receive, send)


async def icon(request: Request) -> FileResponse:
    """One of `ICON_FILES`: a file from `BRANDING`. It reads only the request's path."""
    name, media_type = ICON_FILES[request.scope["path"]]
    return FileResponse(BRANDING / name, media_type=media_type)


def templates_for(settings: WebSettings) -> Jinja2Templates:
    env = Environment(
        loader=PackageLoader("asmbly_ceramics.web"),
        autoescape=True,  # every template, whatever its name: `.svg` partials included
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.globals.update(version=settings.version, limits=limits)
    return Jinja2Templates(env=env)


def create_app(
    services: WebServices | None, settings: WebSettings, console: ConsoleServices | None = None
) -> Starlette:
    """The form's routes when `services` is given, the console's when `console` is;
    `/health` and `/static` always. Each deployed function's app has one of the two.

    The console also answers `/console/health` and `/console/static/`: the API sends
    every `/console` path to the console's function and everything else to the form's,
    so the console keeps its health check and its stylesheet while the form is offline
    (reserved concurrency 0, `docs/runbooks/operations.md`)."""
    routes: list[BaseRoute] = []
    if services is not None:
        routes += [
            Route("/", public.form_page, methods=["GET"]),
            Route("/drop-off/uploads", public.upload_slots, methods=["POST"]),
            Route("/drop-off", public.submit, methods=["POST"]),
            Route("/drop-off/received", public.received, methods=["GET"]),
            *(Route(path, icon, methods=["GET"]) for path in ICON_FILES),
        ]
    if console is not None:
        routes += console_routes()
        routes += [
            Route(CONSOLE_PREFIX + "/health", public.health, methods=["GET"]),
            Mount(CONSOLE_PREFIX + "/static", app=StaticFiles(directory=STATIC), name="console_static"),
        ]
    routes += [
        Route("/health", public.health, methods=["GET"]),
        Mount("/static", app=StaticFiles(directory=STATIC), name="static"),
    ]
    app = Starlette(
        routes=routes,
        middleware=[
            Middleware(SecurityHeaders, policy=csp(settings.photo_upload_origin), version=settings.version)
        ],
        exception_handlers={
            Answer: answer,
            errors.PageError: errors.page_error,
            HTTPException: errors.http_error,
            Unavailable: errors.unavailable,
        },
    )
    # No trailing-slash redirect: behind the Web Adapter, uvicorn sees plain http, so it
    # would send `/console/` to an `http://` address the API doesn't serve.
    app.router.redirect_slashes = False
    app.state.services = services
    app.state.console = console
    app.state.settings = settings
    app.state.site_origin = origin_of(settings.site_url)
    app.state.templates = templates_for(settings)
    return app


def create_from_environment() -> Starlette:
    """The deployed app, for uvicorn's `--factory` (`entry/run.sh`). `APP_ROLE` picks the
    function's routes: `form` or `console`; any other value fails at start."""
    # Imported here: composition imports this module, and only a deployed function needs it.
    from asmbly_ceramics import composition
    from asmbly_ceramics.logs import configure_logging
    from asmbly_ceramics.settings import Settings, SettingsError

    role = os.environ.get("APP_ROLE", "")
    if role not in APP_ROLES:
        raise SettingsError("APP_ROLE is not a known role")
    settings = Settings.from_environment()
    configure_logging(settings.log_level, settings.version)
    if role == "console":
        app = composition.console_app(settings)
    else:
        app = create_app(*composition.build_form_services(settings))
    app.add_middleware(RequestDeadline)
    return app
