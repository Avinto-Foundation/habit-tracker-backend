from rest_framework import serializers

from payments import esewa

from .models import MAX_AMOUNT, MIN_AMOUNT, Pledge


class PledgeSerializer(serializers.ModelSerializer):
    """My pledge on a challenge."""

    status_label = serializers.CharField(source="get_status_display", read_only=True)

    class Meta:
        model = Pledge
        fields = ["amount", "status", "status_label", "transaction_uuid", "created_at", "paid_at"]
        read_only_fields = fields


class PledgeCreateSerializer(serializers.Serializer):
    amount = serializers.IntegerField(
        min_value=MIN_AMOUNT,
        max_value=MAX_AMOUNT,
        help_text=f"Whole rupees, Rs {MIN_AMOUNT}–{MAX_AMOUNT:,} (eSewa test mode).",
        error_messages={
            "min_value": f"Pledge at least Rs {MIN_AMOUNT}.",
            "max_value": f"Pledge at most Rs {MAX_AMOUNT:,}.",
        },
    )


class EsewaFormSerializer(serializers.Serializer):
    url = serializers.URLField(help_text="POST the fields here (a normal HTML form).")
    fields = serializers.DictField(child=serializers.CharField())


class PledgeStartSerializer(serializers.Serializer):
    pledge = PledgeSerializer()
    esewa = EsewaFormSerializer()

    @staticmethod
    def build(pledge, form, request) -> dict:
        """`esewa.url` depends on the mode: eSewa's sandbox, or our local test page."""
        return {"pledge": pledge, "esewa": {"url": esewa.form_url(request), "fields": form}}


class VerifySerializer(serializers.Serializer):
    transaction_uuid = serializers.CharField(max_length=64)
    data = serializers.CharField(
        required=False,
        allow_blank=False,
        max_length=4000,
        help_text="The `data` eSewa added to the success address (leave out after a failure).",
    )


class VerifiedSerializer(serializers.Serializer):
    pledge = PledgeSerializer()
    challenge = serializers.IntegerField(allow_null=True, help_text="Its id, for going back.")
