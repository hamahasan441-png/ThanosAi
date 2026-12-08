"""Read one public page. Redirects are not followed. Playwright is not used."""

from __future__ import annotations

from collections.abc import Callable
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import httpx

from ai.web.errors import WebError
from ai.web.extract import extract_html
from ai.web.policy import assert_public_addresses, parse_public_http_url, resolve_public

USER_AGENT = "THANOS-web/0.6"
_MAX_BYTES = 200_000
Resolver = Callable[[str], list[str]]


def robots_block(robots_text: str, url: str) -> bool:
    parser = RobotFileParser()
    parser.parse(robots_text.splitlines())
    return not parser.can_fetch(USER_AGENT, url)


def fetch_page(
    url: str,
    *,
    client: httpx.Client | None = None,
    resolver: Resolver = resolve_public,
) -> dict[str, object]:
    scheme, host, path = parse_public_http_url(url)
    assert_public_addresses(resolver(host))
    owns_client = client is None
    http = client or httpx.Client(timeout=8.0, follow_redirects=False)
    try:
        robots_url = f"{scheme}://{host}/robots.txt"
        robots = http.get(robots_url, headers={"User-Agent": USER_AGENT})
        if robots.status_code == 200 and robots_block(robots.text, url):
            raise WebError("robots_disallow", "robots.txt disallows this URL", 403)
        if robots.status_code not in {200, 404, 410}:
            raise WebError("robots_unavailable", "robots.txt could not be read", 502)
        response = http.get(url, headers={"User-Agent": USER_AGENT})
        if response.status_code in {301, 302, 303, 307, 308}:
            raise WebError("redirect_refused", "redirects are not followed", 409)
        if response.status_code != 200:
            raise WebError("fetch_failed", "the page did not return 200", 502)
        body = response.content[:_MAX_BYTES]
        kind = response.headers.get("content-type", "").split(";")[0].strip().lower()
        if "html" in kind or kind == "":
            extracted = extract_html(body.decode("utf-8", errors="replace"))
        elif kind in {"text/plain", "application/json"}:
            text = body.decode("utf-8", errors="replace")[:8000]
            extracted = extract_html(f"<pre>{text}</pre>")
            extracted["kind"] = kind
        else:
            raise WebError(
                "extraction_unsupported",
                "PDF and office files are not extracted in this phase",
                415,
            )
        return {
            "url": url.split("#", 1)[0],
            "host": host,
            "path": path,
            "final_url_checked": urlparse(url).geturl(),
            **extracted,
            "trust": "external",
            "verification": "untested",
        }
    finally:
        if owns_client:
            http.close()
