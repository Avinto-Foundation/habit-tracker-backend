from django.contrib import admin

from .models import Report


@admin.register(Report)
class ReportAdmin(admin.ModelAdmin):
    list_display = ["created_at", "reason", "reported_user", "item_text", "reporter", "status"]
    list_filter = ["status", "reason", "action"]
    search_fields = ["reported_user__username", "reporter__username", "note", "item_text"]
    list_select_related = ["reported_user", "reporter"]
    readonly_fields = [
        "reporter",
        "reported_user",
        "activity",
        "about_item",
        "item_text",
        "reason",
        "note",
        "created_at",
    ]
    autocomplete_fields = ["handled_by"]
    date_hierarchy = "created_at"

    def has_add_permission(self, request):
        return False  # people report things in the app
