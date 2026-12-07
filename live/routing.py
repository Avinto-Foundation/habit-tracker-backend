from channels.security.websocket import OriginValidator
from django.conf import settings
from django.urls import path

from .consumers import LiveConsumer
from .middleware import TicketAuthMiddleware

websocket_urlpatterns = [path("ws/", LiveConsumer.as_asgi())]


def websocket_application():
    """WebSockets: only from our own frontend (same list as CORS), logged in by ticket.

    The origin check stops another website from opening a socket in a visitor's
    browser (a ticket is still needed too).
    """
    from channels.routing import URLRouter

    return OriginValidator(
        TicketAuthMiddleware(URLRouter(websocket_urlpatterns)), settings.CORS_ALLOWED_ORIGINS
    )
