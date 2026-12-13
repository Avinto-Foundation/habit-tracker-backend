from django.contrib import admin, messages

from . import services
from .models import Pledge


@admin.register(Pledge)
class PledgeAdmin(admin.ModelAdmin):
    list_display = ["challenge_name", "user", "amount", "status", "paid_at", "refunded_at"]
    list_filter = ["status"]
    search_fields = ["challenge_name", "user__username", "transaction_uuid", "esewa_ref"]
    list_select_related = ["user"]
    actions = ["mark_refunded"]
    # Money records: nothing is edited by hand except through the action below.
    readonly_fields = [
        "challenge",
        "challenge_name",
        "user",
        "amount",
        "status",
        "transaction_uuid",
        "esewa_ref",
        "created_at",
        "paid_at",
        "settled_at",
        "refunded_at",
    ]

    def has_add_permission(self, request):
        return False

    @admin.action(description="I've paid these back (refund due → refunded)")
    def mark_refunded(self, request, queryset):
        done = services.mark_refunded(queryset)
        self.message_user(request, f"{done} pledge(s) marked as refunded.", messages.SUCCESS)
