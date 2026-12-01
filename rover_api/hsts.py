"""Outer ASGI middleware that sets one canonical HSTS header on HTTPS responses.

Pure standard library so it can be tested without Django or Saleor.

It wraps the *final* exported Saleor application, so it also covers the
responses Saleor sends before Django (``/health/`` and CORS preflight).

Trust model
-----------
A response gets HSTS only when the request reached us over HTTPS:

* ``scope["scheme"] == "https"``: Uvicorn terminated TLS itself, or its own
  ``--forwarded-allow-ips`` proxy handling already trusted the proxy; or
* ``ROVER_HSTS_PROXY_TRUST=aca-ingress`` and the **rightmost**
  ``X-Forwarded-Proto`` value is ``https``. On Azure Container Apps with
  ``allowInsecure: false`` every request reaches the container through the
  platform ingress (plain HTTP is redirected there before it reaches us) and
  the ingress appends/sets ``X-Forwarded-Proto``. Only the value nearest to us
  is believed; a client-supplied value further left is ignored.

Without the trust setting the forwarded headers are never read, so a client
cannot obtain HSTS on plaintext by spoofing them.
"""

from __future__ import annotations

import os
from typing import Any, Awaitable, Callable

HSTS_HEADER = b"strict-transport-security"
HSTS_VALUE = b"max-age=31536000; includeSubDomains"
TRUST_ENV = "ROVER_HSTS_PROXY_TRUST"
TRUST_ACA = "aca-ingress"

Scope = dict
Receive = Callable[[], Awaitable[dict]]
Send = Callable[[dict], Awaitable[None]]
ASGIApp = Callable[[Scope, Receive, Send], Awaitable[None]]


def _forwarded_proto(headers: Any) -> str | None:
    """Rightmost X-Forwarded-Proto value across all occurrences, lower-cased."""
    last: str | None = None
    for name, value in headers or ():
        if name.lower() == b"x-forwarded-proto":
            parts = [p.strip() for p in value.decode("latin1").split(",")]
            parts = [p for p in parts if p]
            if parts:
                last = parts[-1].lower()
    return last


def request_is_https(scope: Scope, proxy_trust: str | None) -> bool:
    if scope.get("scheme") == "https":
        return True
    if proxy_trust == TRUST_ACA:
        return _forwarded_proto(scope.get("headers")) == "https"
    return False


def with_hsts(headers: Any) -> list[tuple[bytes, bytes]]:
    """Copy of headers with every HSTS occurrence replaced by one canonical value."""
    out = [(k, v) for k, v in (headers or ()) if k.lower() != HSTS_HEADER]
    out.append((HSTS_HEADER, HSTS_VALUE))
    return out


def hsts_middleware(app: ASGIApp, proxy_trust: str | None = None) -> ASGIApp:
    if proxy_trust is None:
        proxy_trust = os.environ.get(TRUST_ENV, "").strip().lower() or None
    if proxy_trust not in (None, TRUST_ACA):
        raise ValueError(f"{TRUST_ENV} must be unset or {TRUST_ACA!r}, got {proxy_trust!r}")

    async def hsts_wrapper(scope: Scope, receive: Receive, send: Send) -> None:
        if scope.get("type") != "http" or not request_is_https(scope, proxy_trust):
            await app(scope, receive, send)
            return

        async def send_with_hsts(message: dict) -> None:
            if message.get("type") == "http.response.start":
                message = dict(message)
                message["headers"] = with_hsts(message.get("headers"))
            await send(message)

        await app(scope, receive, send_with_hsts)

    return hsts_wrapper
