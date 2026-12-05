"""The activity feed: what gets recorded, and who may see it."""

from django.contrib.auth import get_user_model
from django.db.models import Q, QuerySet

from friends.services import friends_of
from habits.dates import local_date, user_today
from habits.models import CheckIn, Habit
from habits.streaks import is_weekly, streaks
from squads.models import Membership

from .models import MILESTONES, Activity

User = get_user_model()


def _current_streak(habit: Habit, done: set, today) -> int:
    start = local_date(habit.created_at, habit.owner)
    in_range = {day for day in done if start <= day <= today}
    return streaks(habit, in_range, start, today)[0]


def record_checkin(checkin: CheckIn) -> Activity:
    """Add a new check-in to the feed, with the streak it gives and any milestone.

    A milestone is only set when *this* check-in made the streak reach it (e.g. the
    7th day in a row), so a weekly habit's extra check-ins in an already-complete
    week, or a check-in that doesn't change the streak, never repeat it.
    """
    habit = checkin.habit
    owner = habit.owner
    today = user_today(owner)
    done = set(habit.checkins.values_list("date", flat=True))
    after = _current_streak(habit, done, today)
    before = _current_streak(habit, done - {checkin.date}, today)
    unit = Activity.StreakUnit.WEEKS if is_weekly(habit) else Activity.StreakUnit.DAYS
    milestone = after if after > before and after in MILESTONES[unit] else None

    return Activity.objects.create(
        actor=owner,
        kind=Activity.Kind.CHECKIN,
        habit=habit,
        checkin=checkin,
        date=checkin.date,
        streak=after,
        streak_unit=unit,
        milestone=milestone,
    )


def squad_mates_of(user) -> QuerySet:
    """Everyone in at least one squad with `user` (not `user` themselves)."""
    my_squads = Membership.objects.filter(user=user).values("squad")
    return User.objects.filter(squad_memberships__squad__in=my_squads).exclude(pk=user.pk)


def visible_activity() -> QuerySet:
    """Activity anyone allowed may see: shared (friends) habits that aren't archived."""
    return Activity.objects.filter(
        habit__visibility=Habit.Visibility.FRIENDS, habit__archived=False, actor__is_active=True
    ).select_related("actor", "habit")


def feed_for(user, squad=None) -> QuerySet:
    """Newest first: my own activity, my friends' and my squad mates'.

    With `squad`, only that squad's members (the caller checks I'm a member).
    The same rules as profiles: private and archived habits never show.
    """
    activity = visible_activity()
    if squad is not None:
        members = Membership.objects.filter(squad=squad).values("user")
        return activity.filter(actor__in=members)
    return activity.filter(
        Q(actor=user)
        | Q(actor__in=friends_of(user).values("pk"))
        | Q(actor__in=squad_mates_of(user).values("pk"))
    )
