"""Public-URL policy. A name that resolves to a private address is refused."""

from __future__ import annotations

import ipaddress
import socket
from dataclasses import dataclass
from urllib.parse import urlparse

from ai.web.errors import WebError

_BLOCKED_HOSTS = frozenset({"localhost", "metadata.google.internal"})


@dataclass(frozen=True)
class PublicTarget:
    scheme: str
    host: str
    port: int | None
    path: str
    url: str

    @property
    def origin(self) -> str:
        host = f"[{self.host}]" if ":" in self.host else self.host
        port = f":{self.port}" if self.port is not None else ""
        return f"{self.scheme}://{host}{port}"


def parse_public_http_url(url: str) -> PublicTarget:
    try:
        parsed = urlparse(url.strip())
        host = parsed.hostname
        port = parsed.port
    except ValueError as exc:
        raise WebError("bad_url", "the URL could not be parsed", 400) from exc
    if parsed.scheme not in {"http", "https"}:
        raise WebError("bad_url", "only http and https URLs are accepted", 400)
    if parsed.username or parsed.password:
        raise WebError("bad_url", "URLs with credentials are rejected", 400)
    if host is None or host == "":
        raise WebError("bad_url", "the URL has no host", 400)
    lowered = host.lower().rstrip(".")
    if lowered in _BLOCKED_HOSTS or lowered.endswith((".local", ".localhost", ".internal")):
        raise WebError("ssrf_blocked", "that host is not a public web target", 403)
    if _is_ip(lowered):
        assert_public_addresses([lowered])
    path = parsed.path or "/"
    if parsed.query:
        path = f"{path}?{parsed.query}"
    target = PublicTarget(parsed.scheme, lowered, port, path, "")
    return PublicTarget(parsed.scheme, lowered, port, path, f"{target.origin}{path}")


def assert_public_addresses(addresses: list[str]) -> None:
    if not addresses:
        raise WebError("dns_failed", "the host did not resolve", 502)
    for raw in addresses:
        try:
            address = ipaddress.ip_address(raw)
        except ValueError as exc:
            raise WebError("dns_failed", "a resolver result was not an IP", 502) from exc
        mapped = getattr(address, "ipv4_mapped", None)
        if not address.is_global or (mapped is not None and not mapped.is_global):
            raise WebError("ssrf_blocked", "the host resolved to a non-public address", 403)


def resolve_public(host: str) -> list[str]:
    if _is_ip(host):
        assert_public_addresses([host])
        return [host]
    try:
        infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise WebError("dns_failed", "the host did not resolve", 502) from exc
    found = sorted({str(item[4][0]) for item in infos})
    assert_public_addresses(found)
    return found


def _is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True
