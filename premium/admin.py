from django.contrib import admin

from .models import PremiumPayment


@admin.register(PremiumPayment)
class PremiumPaymentAdmin(admin.ModelAdmin):
    list_display = ["created_at", "user", "plan", "amount", "status", "premium_until"]
    list_filter = ["status", "plan"]
    search_fields = ["user__username", "user__email", "transaction_uuid", "esewa_ref"]
    list_select_related = ["user"]
    readonly_fields = [
        "user",
        "plan",
        "amount",
        "days",
        "status",
        "transaction_uuid",
        "esewa_ref",
        "created_at",
        "paid_at",
        "premium_until",
    ]

    def has_add_permission(self, request):
        return False  # people buy in the app
