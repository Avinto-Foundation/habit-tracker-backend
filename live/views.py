from drf_spectacular.utils import extend_schema
from rest_framework import generics
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from . import tickets
from .serializers import WsTicketSerializer


class WsTicketView(generics.GenericAPIView):
    """POST /api/ws-ticket/: a ticket for opening the live updates WebSocket."""

    serializer_class = WsTicketSerializer
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "ws_ticket"

    @extend_schema(
        summary="Get a WebSocket ticket",
        description=(
            "Live updates come through a WebSocket at `ws://<server>/ws/?ticket=<ticket>`. "
            f"A ticket works **once**, within **{tickets.TICKET_SECONDS} seconds** (so the "
            "login token never appears in an address). Get a new one for every "
            "(re)connection. Max 120 per hour.\n\n"
            "Messages are JSON `{\"type\": ..., \"data\": ...}`:\n"
            "- `feed.created`: a new check-in from you, a friend or a squad mate (a feed item)\n"
            "- `feed.deleted`: `{\"id\"}`, a check-in was undone\n"
            "- `reactions.updated`: `{\"id\", \"reactions\"}`, new counts for a feed item\n"
            "- `nudge.received`: a nudge sent to you\n\n"
            "Send `{\"type\": \"ping\"}` to check the connection (answer: `{\"type\": \"pong\"}`). "
            "A missing, used or expired ticket closes the socket with code **4401**."
        ),
        tags=["live"],
        request=None,
        responses={200: WsTicketSerializer},
    )
    def post(self, request):
        code, expires = tickets.issue(request.user)
        return Response(WsTicketSerializer({"ticket": code, "expires_at": expires}).data)
