from channels.generic.websocket import AsyncJsonWebsocketConsumer

from .events import group_name

# Like HTTP 401: the app should get a new ticket (log in again if that fails).
NOT_LOGGED_IN = 4401


class LiveConsumer(AsyncJsonWebsocketConsumer):
    """One open WebSocket (`/ws/`) for one logged-in person.

    It joins that person's own group (`user_<id>`), and everything sent to the group
    (see events.py) is passed on as `{"type": ..., "data": ...}`. The app only
    listens; the one message it may send is `{"type": "ping"}` (answered with
    `{"type": "pong"}`) to check the connection is alive.
    """

    group: str | None = None

    async def connect(self):
        user = self.scope.get("user")
        # Accept first, then close with our own code: a refused handshake reaches
        # the browser as a bare 1006, so the app couldn't tell "log in again" apart
        # from "the network dropped".
        await self.accept()
        if user is None or not user.is_authenticated:
            await self.close(code=NOT_LOGGED_IN)
            return
        self.group = group_name(user.pk)
        await self.channel_layer.group_add(self.group, self.channel_name)

    async def disconnect(self, code):
        if self.group:
            await self.channel_layer.group_discard(self.group, self.channel_name)

    async def receive_json(self, content, **kwargs):
        if isinstance(content, dict) and content.get("type") == "ping":
            await self.send_json({"type": "pong"})

    async def live_event(self, message):
        """A `live.event` sent to my group: pass it on to the app."""
        await self.send_json({"type": message["event"], "data": message["data"]})
