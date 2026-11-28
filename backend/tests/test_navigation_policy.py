"""Tests for the navigation-time URL policy.

These are pure unit tests: no browser and no network. Public addresses are given as
literals so they need no DNS lookup; the only name that is resolved is one that must
fail (``.invalid`` is reserved for exactly that).
"""

import pytest

from app.core.exceptions import InvalidTargetError
from app.core.url_policy import assert_navigation_allowed, is_navigation_allowed

BLOCKED_URLS = [
    "http://127.0.0.1:8000/docs",  # loopback
    "http://10.0.0.5/admin",  # private
    "http://169.254.169.254/latest/meta-data/",  # cloud metadata
    "http://[::1]/",  # IPv6 loopback
    "http://localhost:5174/",  # local name
    "http://api.internal/",  # private suffix
    "http://printer.local/",  # mDNS suffix
    "file:///etc/passwd",  # scheme
    "ftp://example.com/",  # scheme
    "https://user:secret@example.com/login",  # embedded credentials
    "http://does-not-exist.invalid/",  # unresolvable name
]

PUBLIC_URLS = [
    "https://8.8.8.8/",
    "http://93.184.216.34:8080/checkout",
    "http://[2606:4700:4700::1111]/",
]


@pytest.mark.parametrize("url", BLOCKED_URLS)
def test_blocked_targets_are_refused(url: str) -> None:
    assert is_navigation_allowed(url) is False

    with pytest.raises(InvalidTargetError):
        assert_navigation_allowed(url)


@pytest.mark.parametrize("url", PUBLIC_URLS)
def test_public_literal_addresses_are_allowed(url: str) -> None:
    assert_navigation_allowed(url)
    assert is_navigation_allowed(url) is True


def test_unresolvable_name_says_so() -> None:
    with pytest.raises(InvalidTargetError) as excinfo:
        assert_navigation_allowed("http://does-not-exist.invalid/")

    assert "could not be resolved" in str(excinfo.value)


def test_private_literal_says_so() -> None:
    with pytest.raises(InvalidTargetError) as excinfo:
        assert_navigation_allowed("http://192.168.1.10/admin")

    assert "not allowed" in str(excinfo.value)
