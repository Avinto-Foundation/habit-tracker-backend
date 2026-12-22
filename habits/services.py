"""Checking in, undoing it and counting taps, with everything that follows.

A check-in means "done for the day". Habits with a daily goal above 1 (8 glasses
of water) count taps in DayCount first; the check-in is made when the count
reaches the goal and removed when it goes back below. So streaks, challenges,
badges, the feed and reminders only ever look at check-ins, and work the same
for every habit.
"""

from datetime import date

from django.db import transaction

from badges import services as badges
from challenges.services import progress_changed
from feed.services import record_checkin
from live import events as live

from .models import MAX_COUNT, CheckIn, DayCount, Habit
from .streaks import count_on


def after_checkin(checkin: CheckIn, request=None) -> None:
    """A new check-in: tell friends, challenges and badges."""
    # Friends and squad mates see it in their feed (and live, if it's open).
    live.feed_created(record_checkin(checkin), request)
    # Squads see the challenge leaderboard move (if it counts for one).
    progress_changed(checkin.habit_id, checkin.date)
    # Maybe a new badge (first check-in, a streak...).
    badges.checked_in(checkin, request)


def undo_checkin(checkin: CheckIn) -> None:
    """Remove a check-in (and that day's taps) and everything that showed it."""
    activity = getattr(checkin, "activity", None)
    if activity is not None:
        live.feed_deleted(activity)
    habit_id, day = checkin.habit_id, checkin.date
    DayCount.objects.filter(habit_id=habit_id, date=day).delete()
    checkin.delete()
    progress_changed(habit_id, day)


def change_count(habit: Habit, day: date, change: int, request=None) -> dict:
    """Add one (`change` = 1) or take one away (-1) for `day`, which the caller has
    checked is allowed. Reaching the goal checks the day in; dropping below it
    undoes the check-in. Returns the day's state (see `day_state`)."""
    with transaction.atomic():
        row, _ = DayCount.objects.select_for_update().get_or_create(habit=habit, date=day)
        checkin = CheckIn.objects.filter(habit=habit, date=day).first()
        count = count_on(habit, day, row.count, checkin is not None)
        count = min(max(count + change, 0), MAX_COUNT)

        if count >= habit.daily_goal and checkin is None:
            checkin = CheckIn.objects.create(habit=habit, date=day)
            after_checkin(checkin, request)
        elif count < habit.daily_goal and checkin is not None:
            undo_checkin(checkin)  # also removes the row
            checkin = None

        if count:
            DayCount.objects.update_or_create(habit=habit, date=day, defaults={"count": count})
        else:
            DayCount.objects.filter(habit=habit, date=day).delete()
    return day_state(habit, day, count, checkin)


def day_state(habit: Habit, day: date, count: int, checkin: CheckIn | None) -> dict:
    return {
        "date": day,
        "count": count,
        "daily_goal": habit.daily_goal,
        "unit": habit.unit,
        "done": checkin is not None,
        "checkin": checkin,
    }
