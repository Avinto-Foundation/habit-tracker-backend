from django.contrib import admin

from .models import Notification


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = ["recipient", "kind", "actor", "read_at", "created_at"]
    list_filter = ["kind"]
    search_fields = ["recipient__username", "actor__username"]
    raw_id_fields = [
        "recipient",
        "actor",
        "friendship",
        "squad_invite",
        "reaction",
        "nudge",
        "challenge",
        "participant",
    ]
    list_select_related = ["recipient", "actor"]
