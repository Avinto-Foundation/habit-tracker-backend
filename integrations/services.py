"""Connecting GitHub, linking habits to it, and turning pushes into check-ins.

How a sync works, for one person:

1. Ask GitHub for their recent pushes (public ones only).
2. For each habit linked to GitHub, look at the pushes it hasn't seen yet (newer
   than its `last_event_id`), to any repository or only to its own `repo`.
3. A push on **today or yesterday** (in the person's time zone, the same rule as
   ticking a habit off by hand) checks the habit in for that day, unless it's
   already done. It shows in the feed and counts for challenges like any check-in.
4. Remember the newest push seen, so every push is used only once: undoing an
   automatic check-in sticks.

Runs every 15 minutes (`manage.py sync_github`) and when the person taps "Sync now".
"""

from datetime import datetime, timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone

from badges import services as badges
from challenges.services import progress_changed
from feed.services import record_checkin
from habits.dates import local_date, user_today
from habits.models import CheckIn
from live import events as live

from . import github
from .models import GitHubAccount, GitHubHabitLink


class AlreadyConnected(Exception):
    """That GitHub account belongs to another HabitSquad user."""


# --- Connecting -----------------------------------------------------------------------


def connect(user, token: str) -> GitHubAccount:
    """Save `token` as the user's GitHub connection (replacing an older one).

    Raises AlreadyConnected if someone else already connected that GitHub account,
    and github.GitHubError if GitHub can't be asked who the token belongs to.
    """
    profile = github.get_user(token)
    taken = (
        GitHubAccount.objects.filter(github_id=profile["id"]).exclude(user=user).exists()
    )
    if taken:
        raise AlreadyConnected
    try:
        with transaction.atomic():
            account, _ = GitHubAccount.objects.select_for_update().get_or_create(
                user=user,
                defaults={"github_id": profile["id"], "login": profile["login"]},
            )
            account.github_id = profile["id"]
            account.login = profile["login"]
            account.access_token = token
            account.last_sync_error = ""
            account.save()
    except IntegrityError as error:  # someone else connected it at the same moment
        raise AlreadyConnected from error
    return account


def disconnect(account: GitHubAccount) -> None:
    """Forget the connection and unlink the user's habits (their check-ins stay)."""
    token = account.access_token
    with transaction.atomic():
        GitHubHabitLink.objects.filter(habit__owner=account.user).delete()
        account.delete()
    if token:
        github.revoke(token)


# --- Linking habits -------------------------------------------------------------------


def link_habit(habit, repo: str) -> GitHubHabitLink:
    """Check `habit` in from GitHub pushes (to `repo`, or to any repository if empty).

    Changing the repository starts afresh: recent pushes to the new one count too.
    """
    link, created = GitHubHabitLink.objects.get_or_create(habit=habit, defaults={"repo": repo})
    if not created and link.repo.lower() != repo.lower():
        link.repo = repo
        link.last_event_id = None
        link.save(update_fields=["repo", "last_event_id"])
    elif not created and link.repo != repo:  # only the capitals changed
        link.repo = repo
        link.save(update_fields=["repo"])
    return link


# --- Syncing --------------------------------------------------------------------------


def _parse_time(value: str) -> datetime | None:
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else None


def _check_in(habit, day, push, request=None) -> bool:
    """Check `habit` in for `day` because of `push`; False if it was already done."""
    with transaction.atomic():
        checkin, created = CheckIn.objects.get_or_create(
            habit=habit,
            date=day,
            defaults={"note": f"Pushed to {push['repo']}", "source": CheckIn.Source.GITHUB},
        )
        if created:
            live.feed_created(record_checkin(checkin), request)
            progress_changed(habit.pk, day)
            badges.checked_in(checkin, request)
    return created


def _fetch_pushes(account: GitHubAccount, token: str) -> list[dict]:
    """The account's recent pushes. If GitHub doesn't know the saved username any more
    (it was changed on GitHub), look the new one up and try again."""
    try:
        return github.recent_pushes(account.login, token)
    except github.NotFound:
        account.login = github.get_user(token)["login"]
        account.save(update_fields=["login"])
        return github.recent_pushes(account.login, token)


def sync_account(account: GitHubAccount, request=None) -> int:
    """Turn the account's new pushes into check-ins. Returns how many were made.

    Problems with GitHub are saved in `last_sync_error` (and shown in the app)
    instead of being raised.
    """
    user = account.user
    links = list(
        GitHubHabitLink.objects.filter(habit__owner=user, habit__archived=False)
        .select_related("habit__owner")
        .order_by("pk")
    )
    created = 0
    error = ""
    if links:
        token = account.access_token
        try:
            if token is None:
                raise github.TokenRevoked("Please connect GitHub again.")
            pushes = _fetch_pushes(account, token)
        except github.GitHubError as problem:
            error = str(problem)[:200]
        else:
            created = _apply_pushes(user, links, pushes, request)

    account.last_synced_at = timezone.now()
    account.last_sync_error = error
    account.save(update_fields=["last_synced_at", "last_sync_error"])
    return created


def _apply_pushes(user, links, pushes, request=None) -> int:
    today = user_today(user)
    days = {today, today - timedelta(days=1)}  # the same rule as checking in by hand
    created = 0
    for link in links:
        habit = link.habit
        started = habit.created_on()
        newest = link.last_event_id
        for push in pushes:  # oldest first
            if link.last_event_id is not None and push["id"] <= link.last_event_id:
                continue
            if link.repo and push["repo"].lower() != link.repo.lower():
                continue
            newest = max(newest or 0, push["id"])
            moment = _parse_time(push["created_at"])
            if moment is None:
                continue
            day = local_date(moment, user)
            if day in days and day >= started:
                created += _check_in(habit, day, push, request)
        if newest != link.last_event_id:
            link.last_event_id = newest
            link.save(update_fields=["last_event_id"])
    return created


def sync_all() -> tuple[int, int]:
    """Sync everyone who has at least one habit linked to GitHub.
    Returns (accounts synced, check-ins made)."""
    accounts = (
        GitHubAccount.objects.filter(
            user__habits__github_link__isnull=False, user__habits__archived=False
        )
        .select_related("user")
        .distinct()
    )
    synced = made = 0
    for account in accounts:
        made += sync_account(account)
        synced += 1
    return synced, made
