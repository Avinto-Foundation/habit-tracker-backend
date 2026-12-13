from django.conf import settings
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import generics, status
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from . import services
from .models import PushSubscription
from .serializers import EndpointSerializer, PublicKeySerializer, SubscriptionSerializer

PUSH_OFF = "Push notifications aren't set up on this server."


class PublicKeyView(generics.GenericAPIView):
    """GET /api/push/public-key/"""

    serializer_class = PublicKeySerializer

    @extend_schema(
        summary="Is push on, and the key for subscribing",
        description="`enabled: false` (and no key) when the server has no VAPID keys.",
        tags=["push"],
    )
    def get(self, request):
        enabled = services.is_enabled()
        return Response(
            {"enabled": enabled, "public_key": settings.VAPID_PUBLIC_KEY if enabled else None}
        )


class SubscriptionView(generics.GenericAPIView):
    """POST / DELETE /api/push/subscriptions/: this device on or off."""

    serializer_class = SubscriptionSerializer
    throttle_scope = "push_subscribe"

    def get_throttles(self):
        return [ScopedRateThrottle()] if self.request.method == "POST" else []

    @extend_schema(
        summary="Turn push on for this device",
        description=(
            "Send the browser's `subscription.toJSON()`. Saving the same device again "
            "just updates it (also when another account used this browser before: it's "
            "yours now). Max 30 per hour."
        ),
        tags=["push"],
        responses={
            201: None,
            400: OpenApiResponse(description="Not a valid push subscription."),
            503: OpenApiResponse(description=PUSH_OFF),
        },
    )
    def post(self, request):
        if not services.is_enabled():
            return Response({"detail": PUSH_OFF}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        PushSubscription.objects.update_or_create(
            endpoint=data["endpoint"],
            defaults={
                "user": request.user,
                "p256dh": data["keys"]["p256dh"],
                "auth": data["keys"]["auth"],
                "user_agent": request.headers.get("User-Agent", "")[:300],
            },
        )
        return Response(status=status.HTTP_201_CREATED)

    @extend_schema(
        summary="Turn push off for this device",
        description="Only your own devices; nothing happens if it wasn't saved.",
        tags=["push"],
        request=EndpointSerializer,
        responses={204: None},
    )
    def delete(self, request):
        serializer = EndpointSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        PushSubscription.objects.filter(
            user=request.user, endpoint=serializer.validated_data["endpoint"]
        ).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
