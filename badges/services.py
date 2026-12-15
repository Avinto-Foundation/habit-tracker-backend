"""Points, levels and earning badges.

**Points** are worked out from what's saved, every time they're shown, so they're
never out of step: 10 per check-in and 50 per completed challenge. Undoing a
check-in takes its 10 points away again.

**Badges** are checked right after the thing that can earn them (a check-in, a new
friend, joining a squad, a reaction, a challenge result) and saved once earned. The
person gets a notification (bell, live and push). `check_everything` looks at a
person's whole history, for people who were using the app before badges existed.
"""

from django.db import IntegrityError, transaction

from challenges.models import Participant
from feed.models import Reaction
from friends.services import friends_of
from habits.dates import local_date, user_today
from habits.models import CheckIn, Habit
from habits.streaks import is_weekly, streaks
from notifications import services as notifications

from . import catalog
from .models import UserBadge

# --- Points and levels --------------------------------------------------------------


def points_of(user) -> int:
    checkins = CheckIn.objects.filter(habit__owner=user).count()
    challenges = Participant.objects.filter(user=user, completed=True).count()
    return checkins * catalog.POINTS_PER_CHECKIN + challenges * catalog.POINTS_PER_CHALLENGE


def progress_of(user) -> dict:
    """{points, level, level_points, next_level_points}"""
    return catalog.level_info(points_of(user))


def earned(user) -> dict[str, UserBadge]:
    """The user's badges, by key."""
    return {entry.badge: entry for entry in UserBadge.objects.filter(user=user)}


# --- Earning ----------------------------------------------------------------------------


def award(user, key: str, request=None, notify: bool = True) -> UserBadge | None:
    """Give `user` the badge `key` if they don't have it yet (then tell them).
    Returns the new badge, or None if they already had it."""
    try:
        with transaction.atomic():
            entry, created = UserBadge.objects.get_or_create(user=user, badge=key)
    except IntegrityError:  # earned twice at the same moment: the other one won
        return None
    if not created:
        return None
    if notify:
        notifications.badge_earned(entry, request)
    return entry


def _streak_badges(habit: Habit) -> list[str]:
    """The streak badges this habit's longest streak has reached."""
    owner = habit.owner
    start = local_date(habit.created_at, owner)
    today = user_today(owner)
    done = {day for day in habit.checkins.values_list("date", flat=True) if start <= day <= today}
    longest = streaks(habit, done, start, today)[1]
    if is_weekly(habit):
        return [catalog.WEEK_WARRIOR] if longest >= catalog.WEEK_WARRIOR_WEEKS else []
    reached = [
        (catalog.ON_FIRE_DAYS, catalog.ON_FIRE),
        (catalog.UNSTOPPABLE_DAYS, catalog.UNSTOPPABLE),
        (catalog.CENTURY_DAYS, catalog.CENTURY),
    ]
    return [key for days, key in reached if longest >= days]


def checked_in(checkin: CheckIn, request=None, notify: bool = True) -> list[UserBadge]:
    """A new check-in (by hand or from GitHub): first step, habit builder, coder and
    the streak badges."""
    habit = checkin.habit
    owner = habit.owner
    keys = [catalog.FIRST_STEP]
    if CheckIn.objects.filter(habit__owner=owner).count() >= catalog.HABIT_BUILDER_CHECKINS:
        keys.append(catalog.HABIT_BUILDER)
    if checkin.source == CheckIn.Source.GITHUB:
        keys.append(catalog.CODER)
    keys += _streak_badges(habit)
    return _award_all(owner, keys, request, notify)


def made_friends(friendship, request=None) -> None:
    """Two people are friends now: both may earn "Friendly"."""
    award(friendship.from_user, catalog.FRIENDLY, request)
    award(friendship.to_user, catalog.FRIENDLY, request)


def joined_squad(user, request=None) -> None:
    award(user, catalog.SQUAD_UP, request)


def reacted(user, request=None) -> None:
    if Reaction.objects.filter(user=user).count() >= catalog.CHEERLEADER_REACTIONS:
        award(user, catalog.CHEERLEADER, request)


def challenge_decided(participant) -> None:
    if participant.completed:
        award(participant.user, catalog.CHALLENGER)


def _award_all(user, keys, request=None, notify=True) -> list[UserBadge]:
    have = set(UserBadge.objects.filter(user=user).values_list("badge", flat=True))
    new = []
    for key in keys:
        if key not in have and (entry := award(user, key, request, notify)):
            new.append(entry)
    return new


def check_everything(user, notify: bool = False) -> list[UserBadge]:
    """Every badge `user`'s history has earned (for people who used the app before
    badges existed). Quiet by default: no notification for each old badge."""
    keys = []
    checkins = CheckIn.objects.filter(habit__owner=user)
    if checkins.exists():
        keys.append(catalog.FIRST_STEP)
    if checkins.count() >= catalog.HABIT_BUILDER_CHECKINS:
        keys.append(catalog.HABIT_BUILDER)
    if checkins.filter(source=CheckIn.Source.GITHUB).exists():
        keys.append(catalog.CODER)
    for habit in Habit.objects.filter(owner=user).select_related("owner"):
        keys += _streak_badges(habit)

    if friends_of(user).exists():
        keys.append(catalog.FRIENDLY)
    if user.squad_memberships.exists():
        keys.append(catalog.SQUAD_UP)
    if Reaction.objects.filter(user=user).count() >= catalog.CHEERLEADER_REACTIONS:
        keys.append(catalog.CHEERLEADER)
    if Participant.objects.filter(user=user, completed=True).exists():
        keys.append(catalog.CHALLENGER)
    return _award_all(user, list(dict.fromkeys(keys)), notify=notify)
