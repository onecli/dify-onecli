"""What the three tools share: opening the session, sending a call, and plain messages.

The plugin holds one secret, an agent session's token. It is sent to the OneCLI
API and the OneCLI gateway only, and never returned in a tool result.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import httpx2
from onecli import OneCLI, OneCLIApiError, OneCLIError
from onecli.gateway import SERVICE_ID_HEADER, parse_gateway_error

DEFAULT_API_URL = "https://api.onecli.sh"
API_TIMEOUT_SECONDS = 15.0
CALL_TIMEOUT_SECONDS = 30.0
MAX_BODY_BYTES = 100_000
MAX_REQUEST_BODY_BYTES = 1_000_000
METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD")

_TOKEN_RE = re.compile(r"oc_[a-z]+_[A-Za-z0-9_-]+")
# Headers the caller may not set: the gateway owns the credential, and the
# route owns where the call goes.
_REFUSED_HEADERS = frozenset(
    {"authorization", "proxy-authorization", "host", "content-length", "cookie", SERVICE_ID_HEADER.lower()}
)
_TEXT_TYPES = ("text/", "application/json", "application/xml", "application/x-www-form-urlencoded")
_HELP_URL_FIELDS = ("manage_url", "connect_url", "secret_url", "upgrade_url")


class SetupError(Exception):
    """The plugin's settings are wrong. The message is safe to show."""


class CallError(Exception):
    """The call was not sent, or got no answer. The message is safe to show."""


class SessionStopped(Exception):
    """The agent session has ended or is paused, so no tool can work. The message is safe to show.

    The tools let this one through, so the step fails in Dify instead of
    returning the reason as if it were an answer.
    """


@dataclass(frozen=True)
class Settings:
    token: str
    api_url: str


@dataclass(frozen=True)
class CallResult:
    status: int
    body: str
    truncated: bool
    refusal: str | None  # set when the answer is the gateway's own refusal


def read_settings(credentials: dict[str, Any]) -> Settings:
    token = str(credentials.get("session_token") or "").strip()
    api_url = str(credentials.get("api_url") or "").strip().rstrip("/") or DEFAULT_API_URL
    if not token.startswith("oc_agent_"):
        raise SetupError("Enter an agent session's token. It starts with oc_agent_.")
    parts = urlsplit(api_url)
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password:
        raise SetupError("The OneCLI API address must look like https://api.onecli.sh.")
    return Settings(token=token, api_url=api_url)


def redact(text: str, token: str = "") -> str:
    """Remove the session's token, and anything shaped like a OneCLI token."""
    if token:
        text = text.replace(token, "[redacted]")
    return _TOKEN_RE.sub("[redacted]", text)


def open_session(settings: Settings):
    try:
        return OneCLI.agent_session(
            token=settings.token, url=settings.api_url, timeout=API_TIMEOUT_SECONDS, max_retries=1
        )
    except OneCLIError as error:
        raise SetupError(explain(error, settings)) from None


def stop_if_session_stopped(error: OneCLIError, settings: Settings) -> None:
    """Raise SessionStopped when OneCLI says the session has ended or is paused."""
    if isinstance(error, OneCLIApiError) and error.code in ("session_paused", "session_over"):
        raise SessionStopped(explain(error, settings)) from None


def explain(error: OneCLIError, settings: Settings) -> str:
    """A OneCLI error as one plain sentence, with no token in it."""
    if isinstance(error, OneCLIApiError):
        if error.code == "session_paused":
            return (
                "This agent session is paused: what started it cannot use its vault right now. "
                "The same token works again once a person restores that in OneCLI. Do not start a new session."
            )
        if error.code == "session_over":
            return "This agent session has ended or run out. Ask a person to start a new one in OneCLI."
        if error.status_code == 401:
            return (
                "OneCLI did not accept the session token. The session may have ended, run out "
                "or been paused, or the token belongs to another OneCLI address."
            )
        if error.status_code == 429:
            return "OneCLI is limiting requests right now. Try again in a moment."
        return f"OneCLI answered {error.status_code} ({error.code or 'error'})."
    host = urlsplit(settings.api_url).netloc
    if "reach" in str(error).lower():
        return f"Could not reach OneCLI at {host}. Check the OneCLI API address."
    return redact(str(error), settings.token)


def parse_headers(raw: Any) -> dict[str, str]:
    """Headers given as a JSON object. The credential is never the caller's to set."""
    if raw is None or raw == "":
        return {}
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            raise CallError('Headers must be a JSON object, for example {"Accept": "application/json"}.') from None
    if not isinstance(raw, dict):
        raise CallError('Headers must be a JSON object, for example {"Accept": "application/json"}.')
    headers: dict[str, str] = {}
    for name, value in raw.items():
        if not isinstance(name, str) or not isinstance(value, (str, int, float)) or isinstance(value, bool):
            raise CallError("Each header needs a text name and a text value.")
        if name.strip().lower() in _REFUSED_HEADERS:
            raise CallError(f"Do not set the {name} header. The OneCLI gateway adds the credential itself.")
        if "\n" in name or "\r" in name or "\n" in str(value) or "\r" in str(value):
            raise CallError("A header cannot contain a line break.")
        headers[name.strip()] = str(value)
    return headers


def _target(url: str) -> tuple[str, str]:
    """The host for the gateway route, and the rest of the address."""
    parts = urlsplit(url.strip())
    if parts.scheme != "https":
        raise CallError("The address must start with https://.")
    if not parts.hostname or parts.username or parts.password:
        raise CallError("The address must name a host and carry no user name or password.")
    try:
        port = parts.port
    except ValueError:
        raise CallError("The address has a port that is not a number.") from None
    host = parts.hostname if port in (None, 443) else f"{parts.hostname}:{port}"
    rest = parts.path or "/"
    if parts.query:
        rest += "?" + parts.query
    return host, rest


def send(
    settings: Settings,
    method: str,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    body: str | None = None,
    service_id: str | None = None,
) -> CallResult:
    """Send one call through the gateway, which adds the credential."""
    method = (method or "GET").strip().upper()
    if method not in METHODS:
        raise CallError("The method must be one of " + ", ".join(METHODS) + ".")
    host, rest = _target(url)
    content = body.encode("utf-8") if body else None
    if content is not None and len(content) > MAX_REQUEST_BODY_BYTES:
        raise CallError("The body is larger than 1 MB.")

    with open_session(settings) as me:
        try:
            base_url = me.sandbox().base_url(host)
        except OneCLIError as error:
            stop_if_session_stopped(error, settings)
            raise CallError(explain(error, settings)) from None

    sent = dict(headers or {})
    sent["Authorization"] = f"Bearer {settings.token}"
    if service_id:
        sent[SERVICE_ID_HEADER] = service_id.strip()

    gateway = urlsplit(base_url).netloc
    try:
        with (
            httpx2.Client(timeout=CALL_TIMEOUT_SECONDS, follow_redirects=False) as client,
            client.stream(method, base_url + rest, headers=sent, content=content) as response,
        ):
            raw = bytearray()
            truncated = False
            for chunk in response.iter_bytes():
                raw.extend(chunk)
                if len(raw) > MAX_BODY_BYTES:
                    del raw[MAX_BODY_BYTES:]
                    truncated = True
                    break
            status = response.status_code
            content_type = response.headers.get("content-type", "").lower()
    except httpx2.TimeoutException:
        raise CallError(f"The call got no answer within {int(CALL_TIMEOUT_SECONDS)} seconds.") from None
    except httpx2.ConnectError:
        raise CallError(f"Could not reach the OneCLI gateway at {gateway}.") from None
    except httpx2.TransportError:
        raise CallError(
            "The connection was closed before the answer was complete. The agent session may have ended or been paused."
        ) from None

    if raw and not any(content_type.startswith(kind) for kind in _TEXT_TYPES) and b"\x00" in raw:
        text = f"[{len(raw)} bytes of {content_type or 'binary data'} not shown]"
    else:
        text = raw.decode("utf-8", "replace")
    text = redact(text, settings.token)
    return CallResult(status=status, body=text, truncated=truncated, refusal=_refusal(status, text))


def _refusal(status: int, text: str) -> str | None:
    """The gateway's own refusal as a plain sentence, or None for the API's own answer."""
    if status < 400:
        return None
    try:
        refused = parse_gateway_error(json.loads(text))
    except ValueError:
        return None
    if refused is None:
        return None
    parts = [f"The OneCLI gateway refused the call ({refused['error']})."]
    message = refused.get("message")
    if isinstance(message, str) and message:
        parts.append(message)
    for name in _HELP_URL_FIELDS:
        link = refused.get(name)
        # The gateway's own message often carries the link already.
        if isinstance(link, str) and link and link not in " ".join(parts):
            parts.append(f"A person can fix this here: {link}")
            break
    return " ".join(parts)
