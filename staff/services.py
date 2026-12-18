"""What moderators and admins do to accounts, and who may do it to whom.

The rules (see accounts.models.Role):

* Nobody changes their own account here (no locking yourself out).
* Moderators manage **members** only; changing a moderator or an admin needs an admin.
* Admins (and superusers) are never deactivated here: that's done in the Django admin.
* Only admins change roles.
"""

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db.models import Count, Q, Sum
from django.utils import timezone
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken

from accounts.models import Role
from challenges.models import Challenge
from habits.models import CheckIn
from pledges.models import Pledge
from squads.models import Squad

User = get_user_model()


class NotAllowed(Exception):
    """The action isn't allowed; the message says why."""


def check_can_manage(actor, target) -> None:
    """Raise NotAllowed unless `actor` may deactivate / reactivate `target`."""
    if target.pk == actor.pk:
        raise NotAllowed("You can't change your own account here.")
    if target.has_role(Role.ADMIN):
        raise NotAllowed("Admins can't be deactivated here.")
    if target.has_role(Role.MODERATOR) and not actor.has_role(Role.ADMIN):
        raise NotAllowed("Only admins can change moderators.")


def check_can_set_role(actor, target) -> None:
    if not actor.has_role(Role.ADMIN):
        raise NotAllowed("Only admins can change roles.")
    if target.pk == actor.pk:
        raise NotAllowed("You can't change your own role.")
    if target.is_superuser:
        raise NotAllowed("Superusers are always admins.")


def deactivate(user) -> None:
    """Switch the account off: they're logged out everywhere and can't log in, and
    they disappear from search, feeds, friends and squads. Nothing is deleted."""
    user.is_active = False
    user.save(update_fields=["is_active"])
    for token in OutstandingToken.objects.filter(user=user):
        BlacklistedToken.objects.get_or_create(token=token)


def reactivate(user) -> None:
    user.is_active = True
    user.save(update_fields=["is_active"])


def set_role(user, role: str) -> None:
    """Admins also get into the Django admin (`is_staff`); what they can open there
    still depends on their Django permissions, which a superuser gives."""
    user.role = role
    if not user.is_superuser:
        user.is_staff = role == Role.ADMIN
    user.save(update_fields=["role", "is_staff"])


def stats() -> dict:
    """Numbers for the admin overview."""
    now = timezone.now()
    week_ago = now - timedelta(days=7)
    today = timezone.localdate()
    users = User.objects.aggregate(
        total=Count("pk"),
        active=Count("pk", filter=Q(is_active=True)),
        active_last_7_days=Count("pk", filter=Q(is_active=True, last_login__gte=week_ago)),
        new_last_7_days=Count("pk", filter=Q(date_joined__gte=week_ago)),
        deactivated=Count("pk", filter=Q(is_active=False)),
    )
    pledges = {
        status: {"count": 0, "amount": 0} for status in Pledge.Status.values
    }
    for row in Pledge.objects.values("status").annotate(count=Count("pk"), amount=Sum("amount")):
        pledges[row["status"]] = {"count": row["count"], "amount": row["amount"] or 0}

    from reports.models import Report  # reports imports this module

    return {
        "users": users,
        "checkins": {
            "last_24_hours": CheckIn.objects.filter(created_at__gte=now - timedelta(days=1)).count(),
            "last_7_days": CheckIn.objects.filter(created_at__gte=week_ago).count(),
            "total": CheckIn.objects.count(),
        },
        "squads": Squad.objects.count(),
        "challenges": {
            # Started and not finished yet.
            "active": Challenge.objects.filter(
                start_date__lte=today, finished_at__isnull=True
            ).count(),
            "total": Challenge.objects.count(),
        },
        "open_reports": Report.objects.filter(status=Report.Status.OPEN).count(),
        "pledges": pledges,
    }
