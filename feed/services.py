"""The activity feed: what gets recorded, and who may see it."""

from collections import defaultdict

from django.contrib.auth import get_user_model
from django.db.models import Count, Q, QuerySet

from friends.services import are_friends, friends_of
from habits.dates import local_date, user_today
from habits.models import CheckIn, Habit
from habits.streaks import is_due_today, is_weekly, streaks
from squads.models import Membership
from squads.services import are_squad_mates

from .models import MILESTONES, Activity, Nudge, Reaction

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


# --- Reactions ------------------------------------------------------------------------


def reactions_for(activity_ids, user) -> tuple[dict, dict]:
    """For a page of feed items: ({id: {emoji: count}}, {id: my emoji}).

    Two queries for the whole page, however many items.
    """
    counts = defaultdict(dict)
    for row in (
        Reaction.objects.filter(activity_id__in=activity_ids)
        .values("activity_id", "emoji")
        .annotate(total=Count("id"))
    ):
        counts[row["activity_id"]][row["emoji"]] = row["total"]
    mine = dict(
        Reaction.objects.filter(activity_id__in=activity_ids, user=user).values_list(
            "activity_id", "emoji"
        )
    )
    return counts, mine


# --- Nudges -------------------------------------------------------------------------


def unfinished_today(owner, habits) -> bool:
    """Does `owner` still have a habit due today that isn't done (their time zone)?

    `habits` should be their **shared** habits (private ones never count), with
    `checkins` prefetched, so this runs no queries.
    """
    today = user_today(owner)
    for habit in habits:
        start = local_date(habit.created_at, owner)
        if start > today:
            continue
        done = {c.date for c in habit.checkins.all() if start <= c.date <= today}
        if today not in done and is_due_today(habit, done, start, today):
            return True
    return False


def shared_active_habits(owner) -> QuerySet:
    """`owner`'s habits that friends and squad mates may see, with check-ins."""
    return Habit.objects.filter(
        owner=owner, archived=False, visibility=Habit.Visibility.FRIENDS
    ).prefetch_related("checkins")


def may_nudge(sender, receiver) -> bool:
    """Only friends and squad mates can nudge each other (never yourself)."""
    if sender.pk == receiver.pk:
        return False
    return are_friends(sender, receiver) or are_squad_mates(sender, receiver)


def nudged_today(sender, receivers) -> set[int]:
    """Ids of `receivers` that `sender` has already nudged today (each one's own day).

    One query for the whole list.
    """
    days = {user.pk: user_today(user) for user in receivers}
    if not days:
        return set()
    sent = Nudge.objects.filter(
        sender=sender, receiver_id__in=days, day__gte=min(days.values())
    ).values_list("receiver_id", "day")
    return {receiver_id for receiver_id, day in sent if days.get(receiver_id) == day}


def nudge_info(sender, receiver, habits, allowed: bool, already: bool) -> dict:
    """`{"nudged_today", "can_nudge"}` for the app's Nudge button."""
    can = (
        allowed
        and sender.pk != receiver.pk
        and not already
        and unfinished_today(receiver, habits)
    )
    return {"nudged_today": already, "can_nudge": can}
