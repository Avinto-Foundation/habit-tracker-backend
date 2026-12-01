from django.conf import settings
from django.db import models

from habits.models import validate_icon

MAX_MEMBERS = 10
DEFAULT_SQUAD_ICON = "👥"


class Squad(models.Model):
    """A private group of people who keep each other going (2 to 10 members).

    The creator is the `owner`; they are also a member (a `Membership` row), like
    everyone else. Only members can see a squad. When the owner leaves, the member
    who has been in it longest becomes the owner; when the last member leaves, the
    squad is deleted (see services.leave).
    """

    name = models.CharField(max_length=40)
    icon = models.CharField(max_length=16, default=DEFAULT_SQUAD_ICON, validators=[validate_icon])
    description = models.CharField(max_length=160, blank=True)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="squads_owned"
    )
    members = models.ManyToManyField(
        settings.AUTH_USER_MODEL, through="Membership", related_name="squads"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name", "id"]

    def __str__(self) -> str:
        return f"{self.icon} {self.name}"


class Membership(models.Model):
    """`user` is in `squad` (since `joined_at`). Once per person per squad."""

    squad = models.ForeignKey(Squad, on_delete=models.CASCADE, related_name="memberships")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="squad_memberships"
    )
    joined_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["joined_at", "id"]
        constraints = [
            models.UniqueConstraint(fields=["squad", "user"], name="one_membership_per_squad"),
        ]

    def __str__(self) -> str:
        return f"{self.user.username} in {self.squad.name}"


class SquadInvite(models.Model):
    """The owner asked `to_user` to join `squad`; waiting for a yes or no.

    Accepting makes a Membership and deletes the invite; declining or cancelling
    just deletes it (nobody is told). At most one invite per person per squad.
    """

    squad = models.ForeignKey(Squad, on_delete=models.CASCADE, related_name="invites")
    from_user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="squad_invites_sent"
    )
    to_user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="squad_invites"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["squad", "to_user"], name="one_invite_per_squad"),
        ]

    def __str__(self) -> str:
        return f"{self.to_user.username} invited to {self.squad.name}"
