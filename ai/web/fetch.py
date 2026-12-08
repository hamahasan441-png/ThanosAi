"""Read one public page. Redirects are not followed. Playwright is not used."""

from __future__ import annotations

import html
from collections.abc import Callable
from urllib.robotparser import RobotFileParser

import httpcore
import httpx

from ai.web.errors import WebError
from ai.web.extract import extract_html
from ai.web.policy import assert_public_addresses, parse_public_http_url, resolve_public

USER_AGENT = "THANOS-web/0.6"
_MAX_BYTES = 200_000
Resolver = Callable[[str], list[str]]


class _PinnedBackend(httpcore.NetworkBackend):
    """Open TCP only to the address that passed the public-address check.

    httpx would otherwise resolve the name a second time, so a DNS answer that
    changes between the check and the connect (rebinding) could reach a
    private address. TLS still verifies the certificate against the hostname.
    """

    def __init__(self, pins: dict[str, str]) -> None:
        self._pins = pins
        self._inner = httpcore.SyncBackend()

    def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        address = self._pins.get(host.lower().strip("[]"))
        if address is None:
            raise httpcore.ConnectError("host was not vetted for this fetch")
        return self._inner.connect_tcp(
            address,
            port,
            timeout=timeout,
            local_address=local_address,
            socket_options=socket_options,
        )

    def connect_unix_socket(self, path, timeout=None, socket_options=None):
        raise httpcore.ConnectError("unix sockets are not a web target")

    def sleep(self, seconds: float) -> None:
        self._inner.sleep(seconds)


def pinned_client(host: str, address: str) -> httpx.Client:
    transport = httpx.HTTPTransport()
    transport._pool = httpcore.ConnectionPool(
        ssl_context=httpx.create_ssl_context(),
        network_backend=_PinnedBackend({host: address}),
    )
    # trust_env=False: a proxy would resolve the name itself and bypass the pin.
    return httpx.Client(
        transport=transport,
        timeout=8.0,
        follow_redirects=False,
        trust_env=False,
    )


def robots_block(robots_text: str, url: str) -> bool:
    parser = RobotFileParser()
    parser.parse(robots_text.splitlines())
    return not parser.can_fetch(USER_AGENT, url)


def _read_capped(http: httpx.Client, url: str) -> tuple[int, str, bytes]:
    with http.stream("GET", url, headers={"User-Agent": USER_AGENT}) as response:
        kind = response.headers.get("content-type", "")
        if response.status_code != 200:
            return response.status_code, kind, b""
        body = bytearray()
        for chunk in response.iter_bytes():
            body.extend(chunk)
            if len(body) >= _MAX_BYTES:
                break
        return 200, kind, bytes(body[:_MAX_BYTES])


def fetch_page(
    url: str,
    *,
    client: httpx.Client | None = None,
    resolver: Resolver = resolve_public,
) -> dict[str, object]:
    target = parse_public_http_url(url)
    addresses = resolver(target.host)
    assert_public_addresses(addresses)
    owns_client = client is None
    http = client or pinned_client(target.host, addresses[0])
    try:
        robots_status, _kind, robots_body = _read_capped(http, f"{target.origin}/robots.txt")
        if robots_status == 200 and robots_block(
            robots_body.decode("utf-8", errors="replace"), target.url
        ):
            raise WebError("robots_disallow", "robots.txt disallows this URL", 403)
        if robots_status not in {200, 404, 410}:
            raise WebError("robots_unavailable", "robots.txt could not be read", 502)
        status, content_type, body = _read_capped(http, target.url)
        if status in {301, 302, 303, 307, 308}:
            raise WebError("redirect_refused", "redirects are not followed", 409)
        if status != 200:
            raise WebError("fetch_failed", "the page did not return 200", 502)
    except httpx.TimeoutException as exc:
        raise WebError("fetch_timeout", "the host did not answer in time", 504) from exc
    except httpx.HTTPError as exc:
        raise WebError("fetch_failed", "the host could not be reached", 502) from exc
    finally:
        if owns_client:
            http.close()
    kind = content_type.split(";")[0].strip().lower()
    if "html" in kind or kind == "":
        extracted = extract_html(body.decode("utf-8", errors="replace"))
    elif kind in {"text/plain", "application/json"}:
        text = body.decode("utf-8", errors="replace")[:8000]
        extracted = extract_html(f"<pre>{html.escape(text)}</pre>")
        extracted["kind"] = kind
    else:
        raise WebError(
            "extraction_unsupported",
            "PDF and office files are not extracted in this phase",
            415,
        )
    return {
        "url": target.url,
        "host": target.host,
        "path": target.path,
        "final_url_checked": target.url,
        **extracted,
        "trust": "external",
        "verification": "untested",
    }
