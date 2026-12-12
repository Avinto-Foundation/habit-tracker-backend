from drf_spectacular.utils import OpenApiExample, OpenApiResponse, extend_schema
from rest_framework import generics
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from . import services
from .models import settings_for
from .serializers import ReminderSettingsSerializer, UnsubscribedSerializer

BROKEN_LINK = "This link doesn't work. You can turn reminders off on your profile page."


class MyReminderSettingsView(generics.GenericAPIView):
    """GET / PATCH /api/auth/me/reminders/"""

    serializer_class = ReminderSettingsSerializer

    @extend_schema(
        summary="My reminder settings",
        description=(
            "The daily reminder email: on or off, and when (your time zone). It's sent only "
            "if you still have habits due today that aren't done, at most once a day. "
            "New accounts: on, at 20:00."
        ),
        tags=["reminders"],
    )
    def get(self, request):
        return Response(self.get_serializer(settings_for(request.user)).data)

    @extend_schema(
        summary="Change my reminder settings",
        tags=["reminders"],
        examples=[
            OpenApiExample("Every day at 7 am", value={"enabled": True, "time": "07:00"}),
            OpenApiExample("Off", value={"enabled": False}),
        ],
    )
    def patch(self, request):
        serializer = self.get_serializer(settings_for(request.user), data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)


class UnsubscribeView(generics.GenericAPIView):
    """POST /api/reminders/unsubscribe/<token>/"""

    serializer_class = UnsubscribedSerializer
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "unsubscribe"

    @extend_schema(
        summary="Turn reminders off from an email link",
        description=(
            "The link at the bottom of every reminder email. No login needed: the token "
            "in the link is signed, so it only works for that person. Max 30 per hour."
        ),
        tags=["reminders"],
        request=None,
        responses={
            200: UnsubscribedSerializer,
            400: OpenApiResponse(description=f'{{"detail": "{BROKEN_LINK}"}}'),
        },
    )
    def post(self, request, token):
        user = services.user_from_token(token)
        if user is None:
            raise ValidationError({"detail": BROKEN_LINK})
        services.turn_off(user)
        return Response({"enabled": False})
