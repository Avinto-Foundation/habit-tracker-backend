"""Challenge rules in one place: status, joining, progress, results.

Dates are each person's own calendar days (their profile time zone), like streaks:
- status: "upcoming" before the start day, "active" from the start to the last day,
  "finished" after it (for the person looking);
- joining: until the end of the start day; leaving and cancelling: before it;
- results: decided once a person's "yesterday" is past the last day, because a
  missed day can still be ticked off the day after (like any check-in).
"""

from datetime import date, timedelta

from django.db import transaction
from django.db.models import Count
from django.utils import timezone

from badges import services as badges
from habits.dates import user_today
from habits.models import CheckIn
from live import events as live
from notifications import services as notifications
from pledges import services as pledges
from squads.models import Membership

from .models import Challenge, Participant

UPCOMING = "upcoming"
ACTIVE = "active"
FINISHED = "finished"


def status_for(challenge: Challenge, today: date) -> str:
    if today < challenge.start_date:
        return UPCOMING
    if today <= challenge.end_date:
        return ACTIVE
    return FINISHED


def can_join(challenge: Challenge, today: date) -> bool:
    return today <= challenge.start_date


def can_leave(challenge: Challenge, today: date) -> bool:
    return today < challenge.start_date


def is_open(challenge: Challenge, today: date) -> bool:
    return status_for(challenge, today) != FINISHED


# --- Progress ---------------------------------------------------------------------


def progress_for(challenge: Challenge, participants) -> dict[int, int]:
    """{participant id: days done} for one challenge, in one query.

    A decided result is fixed; everyone else's is counted from their check-ins.
    """
    counted = [p for p in participants if p.days_done is None and p.habit_id]
    rows = (
        CheckIn.objects.filter(
            habit_id__in=[p.habit_id for p in counted],
            date__gte=challenge.start_date,
            date__lte=challenge.end_date,
        )
        .values("habit_id")
        .annotate(n=Count("id"))
    )
    per_habit = {row["habit_id"]: row["n"] for row in rows}
    return {
        p.pk: p.days_done if p.days_done is not None else per_habit.get(p.habit_id, 0)
        for p in participants
    }


def days_done(participant: Participant) -> int:
    return progress_for(participant.challenge, [participant])[participant.pk]


def squad_member_ids(challenge: Challenge) -> set[int]:
    return set(
        Membership.objects.filter(squad_id=challenge.squad_id).values_list("user_id", flat=True)
    )


def progress_changed(habit_id: int, day: date) -> None:
    """A check-in on `habit_id` for `day` was added or undone: tell the squads of the
    challenges it counts for (live), once the change is saved."""
    entries = Participant.objects.filter(
        habit_id=habit_id, completed__isnull=True, challenge__start_date__lte=day
    ).select_related("challenge", "user")
    for entry in entries:
        if day <= entry.challenge.end_date:
            live.challenge_progress(entry)


# --- Changes ----------------------------------------------------------------------


@transaction.atomic
def create(squad, creator, habit=None, request=None, **fields) -> Challenge:
    """Make the challenge (the creator joins if they picked a habit) and tell the
    other members."""
    challenge = Challenge.objects.create(squad=squad, created_by=creator, **fields)
    if habit is not None:
        Participant.objects.create(challenge=challenge, user=creator, habit=habit)
    for membership in squad.memberships.select_related("user").exclude(user=creator):
        notifications.challenge_created(challenge, membership.user, request)
    return challenge


def drop_upcoming(squad, user) -> None:
    """Someone left (or was removed from) a squad: take them out of its challenges
    that haven't started yet. Started ones keep them, so results stay true."""
    today = user_today(user)
    Participant.objects.filter(
        challenge__squad=squad, user=user, challenge__start_date__gt=today
    ).delete()


# --- Results ----------------------------------------------------------------------


def result_due(participant: Participant) -> bool:
    """Is the last day over for this person, including the day after it (when the
    last day can still be ticked off)?"""
    return user_today(participant.user) > participant.challenge.end_date + timedelta(days=1)


def decide_results(now=None) -> int:
    """Decide every result that's due: completed or not, with the days done (then
    fixed), and tell the person. Returns how many were decided."""
    now = now or timezone.now()
    decided = 0
    waiting = (
        Participant.objects.filter(completed__isnull=True, challenge__start_date__lt=now.date())
        .select_related("challenge", "user")
        .order_by("challenge_id", "id")
    )
    for participant in waiting:
        if not result_due(participant):
            continue
        with transaction.atomic():
            participant.days_done = days_done(participant)
            participant.completed = participant.days_done >= participant.challenge.goal_days
            participant.decided_at = now
            participant.save(update_fields=["days_done", "completed", "decided_at"])
            pledges.settle_result(participant)
            notifications.challenge_ended(participant)
            badges.challenge_decided(participant)
        decided += 1

    # A challenge is finished once every result is decided (with nobody in it: once
    # its last day is over everywhere in the world).
    for challenge in Challenge.objects.filter(finished_at__isnull=True):
        if challenge.participants.filter(completed__isnull=True).exists():
            continue
        over_everywhere = now.date() > challenge.end_date + timedelta(days=2)
        if challenge.participants.exists() or over_everywhere:
            challenge.finished_at = now
            challenge.save(update_fields=["finished_at"])
    return decided
