"""Habits with a daily goal, e.g. "Drink water: 8 glasses a day" (issue #67).

Each tap adds one (POST /api/habits/<id>/count/); the day is checked in, once,
when the count reaches the goal, so streaks, challenges, points and the feed only
count finished days. Habits with goal 1 work exactly as before.
"""

from datetime import date, datetime, timedelta, timezone as dt_timezone

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from feed.models import Activity
from habits.models import CheckIn, DayCount, Habit

User = get_user_model()

# 20 Nov 2026, 11:45 in Kathmandu.
NOW = datetime(2026, 11, 20, 6, 0, tzinfo=dt_timezone.utc)
TODAY = date(2026, 11, 20)
YESTERDAY = date(2026, 11, 19)
LONG_AGO = datetime(2026, 11, 1, 6, 0, tzinfo=dt_timezone.utc)


def set_now(monkeypatch, moment):
    monkeypatch.setattr(timezone, "now", lambda: moment)


def make_user(name):
    return User.objects.create_user(
        email=f"{name}@example.com",
        username=name,
        full_name=name.title(),
        password="x-Strong-pass-1",
        timezone="Asia/Kathmandu",
    )


@pytest.fixture
def sam(db):
    return make_user("sam")


@pytest.fixture
def api(sam):
    client = APIClient()
    client.force_authenticate(sam)
    return client


@pytest.fixture
def make_habit(monkeypatch, sam):
    def make(name="Drink water", **fields):
        set_now(monkeypatch, LONG_AGO)
        habit = Habit.objects.create(owner=sam, name=name, **fields)
        set_now(monkeypatch, NOW)
        return habit

    return make


@pytest.fixture
def water(make_habit):
    return make_habit(daily_goal=8, unit="glasses", icon="💧")


def tap(api, habit, change=1, **extra):
    return api.post(
        reverse("habit-count", args=[habit.pk]), {"change": change, **extra}, format="json"
    )


def taps(api, habit, times):
    for _ in range(times):
        response = tap(api, habit)
    return response


def today_item(api, habit):
    body = api.get(reverse("habit-today")).json()
    return next(item for item in body["due"] + body["not_due"] if item["habit"]["id"] == habit.pk)


# --- Creating habits with a goal ---------------------------------------------------------


def test_a_habit_has_a_daily_goal_and_unit(api, db):
    response = api.post(
        reverse("habit-list"),
        {"name": "Drink water", "icon": "💧", "daily_goal": 8, "unit": " glasses "},
        format="json",
    )

    assert response.status_code == 201, response.data
    assert (response.data["daily_goal"], response.data["unit"]) == (8, "glasses")


def test_normal_habits_have_goal_1(api, db):
    response = api.post(reverse("habit-list"), {"name": "Read"}, format="json")

    assert (response.data["daily_goal"], response.data["unit"]) == (1, "")


@pytest.mark.parametrize(
    "fields, field",
    [({"daily_goal": 0}, "daily_goal"), ({"daily_goal": 51}, "daily_goal"), ({"unit": "x" * 21}, "unit")],
)
def test_goal_and_unit_limits(api, db, fields, field):
    response = api.post(reverse("habit-list"), {"name": "Water", **fields}, format="json")

    assert response.status_code == 400
    assert field in response.data


# --- Counting ----------------------------------------------------------------------------


def test_each_tap_adds_one_and_the_goal_checks_the_day_in(api, water):
    response = taps(api, water, 3)

    assert response.status_code == 200
    assert response.data == {
        "date": "2026-11-20",
        "count": 3,
        "daily_goal": 8,
        "unit": "glasses",
        "done": False,
        "checkin": None,
    }
    assert not CheckIn.objects.exists()
    assert not Activity.objects.exists()  # nothing in the feed yet

    response = taps(api, water, 5)

    assert (response.data["count"], response.data["done"]) == (8, True)
    assert response.data["checkin"]["date"] == "2026-11-20"
    assert CheckIn.objects.get().date == TODAY
    assert Activity.objects.count() == 1  # one feed post, when it's done


def test_going_past_the_goal_counts_but_doesnt_check_in_twice(api, water):
    response = taps(api, water, 10)

    assert (response.data["count"], response.data["done"]) == (10, True)
    assert CheckIn.objects.count() == 1
    assert Activity.objects.count() == 1


def test_one_less_below_the_goal_undoes_the_check_in(api, water):
    taps(api, water, 8)

    response = tap(api, water, -1)

    assert (response.data["count"], response.data["done"]) == (7, False)
    assert not CheckIn.objects.exists()
    assert not Activity.objects.exists()  # the feed post goes too


def test_one_less_at_zero_stays_zero(api, water):
    response = tap(api, water, -1)

    assert (response.data["count"], response.data["done"]) == (0, False)
    assert not DayCount.objects.exists()


def test_a_goal_1_habit_is_checked_in_by_one_tap(api, make_habit):
    read = make_habit(name="Read")

    assert tap(api, read).data["done"] is True
    assert CheckIn.objects.filter(habit=read).count() == 1
    assert tap(api, read, -1).data["done"] is False
    assert not CheckIn.objects.exists()


def test_yesterday_can_be_counted_too(api, water):
    response = tap(api, water, date="2026-11-19")

    assert response.data["date"] == "2026-11-19"
    assert DayCount.objects.get().date == YESTERDAY


@pytest.mark.parametrize(
    "body, field",
    [
        ({"change": 1, "date": "2026-11-18"}, "date"),
        ({"change": 2}, "change"),
        ({}, "change"),
    ],
)
def test_bad_counts_are_refused(api, water, body, field):
    response = api.post(reverse("habit-count", args=[water.pk]), body, format="json")

    assert response.status_code == 400
    assert field in response.data


def test_archived_habits_cant_be_counted(api, make_habit):
    habit = make_habit(daily_goal=8, archived=True)

    assert tap(api, habit).status_code == 400


def test_only_my_own_habits(water, db):
    stranger = APIClient()
    stranger.force_authenticate(make_user("other"))

    assert tap(stranger, water).status_code == 404
    assert APIClient().post(reverse("habit-count", args=[water.pk]), {"change": 1}).status_code == 401


# --- Ticking off in one go, and undoing ----------------------------------------------------


def test_ticking_off_in_one_go_counts_as_the_goal(api, water):
    api.post(reverse("habit-checkins", args=[water.pk]), {}, format="json")

    assert today_item(api, water)["count"] == 8
    response = tap(api, water, -1)
    assert (response.data["count"], response.data["done"]) == (7, False)


def test_undoing_the_check_in_clears_the_count(api, water):
    taps(api, water, 8)

    api.delete(f"{reverse('habit-checkins', args=[water.pk])}{TODAY}/")

    assert today_item(api, water)["count"] == 0
    assert not DayCount.objects.exists()


# --- Where the count shows -----------------------------------------------------------------


def test_today_shows_the_count_and_goal(api, water):
    taps(api, water, 3)

    item = today_item(api, water)

    assert item["count"] == 3
    assert item["done_today"] is False
    assert (item["habit"]["daily_goal"], item["habit"]["unit"]) == (8, "glasses")


def test_stats_show_todays_count(api, water):
    taps(api, water, 2)

    stats = api.get(reverse("habit-stats", args=[water.pk])).json()

    assert (stats["count_today"], stats["done_today"]) == (2, False)


def test_only_finished_days_count_for_the_streak(api, water):
    for day in (17, 18):  # done
        CheckIn.objects.create(habit=water, date=date(2026, 11, day))
    DayCount.objects.create(habit=water, date=YESTERDAY, count=5)  # 5 of 8: not done

    stats = api.get(reverse("habit-stats", args=[water.pk])).json()

    assert stats["current_streak"] == 0  # yesterday was missed
    assert stats["longest_streak"] == 2


def test_reaching_the_goal_moves_a_challenge(api, sam, water):
    from challenges.models import Challenge, Participant
    from squads.models import Membership, Squad

    squad = Squad.objects.create(name="Hydrated", owner=sam)
    Membership.objects.create(squad=squad, user=sam)
    challenge = Challenge.objects.create(
        squad=squad, created_by=sam, name="Water week",
        start_date=TODAY - timedelta(days=1),
        days=7,
        goal_days=5,
    )
    Participant.objects.create(challenge=challenge, user=sam, habit=water)
    detail = reverse("challenge-detail", args=[challenge.pk])

    taps(api, water, 7)
    assert api.get(detail).json()["me"]["progress"] == 0  # 7 of 8: not yet

    tap(api, water)
    assert api.get(detail).json()["me"]["progress"] == 1
