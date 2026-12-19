from django.contrib import admin

from .models import TestPayment


@admin.register(TestPayment)
class TestPaymentAdmin(admin.ModelAdmin):
    list_display = ["created_at", "transaction_uuid", "total_amount", "ref_id"]
    search_fields = ["transaction_uuid", "ref_id"]
