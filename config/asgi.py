"""
ASGI config: how the server runs the app, for normal requests **and** WebSockets.

- `http`: the usual Django app (the REST API, admin, docs).
- `websocket`: live updates at `/ws/` (see the `live` app).

`manage.py runserver` uses this too (through Daphne), so one command serves both.
"""

import os

from django.core.asgi import get_asgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

# Set Django up before importing anything that uses models.
django_asgi_app = get_asgi_application()

from channels.routing import ProtocolTypeRouter  # noqa: E402

from live.routing import websocket_application  # noqa: E402

application = ProtocolTypeRouter(
    {
        "http": django_asgi_app,
        "websocket": websocket_application(),
    }
)
