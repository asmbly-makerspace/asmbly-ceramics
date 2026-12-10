"""The smoke test the deploy runs against an environment, with no AWS credentials (the
workflow runs it with an empty environment: `env -i PATH="$PATH"`).

    python3 scripts/smoke.py https://ceramics-stage.asmbly.org abc1234
    python3 scripts/smoke.py https://ceramics.asmbly.org abc1234 --form-offline

It stops at the first failed check, printing the check's name and the status it got,
never a body. It never submits a drop-off and never sends an email; its upload slots
count once against the rate limit; the one-byte upload expires with `uploads/`. Standard library only.

1. health: `GET /health` (the form's function) is 200 with `status: ok` and the
   expected version (retried, for the new version to be live). console-health: the
   same for `GET /console/health` (the console's function).
2. form: `GET /` is 200 with the form's security headers; its device cookie and
   submission token are kept for check 5. icons: `GET /favicon.ico` and
   `GET /apple-touch-icon.png` are 200 with an image and a week's cache, and
   `GET /static/app.css?v=<version>` is 200 with a year's cache (#64). form-key:
   `GET /drop-off/received` with a made-up `__Host-received` cookie is a 303 to `/`,
   which shows the form could read its `form-key` (it reads it per request, never at
   start, decision 0010); a 503 means it couldn't.
3. console: `GET /console` without a session is a 302 to
   `/console/auth/sign-in?next=%2Fconsole`, which is a 302 to the staff sign-in: an
   https address on another host, path `/oauth2/authorize`, with `client_id`,
   `code_challenge_method=S256` and `redirect_uri` `<site>/console/auth/callback`, and
   the `__Host-signin` cookie set. console-photo: a console photo's address without a
   session is 401, never an image. console-pages: `/console/loads` and
   `/console/settings` without a session are each a 302 to the console's sign-in.
4. foreign-origin: `POST /drop-off/uploads` from another origin is 403.
5. upload-slot, upload, oversized-upload: two slots are issued; S3 takes a one-byte
   upload to the first (so a refusal below isn't a broken upload) and refuses a photo
   one byte over 10 MB to the second (a 4xx; its S3 error code is printed, or that S3
   closed the connection).
6. private-photos: a kept photo's and an upload's storage addresses, without
   credentials, are 403.

With `--form-offline` (the environment's `FORM_OFFLINE` variable, set while the form is
taken offline, `docs/runbooks/operations.md`), it runs console-health and the console's
checks (3), then form-offline: `GET /health` must not be 200, so a deploy that brought
the form back fails. Checks 1's health, 2 (icons and form-key included), 4, 5 and 6 need
the form, and are skipped.
"""

import http.client
import json
import re
import secrets
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Mapping
from dataclasses import dataclass, field
from email.message import Message
from urllib.parse import parse_qs, urlsplit

PHOTO_MAX_BYTES = 10 * 1024 * 1024  # domain.limits.PHOTO_MAX_BYTES; the script imports nothing
FOREIGN_ORIGIN = "https://example.org"
TIMEOUT_SECONDS = 30
HEALTH_TRIES = 10  # 6 s apart: a minute for the new version to go live
HEALTH_WAIT_SECONDS = 6.0
ICON_PATHS = ("/favicon.ico", "/apple-touch-icon.png")
CACHE_ICON = "public, max-age=604800"  # web.security.CACHE_ICON; the script imports nothing
CACHE_STATIC_VERSIONED = "public, max-age=31536000, immutable"  # web.security.CACHE_STATIC_VERSIONED
MADE_UP_RECEIVED = "__Host-received=smoke.0.0"  # signed by no key: the form must read its key to refuse it
_TOKEN = re.compile(r'name="submission" value="([A-Za-z0-9_-]+)"')
_S3_CODE = re.compile(r"<Code>([A-Za-z]{1,64})</Code>")


class SmokeError(Exception):
    def __init__(self, check: str, detail: str) -> None:
        super().__init__(f"{check}: {detail}")
        self.check = check


@dataclass
class Answer:
    status: int
    headers: Message
    body: bytes = field(repr=False)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: object, **kwargs: object) -> None:
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def request(
    url: str, *, method: str = "GET", headers: Mapping[str, str] | None = None, body: bytes | None = None
) -> Answer:
    if urlsplit(url).scheme not in ("https", "http"):
        raise ValueError("an http(s) URL")
    prepared = urllib.request.Request(url, data=body, method=method, headers=dict(headers or {}))  # noqa: S310
    try:
        with _OPENER.open(prepared, timeout=TIMEOUT_SECONDS) as response:
            return Answer(response.status, response.headers, response.read())
    except urllib.error.HTTPError as error:
        return Answer(error.code, error.headers, error.read())


def expect(check: str, answer: Answer, status: int) -> None:
    if answer.status != status:
        raise SmokeError(check, f"expected {status}, got {answer.status}")


def check_health(
    site: str, version: str, tries: int, wait: float, *, path: str = "/health", check: str = "health"
) -> None:
    last = "no answer"
    for attempt in range(tries):
        try:
            answer = request(f"{site}{path}")
        except OSError as error:
            last = type(error).__name__
        else:
            last = f"status {answer.status}"
            if answer.status == 200:
                try:
                    health = json.loads(answer.body)
                except ValueError:
                    health = {}
                if (
                    isinstance(health, dict)
                    and health.get("status") == "ok"
                    and health.get("version") == version
                ):
                    return
                last = "not the expected version yet"
        if attempt + 1 < tries:
            time.sleep(wait)
    raise SmokeError(check, last)


def check_form_offline(site: str) -> str:
    """The form's function is offline: its health check doesn't answer 200."""
    try:
        answer = request(f"{site}/health")
    except OSError as error:
        return f"no answer ({type(error).__name__})"
    if answer.status == 200:
        raise SmokeError("form-offline", "the form's health check answers 200")
    return f"status {answer.status}"


def check_form(site: str) -> tuple[str, str]:
    """The form's headers; returns its `Cookie` header and its submission token."""
    answer = request(f"{site}/")
    expect("form", answer, 200)
    if not answer.headers.get("Content-Security-Policy", "").startswith("default-src 'none'"):
        raise SmokeError("form", "no Content-Security-Policy starting default-src 'none'")
    if answer.headers.get("X-Content-Type-Options") != "nosniff":
        raise SmokeError("form", "no X-Content-Type-Options: nosniff")
    if answer.headers.get("Cache-Control") != "no-store":
        raise SmokeError("form", "no Cache-Control: no-store")
    cookies = [value.split(";", 1)[0] for value in answer.headers.get_all("Set-Cookie") or []]
    token = _TOKEN.search(answer.body.decode("utf-8", "replace"))
    if not cookies or token is None:
        raise SmokeError("form", "no device cookie or submission token")
    return "; ".join(cookies), token.group(1)


def check_form_key(site: str) -> None:
    """The form reads its `form-key`: a made-up ID page cookie goes back to the form."""
    answer = request(f"{site}/drop-off/received", headers={"Cookie": MADE_UP_RECEIVED})
    expect("form-key", answer, 303)
    if answer.headers.get("Location") != "/":
        raise SmokeError("form-key", "not sent back to the form")


def check_icons(site: str, version: str) -> None:
    """The root icons answer with an image and a week's cache; the versioned stylesheet
    with a year's."""
    for path in ICON_PATHS:
        answer = request(f"{site}{path}")
        if answer.status != 200:
            raise SmokeError("icons", f"{path}: expected 200, got {answer.status}")
        if not answer.headers.get("Content-Type", "").startswith("image/"):
            raise SmokeError("icons", f"{path}: not an image")
        if answer.headers.get("Cache-Control") != CACHE_ICON:
            raise SmokeError("icons", f"{path}: no Cache-Control: {CACHE_ICON}")
    stylesheet = f"/static/app.css?v={version}"
    answer = request(f"{site}{stylesheet}")
    if answer.status != 200:
        raise SmokeError("icons", f"{stylesheet}: expected 200, got {answer.status}")
    if answer.headers.get("Cache-Control") != CACHE_STATIC_VERSIONED:
        raise SmokeError("icons", f"{stylesheet}: no Cache-Control: {CACHE_STATIC_VERSIONED}")


def check_console(site: str) -> None:
    """The console sends someone not signed in to the staff sign-in, returning only to
    this site's fixed callback. Prints nothing from the address: its query is checked
    here, never shown."""
    first = request(f"{site}/console")
    expect("console", first, 302)
    if first.headers.get("Location", "") != "/console/auth/sign-in?next=%2Fconsole":
        raise SmokeError("console", "not sent to the console's sign-in")
    answer = request(f"{site}/console/auth/sign-in?next=%2Fconsole")
    expect("console", answer, 302)
    location = answer.headers.get("Location", "")
    parts = urlsplit(location)
    query = parse_qs(parts.query)
    if parts.scheme != "https" or not parts.netloc or parts.netloc == urlsplit(site).netloc:
        raise SmokeError("console", "the sign-in address isn't an https address on another host")
    if parts.path != "/oauth2/authorize":
        raise SmokeError("console", "the sign-in address isn't /oauth2/authorize")
    if not query.get("client_id") or query.get("code_challenge_method") != ["S256"]:
        raise SmokeError("console", "no client_id or code_challenge_method=S256")
    if query.get("redirect_uri") != [f"{site}/console/auth/callback"]:
        raise SmokeError("console", "the return address isn't this site's callback")
    cookies = answer.headers.get_all("Set-Cookie") or []
    if not any(cookie.startswith("__Host-signin=") for cookie in cookies):
        raise SmokeError("console", "no __Host-signin cookie")


def check_console_photo(site: str) -> None:
    answer = request(f"{site}/console/drop-offs/AC-1/photos/1")
    expect("console-photo", answer, 401)
    if answer.headers.get("Content-Type", "").startswith("image/"):
        raise SmokeError("console-photo", "an image without a session")


CONSOLE_PAGES = ("/console/loads", "/console/settings")


def check_console_pages(site: str) -> None:
    """The load and settings pages exist and send someone not signed in to sign in."""
    for path in CONSOLE_PAGES:
        answer = request(f"{site}{path}")
        expect("console-pages", answer, 302)
        wanted = "/console/auth/sign-in?next=" + path.replace("/", "%2F")
        if answer.headers.get("Location", "") != wanted:
            raise SmokeError("console-pages", "not sent to the console's sign-in")


def slots_request(site: str, origin: str, cookie: str, token: str) -> Answer:
    return request(
        f"{site}/drop-off/uploads",
        method="POST",
        headers={"Origin": origin, "Cookie": cookie, "Content-Type": "application/json"},
        body=json.dumps({"count": 2, "submission": token}).encode(),
    )


def multipart(fields: Mapping[str, str], content: bytes) -> tuple[bytes, str]:
    boundary = "smoke" + secrets.token_hex(12)
    parts = []
    for name, value in {**fields, "Content-Type": "image/jpeg"}.items():
        parts.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
        )
    parts.append(
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="smoke.jpg"\r\n'
        "Content-Type: image/jpeg\r\n\r\n".encode()
    )
    parts.append(content)
    parts.append(f"\r\n--{boundary}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def check_upload(url: str, fields: Mapping[str, str]) -> None:
    body, content_type = multipart(fields, b"\xff")
    answer = request(url, method="POST", headers={"Content-Type": content_type}, body=body)
    if not 200 <= answer.status < 300:
        code = _S3_CODE.search(answer.body.decode("utf-8", "replace"))
        raise SmokeError(
            "upload", f"expected 2xx, got {answer.status} {code.group(1) if code else ''}".strip()
        )


def check_oversized_upload(url: str, fields: Mapping[str, str]) -> str:
    body, content_type = multipart(fields, b"\0" * (PHOTO_MAX_BYTES + 1))
    try:
        answer = request(url, method="POST", headers={"Content-Type": content_type}, body=body)
    except (ConnectionError, http.client.HTTPException, TimeoutError) as error:
        return f"S3 closed the connection ({type(error).__name__})"
    except urllib.error.URLError as error:  # a reset or timeout while the body was sent
        if isinstance(error.reason, (ConnectionError, TimeoutError)):
            return f"S3 closed the connection ({type(error.reason).__name__})"
        raise SmokeError("oversized-upload", type(error.reason).__name__) from None
    if not 400 <= answer.status < 500:
        raise SmokeError("oversized-upload", f"expected a 4xx, got {answer.status}")
    code = _S3_CODE.search(answer.body.decode("utf-8", "replace"))
    return f"{answer.status} {code.group(1) if code else 'without an S3 code'}"


def run_console_checks(site: str, version: str, tries: int, wait: float, report: list[str]) -> None:
    check_health(site, version, tries, wait, path="/console/health", check="console-health")
    report.append("console-health: ok")
    check_console(site)
    report.append("console: ok")
    check_console_photo(site)
    report.append("console-photo: ok")
    check_console_pages(site)
    report.append("console-pages: ok")


def run(
    site: str, version: str, *, tries: int = 10, wait: float = 6.0, form_offline: bool = False
) -> list[str]:
    site = site.rstrip("/")
    report: list[str] = []
    if form_offline:
        run_console_checks(site, version, tries, wait, report)
        report.append(f"form-offline: ok, {check_form_offline(site)}")
        return report
    check_health(site, version, tries, wait)
    report.append("health: ok")
    cookie, token = check_form(site)
    report.append("form: ok")
    check_icons(site, version)
    report.append("icons: ok")
    check_form_key(site)
    report.append("form-key: ok")
    run_console_checks(site, version, tries, wait, report)
    expect("foreign-origin", slots_request(site, FOREIGN_ORIGIN, cookie, token), 403)
    report.append("foreign-origin: ok")
    answer = slots_request(site, site, cookie, token)
    expect("upload-slot", answer, 200)
    try:
        first, second = json.loads(answer.body)["slots"]
        url, fields = first["url"], dict(first["fields"])
        key = fields["key"]
        oversized_url, oversized_fields = second["url"], dict(second["fields"])
    except ValueError, KeyError, IndexError, TypeError:
        raise SmokeError("upload-slot", "the answer holds no two slots") from None
    report.append("upload-slot: ok")
    check_upload(url, fields)
    report.append("upload: ok")
    report.append(f"oversized-upload: refused, {check_oversized_upload(oversized_url, oversized_fields)}")
    bucket = url.rstrip("/")
    for path in ("dropoffs/AC-1/1.jpg", key):
        expect("private-photos", request(f"{bucket}/{path}"), 403)
    report.append("private-photos: ok")
    return report


FORM_OFFLINE_FLAG = "--form-offline"


def main(argv: list[str]) -> int:
    form_offline = argv[2:] == [FORM_OFFLINE_FLAG]
    if len(argv) != 2 and not form_offline:
        print(f"usage: smoke.py <site URL> <version> [{FORM_OFFLINE_FLAG}]", file=sys.stderr)
        return 2
    try:
        lines = run(argv[0], argv[1], tries=HEALTH_TRIES, wait=HEALTH_WAIT_SECONDS, form_offline=form_offline)
        for line in lines:
            print(line)
    except SmokeError as failed:
        print(f"smoke test failed: {failed}", file=sys.stderr)
        return 1
    print("smoke test passed")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
