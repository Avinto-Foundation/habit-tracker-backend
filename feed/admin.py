from django.contrib import admin

from .models import Activity, Nudge, Reaction


@admin.register(Activity)
class ActivityAdmin(admin.ModelAdmin):
    list_display = ["actor", "kind", "habit", "date", "streak", "streak_unit", "milestone", "created_at"]
    list_filter = ["kind", "streak_unit"]
    search_fields = ["actor__username", "actor__email", "habit__name"]
    raw_id_fields = ["actor", "habit", "checkin"]
    readonly_fields = ["created_at"]
    list_select_related = ["actor", "habit"]


@admin.register(Reaction)
class ReactionAdmin(admin.ModelAdmin):
    list_display = ["user", "emoji", "activity", "updated_at"]
    list_filter = ["emoji"]
    search_fields = ["user__username"]
    raw_id_fields = ["user", "activity"]
    list_select_related = ["user"]


@admin.register(Nudge)
class NudgeAdmin(admin.ModelAdmin):
    list_display = ["sender", "receiver", "message", "day", "created_at"]
    list_filter = ["message"]
    search_fields = ["sender__username", "receiver__username"]
    raw_id_fields = ["sender", "receiver"]
    list_select_related = ["sender", "receiver"]
