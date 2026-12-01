from django.contrib import admin

from .models import Membership, Squad, SquadInvite


class MembershipInline(admin.TabularInline):
    model = Membership
    extra = 0
    autocomplete_fields = ["user"]
    readonly_fields = ["joined_at"]


@admin.register(Squad)
class SquadAdmin(admin.ModelAdmin):
    list_display = ["__str__", "owner", "created_at"]
    search_fields = ["name", "owner__username", "owner__email"]
    autocomplete_fields = ["owner"]
    readonly_fields = ["created_at", "updated_at"]
    inlines = [MembershipInline]
    list_select_related = ["owner"]


@admin.register(SquadInvite)
class SquadInviteAdmin(admin.ModelAdmin):
    list_display = ["__str__", "from_user", "created_at"]
    search_fields = ["squad__name", "to_user__username", "from_user__username"]
    autocomplete_fields = ["squad", "from_user", "to_user"]
    readonly_fields = ["created_at"]
    list_select_related = ["squad", "from_user", "to_user"]
