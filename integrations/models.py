from django.conf import settings
from django.core.validators import RegexValidator
from django.db import models

from habits.models import Habit

from . import crypto

validate_repo = RegexValidator(
    regex=r"^[A-Za-z0-9-]+/[A-Za-z0-9._-]+$",
    message='Use the repository\'s full name, like "octocat/hello-world".',
)


class GitHubAccount(models.Model):
    """A user's connected GitHub account (one per user, and one user per account)."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="github"
    )
    github_id = models.BigIntegerField(unique=True, help_text="GitHub's own id for the account.")
    login = models.CharField(max_length=39, help_text="The GitHub username.")
    access_token_encrypted = models.TextField(help_text="Encrypted, see integrations/crypto.py.")
    connected_at = models.DateTimeField(auto_now_add=True)
    last_synced_at = models.DateTimeField(null=True, blank=True)
    last_sync_error = models.CharField(max_length=200, blank=True)

    def __str__(self) -> str:
        return f"{self.login} ({self.user})"

    @property
    def access_token(self) -> str | None:
        return crypto.decrypt(self.access_token_encrypted)

    @access_token.setter
    def access_token(self, token: str) -> None:
        self.access_token_encrypted = crypto.encrypt(token)


class GitHubHabitLink(models.Model):
    """"Check this habit in when I push to GitHub" (to any repo, or just `repo`)."""

    habit = models.OneToOneField(Habit, on_delete=models.CASCADE, related_name="github_link")
    repo = models.CharField(
        max_length=140,
        blank=True,
        validators=[validate_repo],
        help_text='Only pushes to this repository count, e.g. "octocat/hello-world". '
        "Empty: a push to any repository counts.",
    )
    last_event_id = models.BigIntegerField(
        null=True,
        blank=True,
        help_text="The newest GitHub event already looked at (links to any repository). "
        "Every event is used once, so an auto check-in that was undone doesn't come back.",
    )
    last_commit_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="When the newest commit already looked at was made (links to one "
        "repository). Every commit is used once, like events.",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return f"{self.habit} <- {self.repo or 'any repository'}"
