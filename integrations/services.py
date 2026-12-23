"""Connecting GitHub, linking habits to it, and turning pushes into check-ins.

How a sync works, for one person:

1. Habits linked to **one repository** read that repository's commits by the
   person (made since yesterday). GitHub lists a commit as soon as it's pushed, so
   "push, then Sync now" ticks the habit off straight away.
2. Habits linked to **any repository** read the person's recent pushes from
   GitHub's activity list (the only list across all repositories; GitHub can take
   from seconds to hours to add a push to it).
3. A commit or push on **today or yesterday** (in the person's time zone, the same
   rule as ticking a habit off by hand) checks the habit in for that day, unless
   it's already done. It shows in the feed and counts for challenges like any
   check-in.
4. Remember the newest commit / push seen (`last_commit_at` / `last_event_id`), so
   each is used only once: undoing an automatic check-in sticks.

Public repositories only: we ask GitHub for no permissions.

Runs every 15 minutes (`manage.py sync_github`) and when the person taps "Sync now".
"""

from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.db import IntegrityError, transaction
from django.utils import timezone

from habits import services as checkins
from habits.dates import local_date, user_today
from habits.models import CheckIn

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
        link.last_commit_at = None
        link.save(update_fields=["repo", "last_event_id", "last_commit_at"])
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
    """Check `habit` in for `day` because of `push` (a push or a commit, with its
    `repo`); False if it was already done."""
    with transaction.atomic():
        checkin, created = CheckIn.objects.get_or_create(
            habit=habit,
            date=day,
            defaults={"note": f"Pushed to {push['repo']}", "source": CheckIn.Source.GITHUB},
        )
        if created:
            checkins.after_checkin(checkin, request)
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
            created, error = _sync_links(account, token, links, request)
        except github.GitHubError as problem:
            error = str(problem)

    account.last_synced_at = timezone.now()
    account.last_sync_error = error[:200]
    account.save(update_fields=["last_synced_at", "last_sync_error"])
    return created


def _sync_links(account, token, links, request=None) -> tuple[int, str]:
    """Check habits in from GitHub: commits for links to one repository, pushes for
    links to any. Returns (check-ins made, a problem to show or ""). A repository
    that can't be read is reported but doesn't stop the others; losing access or
    GitHub being down (GitHubError) stops the whole sync."""
    user = account.user
    created = 0
    problems = []

    any_repo = [link for link in links if not link.repo]
    if any_repo:
        created += _apply_pushes(user, any_repo, _fetch_pushes(account, token), request)

    since = _start_of_yesterday(user)
    for link in (link for link in links if link.repo):
        try:
            commits = github.recent_commits(link.repo, account.login, since, token)
        except github.NotFound:
            problems.append(f"Couldn't read {link.repo}: it must be a public repository.")
            continue
        created += _apply_commits(user, link, commits, request)
    return created, " ".join(problems)


def _start_of_yesterday(user) -> datetime:
    """Midnight at the start of yesterday, in the user's time zone."""
    yesterday = user_today(user) - timedelta(days=1)
    return datetime.combine(yesterday, time.min, tzinfo=ZoneInfo(user.timezone))


def _apply_commits(user, link, commits, request=None) -> int:
    """Check `link`'s habit in from commits it hasn't seen yet (oldest first)."""
    today = user_today(user)
    days = {today, today - timedelta(days=1)}  # the same rule as checking in by hand
    started = link.habit.created_on()
    newest = link.last_commit_at
    created = 0
    for commit in commits:
        moment = _parse_time(commit["created_at"])
        if moment is None or (link.last_commit_at and moment <= link.last_commit_at):
            continue
        newest = max(newest, moment) if newest else moment
        day = local_date(moment, user)
        if day in days and day >= started:
            created += _check_in(link.habit, day, commit, request)
    if newest != link.last_commit_at:
        link.last_commit_at = newest
        link.save(update_fields=["last_commit_at"])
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
