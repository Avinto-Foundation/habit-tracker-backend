from rest_framework import serializers


class PublicKeySerializer(serializers.Serializer):
    enabled = serializers.BooleanField(help_text="False when the server has no VAPID keys.")
    public_key = serializers.CharField(
        allow_null=True, help_text="Give this to pushManager.subscribe() as applicationServerKey."
    )


class KeysSerializer(serializers.Serializer):
    p256dh = serializers.CharField(max_length=200)
    auth = serializers.CharField(max_length=100)


class SubscriptionSerializer(serializers.Serializer):
    """What the browser's `subscription.toJSON()` gives (expirationTime is ignored)."""

    endpoint = serializers.URLField(max_length=1000)
    keys = KeysSerializer()

    def validate_endpoint(self, value):
        if not value.startswith("https://"):
            raise serializers.ValidationError("Push addresses always start with https://.")
        return value


class EndpointSerializer(serializers.Serializer):
    endpoint = serializers.URLField(max_length=1000)
