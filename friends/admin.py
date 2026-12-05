from django.contrib import admin

from .models import Friendship, InviteLink


@admin.register(Friendship)
class FriendshipAdmin(admin.ModelAdmin):
    list_display = ["__str__", "from_user", "to_user", "status", "created_at", "accepted_at"]
    list_filter = ["status"]
    search_fields = [
        "from_user__username",
        "from_user__email",
        "to_user__username",
        "to_user__email",
    ]
    autocomplete_fields = ["from_user", "to_user"]
    readonly_fields = ["created_at"]
    list_select_related = ["from_user", "to_user"]


@admin.register(InviteLink)
class InviteLinkAdmin(admin.ModelAdmin):
    list_display = ["user", "code", "created_at"]
    search_fields = ["user__username", "user__email", "code"]
    autocomplete_fields = ["user"]
    readonly_fields = ["created_at"]
    list_select_related = ["user"]
