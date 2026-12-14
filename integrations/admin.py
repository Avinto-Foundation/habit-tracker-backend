from django.contrib import admin

from .models import GitHubAccount, GitHubHabitLink


@admin.register(GitHubAccount)
class GitHubAccountAdmin(admin.ModelAdmin):
    list_display = ["login", "user", "connected_at", "last_synced_at", "last_sync_error"]
    search_fields = ["login", "user__email", "user__username"]
    list_select_related = ["user"]
    # The token is never shown, not even encrypted.
    exclude = ["access_token_encrypted"]
    readonly_fields = [
        "user",
        "github_id",
        "login",
        "connected_at",
        "last_synced_at",
        "last_sync_error",
    ]

    def has_add_permission(self, request):
        return False  # people connect GitHub themselves, in the app


@admin.register(GitHubHabitLink)
class GitHubHabitLinkAdmin(admin.ModelAdmin):
    list_display = ["habit", "owner", "repo", "created_at"]
    search_fields = ["habit__name", "habit__owner__email", "repo"]
    list_select_related = ["habit__owner"]
    readonly_fields = ["habit", "last_event_id", "created_at"]

    def has_add_permission(self, request):
        return False

    @admin.display(ordering="habit__owner__email")
    def owner(self, link: GitHubHabitLink):
        return link.habit.owner
