"""One-time tickets for opening a WebSocket.

Browsers can't send an Authorization header when opening a WebSocket, so the
usual trick is to put the login token in the address (`/ws/?token=...`). But
addresses end up in server and proxy logs, and a token works for 15 minutes.
Instead the app first asks for a ticket (a normal, logged-in API call), then
opens `/ws/?ticket=...`. A ticket works **once**, for **30 seconds**, so one
found in a log is useless.

Tickets live in the cache (Redis in Docker, memory otherwise): nothing to clean up.
"""

import secrets
from datetime import datetime, timedelta

from django.core.cache import cache
from django.utils import timezone

TICKET_SECONDS = 30
_PREFIX = "ws-ticket:"


def issue(user) -> tuple[str, datetime]:
    """A new ticket for `user`, and when it stops working."""
    code = secrets.token_urlsafe(24)
    expires = timezone.now() + timedelta(seconds=TICKET_SECONDS)
    # Kept a little longer than it's valid; `redeem` checks the time itself.
    cache.set(
        _PREFIX + code, {"user": user.pk, "expires": expires.timestamp()}, TICKET_SECONDS * 2
    )
    return code, expires


def redeem(code: str) -> int | None:
    """The user id for a ticket, or None. Each ticket works only once."""
    if not code:
        return None
    key = _PREFIX + code
    data = cache.get(key)
    if data is None:
        return None
    cache.delete(key)
    if timezone.now().timestamp() > data["expires"]:
        return None
    return data["user"]
