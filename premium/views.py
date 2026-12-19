from django.shortcuts import get_object_or_404
from drf_spectacular.utils import OpenApiExample, OpenApiResponse, extend_schema
from rest_framework import generics, status
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from payments import esewa

from . import services
from .models import PremiumPayment
from .plans import FREE_HABITS, FREE_SQUADS
from .serializers import (
    BuySerializer,
    BuyStartSerializer,
    PremiumStatusSerializer,
    PremiumVerifiedSerializer,
    PremiumVerifySerializer,
)

TEST_MODE = "**Test mode only:** eSewa's sandbox (or the local stand-in), no real money."
CANT_CHECK = (
    "We couldn't reach eSewa to check the payment. We'll keep checking: look again in a "
    "few minutes."
)


@extend_schema(tags=["premium"])
class PremiumView(generics.GenericAPIView):
    """GET /api/premium/"""

    serializer_class = PremiumStatusSerializer

    @extend_schema(
        summary="My plan, limits and the premium plans",
        description=(
            f"Free: up to {FREE_HABITS} active habits and {FREE_SQUADS} squads you create. "
            "Premium: no limits. `limits` says what you use (`limit` is null with Premium). "
            "Nothing is ever taken away when Premium ends: you just can't add more."
        ),
    )
    def get(self, request):
        user = request.user
        return Response(PremiumStatusSerializer(PremiumStatusSerializer.build(user, services.usage(user))).data)


@extend_schema(tags=["premium"])
class BuyView(generics.GenericAPIView):
    """POST /api/premium/buy/"""

    serializer_class = BuySerializer
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "premium"

    @extend_schema(
        summary="Buy a premium plan",
        description=(
            "Returns a pending payment and the eSewa form to send (POST `esewa.fields` to "
            "`esewa.url`). It counts only after `POST /api/premium/esewa/verify/` confirms "
            "it with eSewa. Buying while premium adds the days to the current end date. "
            "Max 20 per hour. " + TEST_MODE
        ),
        examples=[OpenApiExample("Monthly", value={"plan": "monthly"}, request_only=True)],
        responses={201: BuyStartSerializer},
    )
    def post(self, request):
        serializer = BuySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        payment, form = services.start(request.user, serializer.validated_data["plan"])
        data = {"payment": payment, "esewa": {"url": esewa.form_url(request), "fields": form}}
        return Response(BuyStartSerializer(data).data, status=status.HTTP_201_CREATED)


@extend_schema(tags=["premium"])
class VerifyView(generics.GenericAPIView):
    """POST /api/premium/esewa/verify/"""

    serializer_class = PremiumVerifySerializer
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "premium_verify"

    @extend_schema(
        summary="Check a premium payment with eSewa",
        description=(
            "Call it when eSewa sends the person back (to the success page with its "
            "`data`, or to the failure page without). The payment counts only if eSewa's "
            "status check says it's complete for the right amount. Your own payments "
            "only. " + TEST_MODE
        ),
        responses={
            200: PremiumVerifiedSerializer,
            400: OpenApiResponse(description="The `data` isn't genuine or not for this payment."),
            404: OpenApiResponse(description="No such payment of yours."),
            503: OpenApiResponse(description=CANT_CHECK),
        },
    )
    def post(self, request):
        serializer = PremiumVerifySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        payment = get_object_or_404(
            PremiumPayment,
            transaction_uuid=serializer.validated_data["transaction_uuid"],
            user=request.user,
        )
        try:
            payment = services.confirm(payment, serializer.validated_data.get("data"), request)
        except services.PremiumError as error:
            raise ValidationError({"detail": str(error)}) from None
        except esewa.EsewaError:
            return Response({"detail": CANT_CHECK}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        user = request.user
        user.refresh_from_db(fields=["premium_until"])
        return Response(
            PremiumVerifiedSerializer(
                {"payment": payment, "is_premium": user.is_premium, "premium_until": user.premium_until}
            ).data
        )
