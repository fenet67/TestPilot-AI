"""Target-URL policy.

The agent drives a real browser at a URL supplied by the user. That makes the URL
untrusted input, and an unchecked one is a server-side request forgery (SSRF)
primitive: point it at ``http://127.0.0.1:8000`` or ``http://169.254.169.254`` and
the server happily fetches its own internals.

Two entry points, because the two moments have different constraints:

* :func:`assert_target_is_allowed` runs when a session is created. It inspects the
  URL text only — creating a session must not touch the network.
* :func:`assert_navigation_allowed` runs immediately before the browser opens a URL,
  and again for every request the page makes. It adds DNS resolution, so a public
  name that points at ``10.0.0.5`` is refused, and it covers redirects, because a
  redirect is just another request.

A DNS answer can still change between our check and Chromium's own lookup (DNS
rebinding), which is why the browser is contained separately (fresh context, no
downloads, no shell). See ``docs/architecture.md`` §7.

Only test sites you own or have explicit permission to test.
"""

import ipaddress
import socket
from urllib.parse import urlsplit

from pydantic import HttpUrl

from app.core.exceptions import InvalidTargetError

ALLOWED_SCHEMES = frozenset({"http", "https"})

# Names that always mean "this machine" or a private network, regardless of DNS.
BLOCKED_HOSTNAMES = frozenset(
    {
        "localhost",
        "localhost.localdomain",
        "ip6-localhost",
        "ip6-loopback",
        "metadata",  # cloud metadata hostnames (GCP/Azure style)
        "metadata.google.internal",
    }
)

# Suffixes that resolve inside a private or local network.
BLOCKED_HOST_SUFFIXES = (".localhost", ".local", ".internal", ".home.arpa", ".lan")


def assert_target_is_allowed(url: HttpUrl) -> None:
    """Raise :class:`InvalidTargetError` unless ``url`` targets a public host.

    No name resolution happens here: this is the session-creation check, and it
    must stay pure.
    """
    # Credentials in the URL are a common trick for hiding the real host
    # (``https://trusted.example@10.0.0.5/``) and we have no use for them.
    if url.username or url.password:
        raise InvalidTargetError("URLs with embedded credentials are not allowed.")

    _assert_host_is_allowed(_normalized_host(url.host))


def assert_navigation_allowed(url: str) -> None:
    """Raise :class:`InvalidTargetError` unless the browser may fetch ``url``.

    Used for the first navigation and, through the engine's request guard, for
    every request the page makes — which is how redirects are covered.
    """
    parts = urlsplit(url)
    scheme = parts.scheme.lower()
    if scheme not in ALLOWED_SCHEMES:
        raise InvalidTargetError(
            f"Only http and https URLs can be opened in a browser, not '{scheme or 'unknown'}'."
        )
    if parts.username or parts.password:
        raise InvalidTargetError("URLs with embedded credentials are not allowed.")

    host = _normalized_host(parts.hostname)
    _assert_host_is_allowed(host)

    try:
        ipaddress.ip_address(host)
    except ValueError:
        # A DNS name. Its text passed the name checks; now the addresses behind it
        # must be public too, or ``http://internal.corp.example`` slips through.
        _assert_resolves_publicly(host)


def is_navigation_allowed(url: str) -> bool:
    """Non-raising form of :func:`assert_navigation_allowed`."""
    try:
        assert_navigation_allowed(url)
    except InvalidTargetError:
        return False
    return True


def _assert_host_is_allowed(host: str) -> None:
    """Refuse blocked names and non-public literal addresses.

    DNS names pass through unchanged; resolution is checked by the caller that
    needs it.
    """
    if not host:
        raise InvalidTargetError("The URL must include a hostname.")

    if host in BLOCKED_HOSTNAMES or host.endswith(BLOCKED_HOST_SUFFIXES):
        raise InvalidTargetError(f"Target host '{host}' is a local address and is not allowed.")

    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return

    if not _is_public(address):
        raise InvalidTargetError(
            f"Target host '{host}' is a private, loopback or reserved address and is not allowed."
        )


def _assert_resolves_publicly(host: str) -> None:
    """Raise unless every address ``host`` resolves to is publicly routable."""
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError as exc:
        raise InvalidTargetError(f"Target host '{host}' could not be resolved.") from exc

    addresses = {str(info[4][0]).split("%")[0] for info in infos}
    if not addresses:
        raise InvalidTargetError(f"Target host '{host}' did not resolve to any address.")

    for raw in addresses:
        try:
            address = ipaddress.ip_address(raw)
        except ValueError as exc:
            raise InvalidTargetError(
                f"Target host '{host}' resolved to the unreadable address '{raw}'."
            ) from exc
        if not _is_public(address):
            raise InvalidTargetError(
                f"Target host '{host}' resolves to the private or reserved address "
                f"'{raw}', which is not allowed."
            )


def _is_public(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return address.is_global and not address.is_multicast


def _normalized_host(host: str | None) -> str:
    """Hostname in lowercase without IPv6 brackets or a trailing root dot."""
    return (host or "").strip().lower().strip("[]").rstrip(".")
