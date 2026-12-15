from django.contrib import admin

from .models import UserBadge


@admin.register(UserBadge)
class UserBadgeAdmin(admin.ModelAdmin):
    list_display = ["badge", "user", "earned_at"]
    list_filter = ["badge"]
    search_fields = ["user__email", "user__username"]
    list_select_related = ["user"]
    autocomplete_fields = ["user"]
    date_hierarchy = "earned_at"
