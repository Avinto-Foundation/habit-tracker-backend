from rest_framework import serializers

from .models import ReminderSettings, validate_quarter_hour


class ReminderSettingsSerializer(serializers.ModelSerializer):
    """My daily reminder email: on or off, and the time (my own time zone)."""

    time = serializers.TimeField(
        format="%H:%M",
        input_formats=["%H:%M", "%H:%M:%S"],
        validators=[validate_quarter_hour],
        help_text="HH:MM in your time zone, on the hour or at :15, :30 or :45.",
    )

    class Meta:
        model = ReminderSettings
        fields = ["enabled", "time"]


class UnsubscribedSerializer(serializers.Serializer):
    enabled = serializers.BooleanField(help_text="Always false: reminders are off now.")
