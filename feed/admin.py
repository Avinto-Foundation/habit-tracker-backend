from django.contrib import admin

from .models import Activity


@admin.register(Activity)
class ActivityAdmin(admin.ModelAdmin):
    list_display = ["actor", "kind", "habit", "date", "streak", "streak_unit", "milestone", "created_at"]
    list_filter = ["kind", "streak_unit"]
    search_fields = ["actor__username", "actor__email", "habit__name"]
    raw_id_fields = ["actor", "habit", "checkin"]
    readonly_fields = ["created_at"]
    list_select_related = ["actor", "habit"]
