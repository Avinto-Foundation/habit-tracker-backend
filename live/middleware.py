from urllib.parse import parse_qs

from channels.db import database_sync_to_async
from channels.middleware import BaseMiddleware
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser

from . import tickets


@database_sync_to_async
def user_for_ticket(code: str):
    user_id = tickets.redeem(code)
    if user_id is None:
        return AnonymousUser()
    user = get_user_model().objects.filter(pk=user_id, is_active=True).first()
    return user or AnonymousUser()


class TicketAuthMiddleware(BaseMiddleware):
    """Logs the WebSocket in from `?ticket=` (see tickets.py): sets `scope["user"]`."""

    async def __call__(self, scope, receive, send):
        params = parse_qs(scope.get("query_string", b"").decode())
        code = (params.get("ticket") or [""])[0]
        scope = {**scope, "user": await user_for_ticket(code)}
        return await super().__call__(scope, receive, send)
