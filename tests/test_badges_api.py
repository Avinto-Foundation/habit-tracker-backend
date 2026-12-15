"""Points, levels and badges: how they're worked out, when badges are earned (and
told about), who sees them on profiles, and giving old users their badges."""

from datetime import date, datetime, timedelta, timezone as dt_timezone
from io import StringIO

import pytest
from django.contrib.admin.sites import site
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from badges import catalog
from badges.models import UserBadge
from challenges.models import Challenge, Participant
from challenges.services import decide_results
from feed.models import Activity
from friends.models import Friendship
from habits.models import CheckIn, Habit
from integrations import services as github_sync
from notifications.models import Notification
from squads.models import Membership, Squad, SquadInvite

User = get_user_model()
BADGES = reverse("my-badges")

# Friday 20 Nov 2026, 07:45 in Kathmandu.
NOW = datetime(2026, 11, 20, 2, 0, tzinfo=dt_timezone.utc)
TODAY = date(2026, 11, 20)
LONG_AGO = datetime(2026, 6, 1, 6, 0, tzinfo=dt_timezone.utc)


def set_now(monkeypatch, moment):
    monkeypatch.setattr(timezone, "now", lambda: moment)


@pytest.fixture(autouse=True)
def frozen_clock(monkeypatch):
    set_now(monkeypatch, NOW)


def make_user(username):
    return User.objects.create_user(
        email=f"{username}@example.com",
        username=username,
        full_name=username.title(),
        password="x-Strong-pass-1",
        timezone="Asia/Kathmandu",
    )


def client_for(user):
    client = APIClient()
    client.force_authenticate(user)
    return client


@pytest.fixture
def sam(db):
    return make_user("sam")


@pytest.fixture
def aarav(db):
    return make_user("aarav")


def make_habit(owner, name="Read", **fields):
    habit = Habit.objects.create(owner=owner, name=name, **fields)
    Habit.objects.filter(pk=habit.pk).update(created_at=LONG_AGO)
    habit.refresh_from_db()
    return habit


def past_checkins(habit, days):
    """Check-ins on the `days` days before today (saved directly, no badges)."""
    for back in range(1, days + 1):
        CheckIn.objects.create(habit=habit, date=TODAY - timedelta(days=back))


def check_in(user, habit):
    return client_for(user).post(reverse("habit-checkins", args=[habit.pk]), {}, format="json")


def badge_keys(user):
    return set(UserBadge.objects.filter(user=user).values_list("badge", flat=True))


def badge_notifications(user):
    return Notification.objects.filter(recipient=user, kind=Notification.Kind.BADGE_EARNED)


def make_friends(a, b):
    return Friendship.objects.create(
        from_user=a, to_user=b, status=Friendship.Status.ACCEPTED, accepted_at=NOW
    )


# --- Levels -------------------------------------------------------------------------


@pytest.mark.parametrize(
    "points, level, start, next_at",
    [
        (0, 1, 0, 100),
        (99, 1, 0, 100),
        (100, 2, 100, 250),
        (320, 3, 250, 500),
        (9999, 9, 7500, 10000),
        (10000, 10, 10000, None),
        (50000, 10, 10000, None),
    ],
)
def test_levels(points, level, start, next_at):
    assert catalog.level_info(points) == {
        "points": points,
        "level": level,
        "level_points": start,
        "next_level_points": next_at,
    }


# --- GET /api/badges/ ----------------------------------------------------------------


def test_needs_login(db):
    assert APIClient().get(BADGES).status_code == 401


def test_a_new_user_has_no_points_and_every_badge_still_to_earn(sam):
    response = client_for(sam).get(BADGES)

    assert response.status_code == 200
    data = response.data
    assert (data["points"], data["level"], data["level_points"], data["next_level_points"]) == (
        0,
        1,
        0,
        100,
    )
    assert [badge["key"] for badge in data["badges"]] == [badge.key for badge in catalog.BADGES]
    assert data["badges"][0] == {
        "key": "first_step",
        "name": "First step",
        "icon": "🌱",
        "description": "Check in for the first time.",
        "earned": False,
        "earned_at": None,
    }
    assert not any(badge["earned"] for badge in data["badges"])


def test_points_come_from_checkins_and_completed_challenges(sam, aarav):
    habit = make_habit(sam)
    past_checkins(habit, 3)
    squad = Squad.objects.create(name="Readers", owner=sam)
    challenge = Challenge.objects.create(
        squad=squad, created_by=sam, name="Read", start_date=date(2026, 11, 1), days=5, goal_days=5
    )
    Participant.objects.create(challenge=challenge, user=sam, completed=True, days_done=5)
    other = Challenge.objects.create(
        squad=squad, created_by=sam, name="Run", start_date=date(2026, 11, 1), days=5, goal_days=5
    )
    Participant.objects.create(challenge=other, user=sam, completed=False, days_done=2)
    make_habit(aarav)  # someone else's don't count
    past_checkins(Habit.objects.get(owner=aarav), 2)

    data = client_for(sam).get(BADGES).data

    assert data["points"] == 3 * 10 + 50
    assert data["level"] == 1


def test_undoing_a_checkin_takes_its_points_away_but_badges_stay(sam):
    habit = make_habit(sam)
    check_in(sam, habit)
    assert client_for(sam).get(BADGES).data["points"] == 10

    url = reverse("habit-checkin-detail", args=[habit.pk, TODAY.isoformat()])
    assert client_for(sam).delete(url).status_code == 204

    data = client_for(sam).get(BADGES).data
    assert data["points"] == 0
    first = data["badges"][0]
    assert first["earned"] is True
    assert first["earned_at"] is not None


# --- Earning badges ------------------------------------------------------------------


def test_the_first_checkin_earns_first_step_with_a_notification(sam):
    habit = make_habit(sam)

    check_in(sam, habit)

    assert badge_keys(sam) == {catalog.FIRST_STEP}
    notification = badge_notifications(sam).get()
    assert notification.actor is None
    response = client_for(sam).get(reverse("notifications"))
    item = response.data["results"][0]
    assert item["type"] == "badge_earned"
    assert item["text"] == "You earned the 🌱 First step badge!"
    assert item["link"] == "/profile"
    assert item["actor"] is None


def test_a_badge_is_earned_only_once(sam):
    habit = make_habit(sam)
    other = make_habit(sam, "Run")
    check_in(sam, habit)
    check_in(sam, other)

    assert UserBadge.objects.filter(user=sam).count() == 1
    assert badge_notifications(sam).count() == 1


@pytest.mark.parametrize(
    "days_before, expected",
    [
        (5, set()),
        (6, {catalog.ON_FIRE}),
        (29, {catalog.ON_FIRE, catalog.UNSTOPPABLE}),
        (99, {catalog.ON_FIRE, catalog.UNSTOPPABLE, catalog.CENTURY, catalog.HABIT_BUILDER}),
    ],
)
def test_streak_badges(sam, days_before, expected):
    habit = make_habit(sam)
    past_checkins(habit, days_before)

    check_in(sam, habit)  # today makes it days_before + 1 in a row

    assert badge_keys(sam) == {catalog.FIRST_STEP} | expected


def test_weekly_habits_earn_week_warrior_not_day_streaks(sam):
    habit = make_habit(sam, "Swim", schedule_type="times_per_week", times_per_week=1)
    # One check-in on the Monday of each of the last three weeks, plus today (this week).
    this_monday = TODAY - timedelta(days=TODAY.weekday())
    for weeks in (1, 2, 3):
        CheckIn.objects.create(habit=habit, date=this_monday - timedelta(weeks=weeks))

    check_in(sam, habit)

    assert badge_keys(sam) == {catalog.FIRST_STEP, catalog.WEEK_WARRIOR}


def test_fifty_checkins_earn_habit_builder(sam):
    habit = make_habit(sam, schedule_type="weekdays", weekdays=[0])  # streak stays short
    other = make_habit(sam, "Run", schedule_type="weekdays", weekdays=[0])
    for back in range(1, 26):
        CheckIn.objects.create(habit=habit, date=TODAY - timedelta(days=back))
        CheckIn.objects.create(habit=other, date=TODAY - timedelta(days=back))
    # 50 saved; the check-in through the API is number 51.
    check_in(sam, habit)

    assert catalog.HABIT_BUILDER in badge_keys(sam)


def test_a_github_checkin_earns_coder(sam):
    habit = make_habit(sam)
    push = {"id": 1, "repo": "octo/app", "created_at": "2026-11-20T01:00:00Z"}

    assert github_sync._check_in(habit, TODAY, push)

    assert badge_keys(sam) == {catalog.FIRST_STEP, catalog.CODER}


def test_accepting_a_friend_request_gives_both_friendly(sam, aarav):
    friendship = Friendship.objects.create(from_user=sam, to_user=aarav)

    response = client_for(aarav).post(reverse("friend-request-accept", args=[friendship.pk]))

    assert response.status_code == 200
    assert badge_keys(sam) == badge_keys(aarav) == {catalog.FRIENDLY}
    assert badge_notifications(sam).count() == badge_notifications(aarav).count() == 1


def test_asking_back_counts_as_making_friends(sam, aarav):
    Friendship.objects.create(from_user=aarav, to_user=sam)

    client_for(sam).post(reverse("friend-requests"), {"username": "aarav"}, format="json")

    assert badge_keys(sam) == badge_keys(aarav) == {catalog.FRIENDLY}


def test_creating_or_joining_a_squad_earns_squad_up(sam, aarav):
    make_friends(sam, aarav)
    response = client_for(sam).post(reverse("squad-list"), {"name": "Readers"}, format="json")
    assert response.status_code == 201
    assert catalog.SQUAD_UP in badge_keys(sam)

    invite = SquadInvite.objects.create(
        squad=Squad.objects.get(), from_user=sam, to_user=aarav
    )
    client_for(aarav).post(reverse("squad-invite-accept", args=[invite.pk]))

    assert catalog.SQUAD_UP in badge_keys(aarav)


def test_ten_reactions_earn_cheerleader(sam, aarav):
    make_friends(sam, aarav)
    habit = make_habit(aarav)
    items = []
    for back in range(10):
        checkin = CheckIn.objects.create(habit=habit, date=TODAY - timedelta(days=back))
        items.append(
            Activity.objects.create(
                actor=aarav, kind=Activity.Kind.CHECKIN, habit=habit, checkin=checkin,
                date=checkin.date, streak=1,
            )
        )
    client = client_for(sam)
    for item in items[:9]:
        client.put(reverse("feed-reaction", args=[item.pk]), {"emoji": "fire"}, format="json")
    assert catalog.CHEERLEADER not in badge_keys(sam)
    # Changing an emoji isn't a new reaction.
    client.put(reverse("feed-reaction", args=[items[0].pk]), {"emoji": "clap"}, format="json")
    assert catalog.CHEERLEADER not in badge_keys(sam)

    client.put(reverse("feed-reaction", args=[items[9].pk]), {"emoji": "heart"}, format="json")

    assert catalog.CHEERLEADER in badge_keys(sam)


def test_completing_a_challenge_earns_challenger(sam, aarav):
    squad = Squad.objects.create(name="Readers", owner=sam)
    for user in (sam, aarav):
        Membership.objects.create(squad=squad, user=user)
    challenge = Challenge.objects.create(
        squad=squad, created_by=sam, name="Read", start_date=date(2026, 11, 10), days=5,
        goal_days=2,
    )
    sam_habit, aarav_habit = make_habit(sam), make_habit(aarav)
    Participant.objects.create(challenge=challenge, user=sam, habit=sam_habit)
    Participant.objects.create(challenge=challenge, user=aarav, habit=aarav_habit)
    for day in (10, 11):
        CheckIn.objects.create(habit=sam_habit, date=date(2026, 11, day))

    decide_results()

    assert catalog.CHALLENGER in badge_keys(sam)
    assert catalog.CHALLENGER not in badge_keys(aarav)
    assert client_for(sam).get(BADGES).data["points"] == 2 * 10 + 50


# --- Profiles ------------------------------------------------------------------------


def profile(viewer, user):
    return client_for(viewer).get(reverse("user-profile", args=[user.username])).data


def test_friends_see_level_and_badges(sam, aarav):
    make_friends(sam, aarav)
    habit = make_habit(aarav)
    check_in(aarav, habit)

    achievements = profile(sam, aarav)["achievements"]

    assert (achievements["points"], achievements["level"]) == (10, 1)
    assert achievements["next_level_points"] == 100
    assert [badge["key"] for badge in achievements["badges"]] == ["first_step"]
    assert set(achievements["badges"][0]) == {"key", "name", "icon", "description", "earned_at"}


def test_squad_mates_and_yourself_see_them_too(sam, aarav):
    squad = Squad.objects.create(name="Readers", owner=sam)
    for user in (sam, aarav):
        Membership.objects.create(squad=squad, user=user)

    assert profile(sam, aarav)["achievements"] is not None
    assert profile(sam, sam)["achievements"] is not None


def test_strangers_dont_see_them(sam, aarav):
    check_in(aarav, make_habit(aarav))
    assert profile(sam, aarav)["achievements"] is None


# --- Old users -----------------------------------------------------------------------


def test_award_badges_gives_old_users_their_badges_quietly(sam, aarav):
    habit = make_habit(sam)
    past_checkins(habit, 7)  # a 7-day streak, saved before badges existed
    make_friends(sam, aarav)
    out = StringIO()

    call_command("award_badges", stdout=out)

    assert badge_keys(sam) == {catalog.FIRST_STEP, catalog.ON_FIRE, catalog.FRIENDLY}
    assert badge_keys(aarav) == {catalog.FRIENDLY}
    assert "Gave 4 badge(s)." in out.getvalue()
    assert not Notification.objects.filter(kind=Notification.Kind.BADGE_EARNED).exists()

    call_command("award_badges", stdout=out)  # safe to run again
    assert UserBadge.objects.count() == 4


def test_admin_lists_earned_badges(sam):
    assert UserBadge in site._registry
    UserBadge.objects.create(user=sam, badge=catalog.ON_FIRE)
    assert str(UserBadge.objects.get()).startswith("🔥 On fire for ")
