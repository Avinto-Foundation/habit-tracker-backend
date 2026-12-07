from rest_framework import serializers


class WsTicketSerializer(serializers.Serializer):
    """A one-time ticket for opening the live updates WebSocket."""

    ticket = serializers.CharField(help_text="Use once, within 30 seconds: /ws/?ticket=<ticket>")
    expires_at = serializers.DateTimeField()
