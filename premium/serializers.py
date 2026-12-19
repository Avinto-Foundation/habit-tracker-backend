from rest_framework import serializers

from pledges.serializers import EsewaFormSerializer

from .models import PremiumPayment
from .plans import CHOICES, FREE_HABITS, FREE_SQUADS, PLANS


class PlanSerializer(serializers.Serializer):
    key = serializers.ChoiceField(choices=CHOICES)
    name = serializers.CharField()
    amount = serializers.IntegerField(help_text="Whole rupees (eSewa test mode).")
    days = serializers.IntegerField()


class UsageSerializer(serializers.Serializer):
    used = serializers.IntegerField()
    limit = serializers.IntegerField(allow_null=True, help_text="Null with Premium (no limit).")


class LimitsSerializer(serializers.Serializer):
    habits = UsageSerializer(help_text="Active (not archived) habits.")
    squads = UsageSerializer(help_text="Squads you created.")


class FreeLimitsSerializer(serializers.Serializer):
    habits = serializers.IntegerField()
    squads = serializers.IntegerField()


class PremiumPaymentSerializer(serializers.ModelSerializer):
    status_label = serializers.CharField(source="get_status_display", read_only=True)

    class Meta:
        model = PremiumPayment
        fields = [
            "plan",
            "amount",
            "days",
            "status",
            "status_label",
            "transaction_uuid",
            "created_at",
            "paid_at",
            "premium_until",
        ]
        read_only_fields = fields


class PremiumStatusSerializer(serializers.Serializer):
    """GET /api/premium/. Built from the user with `build`."""

    is_premium = serializers.BooleanField()
    premium_until = serializers.DateTimeField(
        allow_null=True, help_text="When Premium ends (or ended). Null if never bought."
    )
    limits = LimitsSerializer()
    free_limits = FreeLimitsSerializer()
    plans = PlanSerializer(many=True)

    @staticmethod
    def build(user, usage: dict) -> dict:
        return {
            "is_premium": user.is_premium,
            "premium_until": user.premium_until,
            "limits": usage,
            "free_limits": {"habits": FREE_HABITS, "squads": FREE_SQUADS},
            "plans": list(PLANS.values()),
        }


class BuySerializer(serializers.Serializer):
    plan = serializers.ChoiceField(choices=CHOICES)


class BuyStartSerializer(serializers.Serializer):
    payment = PremiumPaymentSerializer()
    esewa = EsewaFormSerializer()


class PremiumVerifySerializer(serializers.Serializer):
    transaction_uuid = serializers.CharField(max_length=64)
    data = serializers.CharField(
        required=False,
        allow_blank=False,
        max_length=4000,
        help_text="The `data` eSewa added to the success address (leave out after a failure).",
    )


class PremiumVerifiedSerializer(serializers.Serializer):
    payment = PremiumPaymentSerializer()
    is_premium = serializers.BooleanField()
    premium_until = serializers.DateTimeField(allow_null=True)
