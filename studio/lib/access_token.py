"""Optional bearer token for clients that are not on this machine.

The Studio binds to 127.0.0.1 by default, so nothing here changes unless
``H3_STUDIO_TOKEN`` is set. With a token configured, a request that does not
come from the loopback interface must present it — except for the page and
its static files, which the browser needs before it can attach anything.

The policy lives in pure functions so it can be tested without a server.
"""
from __future__ import annotations

import hmac
import ipaddress
import os

ENV = "H3_STUDIO_TOKEN"

# The browser must be able to load the page and its assets without a token;
# every API call it makes afterwards carries one.
BOOTSTRAP_PATHS = ("/", "/editor", "/favicon.ico")
BOOTSTRAP_PREFIXES = ("/static/",)


def configured_token() -> str:
    """The token from the environment, or an empty string when unset."""
    return (os.environ.get(ENV) or "").strip()


def client_host(forwarded: str | None, direct: str | None) -> str:
    """The address that made the request, preferring the proxy header.

    Tailscale serve and other proxies connect from the loopback interface, so
    without ``X-Forwarded-For`` a remote visitor would look local.
    """
    if forwarded:
        first = forwarded.split(",")[0].strip()
        if first:
            return first
    return (direct or "").strip()


def is_local(host: str) -> bool:
    if not host:
        return False
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def is_bootstrap(path: str) -> bool:
    return path in BOOTSTRAP_PATHS or any(path.startswith(prefix) for prefix in BOOTSTRAP_PREFIXES)


def allows(path: str, host: str, authorization: str, token: str) -> bool:
    """Whether one request may proceed."""
    if not token:
        return True
    if is_local(host):
        return True
    if is_bootstrap(path):
        return True
    value = (authorization or "").strip()
    if not value[:7].lower() == "bearer ":
        return False
    return hmac.compare_digest(value[7:].strip(), token)
