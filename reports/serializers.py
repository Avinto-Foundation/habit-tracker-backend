from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from friends.serializers import UserCardSerializer
from staff.serializers import StaffUserCardSerializer

from .models import Report

RESOLVE_ACTIONS = [
    (Report.Action.DISMISS.value, Report.Action.DISMISS.label),
    (Report.Action.REMOVE_CONTENT.value, Report.Action.REMOVE_CONTENT.label),
    (Report.Action.DEACTIVATE_USER.value, Report.Action.DEACTIVATE_USER.label),
]


class ReportCreateSerializer(serializers.Serializer):
    """POST /api/reports/: report a person (`username`) or a feed item (`feed_item`)."""

    username = serializers.CharField(required=False, max_length=150)
    feed_item = serializers.IntegerField(required=False, help_text="A feed item's id.")
    reason = serializers.ChoiceField(choices=Report.Reason.choices)
    note = serializers.CharField(
        required=False, allow_blank=True, max_length=500, default="", help_text="Optional."
    )

    def validate(self, attrs: dict) -> dict:
        if ("username" in attrs) == ("feed_item" in attrs):
            raise serializers.ValidationError("Report either a person (username) or a feed item.")
        return attrs


class MyReportSerializer(serializers.ModelSerializer):
    """What the person who reported sees back."""

    class Meta:
        model = Report
        fields = ["id", "reason", "status", "created_at"]
        read_only_fields = fields


class ReportedItemSerializer(serializers.Serializer):
    id = serializers.IntegerField(allow_null=True, help_text="Null once the item is gone.")
    text = serializers.CharField(help_text='e.g. "Check-in: Read (20 Nov)".')
    exists = serializers.BooleanField()


class AdminReportSerializer(serializers.ModelSerializer):
    """A report as moderators see it."""

    reason_label = serializers.CharField(source="get_reason_display", read_only=True)
    reporter = UserCardSerializer(read_only=True)
    reported_user = StaffUserCardSerializer(read_only=True)
    feed_item = serializers.SerializerMethodField()
    handled_by = UserCardSerializer(read_only=True, allow_null=True)

    class Meta:
        model = Report
        fields = [
            "id",
            "reason",
            "reason_label",
            "note",
            "status",
            "action",
            "reporter",
            "reported_user",
            "feed_item",
            "created_at",
            "handled_by",
            "handled_at",
            "resolution_note",
        ]
        read_only_fields = fields

    @extend_schema_field(ReportedItemSerializer(allow_null=True))
    def get_feed_item(self, report) -> dict | None:
        """The reported feed item, or null for a report about the person."""
        if not report.about_item:
            return None
        data = {
            "id": report.activity_id,
            "text": report.item_text,
            "exists": report.activity_id is not None,
        }
        return ReportedItemSerializer(data).data


class ResolveSerializer(serializers.Serializer):
    action = serializers.ChoiceField(choices=RESOLVE_ACTIONS)
    note = serializers.CharField(
        required=False, allow_blank=True, max_length=500, default="", help_text="Optional."
    )
