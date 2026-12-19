from django.shortcuts import get_object_or_404
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import generics, status
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from challenges import services as challenges
from challenges.models import Participant
from challenges.views import NOT_YOURS, my_challenge
from habits.dates import user_today

from . import services
from payments.esewa import EsewaError
from .models import Pledge
from .serializers import (
    PledgeCreateSerializer,
    PledgeSerializer,
    PledgeStartSerializer,
    VerifiedSerializer,
    VerifySerializer,
)

TEST_MODE = "**Test mode only:** eSewa's sandbox, no real money."
CANT_CHECK = (
    "We couldn't reach eSewa to check the payment. We'll keep checking: look again in a "
    "few minutes."
)


class PledgeView(generics.GenericAPIView):
    """GET / POST /api/challenges/<id>/pledge/"""

    serializer_class = PledgeCreateSerializer
    throttle_scope = "pledge"

    def get_throttles(self):
        return [ScopedRateThrottle()] if self.request.method == "POST" else []

    @extend_schema(
        summary="My pledge on a challenge",
        description="The latest one (any status), or `null`.",
        tags=["pledges"],
        responses={200: PledgeSerializer(allow_null=True), 404: NOT_YOURS},
    )
    def get(self, request, pk):
        challenge = my_challenge(request, pk)
        pledge = Pledge.objects.filter(challenge=challenge, user=request.user).first()
        return Response(PledgeSerializer(pledge).data if pledge else None)

    @extend_schema(
        summary="Pledge money on a challenge",
        description=(
            "Only once you've joined, and until the end of the start day (yours). Returns "
            "a pending pledge and the eSewa form to send (POST `esewa.fields` to "
            "`esewa.url`). It's paid only after `POST /api/pledges/esewa/verify/` confirms "
            "it with eSewa. Max 20 per hour. " + TEST_MODE
        ),
        tags=["pledges"],
        responses={
            201: PledgeStartSerializer,
            400: OpenApiResponse(description="Not in it, too late, already pledged, or amount."),
            404: NOT_YOURS,
        },
    )
    def post(self, request, pk):
        challenge = my_challenge(request, pk)
        serializer = PledgeCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        if not Participant.objects.filter(challenge=challenge, user=request.user).exists():
            raise ValidationError({"detail": "Join the challenge first, then pledge."})
        if not challenges.can_join(challenge, user_today(request.user)):
            raise ValidationError({"detail": "It has started, so it's too late to pledge."})
        try:
            pledge, form = services.start(challenge, request.user, serializer.validated_data["amount"])
        except services.PledgeError as error:
            raise ValidationError({"detail": str(error)}) from None
        data = PledgeStartSerializer(PledgeStartSerializer.build(pledge, form, request)).data
        return Response(data, status=status.HTTP_201_CREATED)


class EsewaVerifyView(generics.GenericAPIView):
    """POST /api/pledges/esewa/verify/"""

    serializer_class = VerifySerializer
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "pledge_verify"

    @extend_schema(
        summary="Check a pledge payment with eSewa",
        description=(
            "Call it when eSewa sends the person back (to the success page with its "
            "`data`, or to the failure page without). The payment counts only if eSewa's "
            "status check says it's complete for the right amount. Your own pledges only. "
            + TEST_MODE
        ),
        tags=["pledges"],
        responses={
            200: VerifiedSerializer,
            400: OpenApiResponse(description="The `data` isn't genuine or not for this pledge."),
            404: OpenApiResponse(description="No such pledge of yours."),
            503: OpenApiResponse(description=CANT_CHECK),
        },
    )
    def post(self, request):
        serializer = VerifySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        pledge = get_object_or_404(
            Pledge, transaction_uuid=serializer.validated_data["transaction_uuid"], user=request.user
        )
        try:
            pledge = services.confirm(pledge, serializer.validated_data.get("data"))
        except services.PledgeError as error:
            raise ValidationError({"detail": str(error)}) from None
        except EsewaError:
            return Response({"detail": CANT_CHECK}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        return Response(
            VerifiedSerializer({"pledge": pledge, "challenge": pledge.challenge_id}).data
        )
