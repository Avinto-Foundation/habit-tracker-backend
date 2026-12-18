"""Who may use the app's admin area (see accounts.models.Role)."""

from rest_framework.permissions import BasePermission

from .models import Role


class IsModerator(BasePermission):
    """Moderators and admins."""

    message = "Only moderators and admins can do this."

    def has_permission(self, request, view) -> bool:
        user = request.user
        return bool(user and user.is_authenticated and user.has_role(Role.MODERATOR))


class IsAdmin(BasePermission):
    """Admins only."""

    message = "Only admins can do this."

    def has_permission(self, request, view) -> bool:
        user = request.user
        return bool(user and user.is_authenticated and user.has_role(Role.ADMIN))
