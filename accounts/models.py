import uuid
from zoneinfo import available_timezones

from django.contrib.auth.models import AbstractUser
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone


def validate_timezone(value: str) -> None:
    """Reject anything that isn't a real time zone name, e.g. 'Asia/Kathmandu'."""
    if value not in available_timezones():
        raise ValidationError(f"'{value}' is not a valid time zone.")


def avatar_upload_path(user: "User", filename: str) -> str:
    """Where a profile photo is saved: media/avatars/<user id>/<random name>.webp.

    A new random name for every upload means browsers never show an old cached
    photo, and nobody can guess another user's photo address.
    """
    return f"avatars/{user.pk}/{uuid.uuid4().hex}.webp"


# Words used in URLs like /api/users/<username>/, so nobody can take them as a username.
RESERVED_USERNAMES = frozenset({"search", "me", "admin", "api"})


class Role(models.TextChoices):
    """What someone may do in the app's admin area (squad owners are a per-squad role).

    * member: a normal user (everyone, by default).
    * moderator: also handles reports and can deactivate / reactivate members.
    * admin: everything a moderator can do, plus changing roles and the app's stats.
    """

    MEMBER = "member", "Member"
    MODERATOR = "moderator", "Moderator"
    ADMIN = "admin", "Admin"


# Each role can do everything the roles before it can.
ROLE_ORDER = [Role.MEMBER, Role.MODERATOR, Role.ADMIN]


class User(AbstractUser):
    """App user. People log in with their email; the username is their public @handle."""

    # Replace Django's first_name / last_name with a single "Full name" field.
    first_name = None
    last_name = None
    full_name = models.CharField("full name", max_length=150)

    email = models.EmailField("email address", unique=True)
    timezone = models.CharField(
        max_length=64,
        default="UTC",
        validators=[validate_timezone],
        help_text="Time zone name, e.g. Asia/Kathmandu. Used to work out daily streaks.",
    )
    bio = models.CharField(
        max_length=160, blank=True, help_text="A short line about yourself, shown on your profile."
    )
    avatar = models.ImageField(
        "profile photo",
        upload_to=avatar_upload_path,
        blank=True,
        help_text="Saved as a 512 px WebP image (see accounts/avatars.py).",
    )

    role = models.CharField(
        max_length=10,
        choices=Role.choices,
        default=Role.MEMBER,
        help_text="Access to the app's admin area. Superusers always count as admins.",
    )
    premium_until = models.DateTimeField(
        null=True,
        blank=True,
        help_text="Premium (paid with eSewa, test mode) lasts until this moment. Empty = free.",
    )

    # Log in with email instead of username.
    USERNAME_FIELD = "email"
    # Extra fields `createsuperuser` asks for (email and password are asked anyway).
    REQUIRED_FIELDS = ["username", "full_name"]

    def __str__(self) -> str:
        return self.email

    def get_full_name(self) -> str:
        return self.full_name

    @property
    def effective_role(self) -> str:
        """The role that counts: superusers are always admins."""
        return Role.ADMIN if self.is_superuser else self.role

    @property
    def is_premium(self) -> bool:
        """Premium right now (it ends by itself when `premium_until` has passed)."""
        return self.premium_until is not None and self.premium_until > timezone.now()

    def has_role(self, role: str) -> bool:
        """At least `role`, e.g. `has_role(Role.MODERATOR)` is true for admins too."""
        return ROLE_ORDER.index(self.effective_role) >= ROLE_ORDER.index(role)

    def get_short_name(self) -> str:
        return self.full_name.split(" ")[0] if self.full_name else self.username
