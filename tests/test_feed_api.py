"""Activity feed: what's recorded when checking in, who sees it, milestones, paging."""

from datetime import date, datetime, timedelta, timezone as dt_timezone

import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from feed.models import Activity
from friends.models import Friendship
from habits.models import CheckIn, Habit
from squads.models import Membership, Squad

User = get_user_model()
FEED = reverse("feed")

# "Now": Friday 20 Nov 2026, 06:00 UTC = 11:45 the same day in Kathmandu.
NOW = datetime(2026, 11, 20, 6, 0, tzinfo=dt_timezone.utc)
TODAY = date(2026, 11, 20)
YESTERDAY = date(2026, 11, 19)
LONG_AGO = datetime(2026, 11, 1, 6, 0, tzinfo=dt_timezone.utc)


@pytest.fixture(autouse=True)
def frozen_clock(monkeypatch):
    set_now(monkeypatch, NOW)


def set_now(monkeypatch, moment):
    monkeypatch.setattr(timezone, "now", lambda: moment)


def make_user(username, full_name=None):
    return User.objects.create_user(
        email=f"{username}@example.com",
        username=username,
        full_name=full_name or username.title(),
        password="x-Strong-pass-1",
        timezone="Asia/Kathmandu",
    )


def make_habit(monkeypatch, owner, created=LONG_AGO, **fields):
    set_now(monkeypatch, created)
    habit = Habit.objects.create(owner=owner, name=fields.pop("name", "Read"), **fields)
    set_now(monkeypatch, NOW)
    return habit


def client_for(user):
    client = APIClient()
    client.force_authenticate(user)
    return client


def check_in(habit, day=None, note=""):
    body = {"note": note, **({"date": day.isoformat()} if day else {})}
    response = client_for(habit.owner).post(
        reverse("habit-checkins", args=[habit.id]), body, format="json"
    )
    assert response.status_code in (200, 201), response.data
    return response


def befriend(a, b):
    Friendship.objects.create(
        from_user=a, to_user=b, status=Friendship.Status.ACCEPTED, accepted_at=NOW
    )


def make_squad(owner, *members, name="Runners"):
    squad = Squad.objects.create(name=name, owner=owner)
    for user in (owner, *members):
        Membership.objects.create(squad=squad, user=user)
    return squad


def feed(user, **params):
    response = client_for(user).get(FEED, params)
    assert response.status_code == 200, response.data
    return response.data["results"]


@pytest.fixture
def sam(db):
    return make_user("sam", "Sam Adhikari")


@pytest.fixture
def aarav(db):
    return make_user("aarav", "Aarav Shrestha")


@pytest.fixture
def maya(db):
    return make_user("maya", "Maya Gurung")


@pytest.fixture
def run(monkeypatch, aarav):
    """Aarav's daily "Run" habit, shared with friends."""
    return make_habit(monkeypatch, aarav, name="Run", icon="ðŸƒ", color="#22C55E")


# --- What's recorded ---------------------------------------------------------------


def test_checking_in_adds_an_item_to_the_feed(sam, aarav, run):
    befriend(sam, aarav)
    check_in(run, note="5 km, felt great")

    [item] = feed(sam)
    assert item["type"] == "checkin"
    assert item["user"] == {
        "username": "aarav",
        "full_name": "Aarav Shrestha",
        "bio": "",
        "avatar": None,
    }
    assert item["habit"] == {"id": run.id, "name": "Run", "icon": "ðŸƒ", "color": "#22C55E"}
    assert item["date"] == "2026-11-20"
    assert item["for_yesterday"] is False
    assert item["streak"] == 1
    assert item["streak_unit"] == "days"
    assert item["milestone"] is None
    assert "note" not in item


def test_notes_are_never_in_the_feed(sam, aarav, run):
    befriend(sam, aarav)
    check_in(run, note="secret thoughts")

    assert "secret thoughts" not in str(feed(sam))


def test_checking_in_twice_the_same_day_adds_one_item(aarav, run):
    check_in(run)
    check_in(run, note="edited")

    assert Activity.objects.count() == 1


def test_undoing_a_check_in_removes_it(sam, aarav, run):
    befriend(sam, aarav)
    check_in(run)

    client_for(aarav).delete(reverse("habit-checkins", args=[run.id]) + f"{TODAY}/")

    assert feed(sam) == []


def test_deleting_the_habit_removes_its_activity(sam, aarav, run):
    befriend(sam, aarav)
    check_in(run)
    run.delete()

    assert feed(sam) == []


def test_check_in_for_yesterday_says_so(aarav, run):
    check_in(run, day=YESTERDAY)

    [item] = feed(aarav)
    assert item["date"] == "2026-11-19"
    assert item["for_yesterday"] is True


# --- Milestones -----------------------------------------------------------------------


def test_seventh_day_in_a_row_is_a_milestone(aarav, run):
    for offset in range(1, 7):  # the 6 days before today, added quietly
        CheckIn.objects.create(habit=run, date=TODAY - timedelta(days=offset))

    check_in(run)

    [item] = feed(aarav)
    assert item["streak"] == 7
    assert item["milestone"] == 7


def test_other_streaks_are_not_milestones(aarav, run):
    for offset in range(1, 6):
        CheckIn.objects.create(habit=run, date=TODAY - timedelta(days=offset))

    check_in(run)

    [item] = feed(aarav)
    assert item["streak"] == 6
    assert item["milestone"] is None


def test_weekly_habit_milestone_counts_weeks(monkeypatch, aarav):
    # Created Monday 19 Oct; weeks of 26 Oct, 2 Nov and 9 Nov done, this week not yet.
    gym = make_habit(
        monkeypatch,
        aarav,
        created=datetime(2026, 10, 19, 6, 0, tzinfo=dt_timezone.utc),
        name="Gym",
        schedule_type=Habit.Schedule.TIMES_PER_WEEK,
        times_per_week=1,
    )
    for day in (date(2026, 10, 27), date(2026, 11, 3), date(2026, 11, 10)):
        CheckIn.objects.create(habit=gym, date=day)

    check_in(gym, day=YESTERDAY)  # completes this week: 4 weeks in a row
    check_in(gym)  # same week, streak doesn't change

    newest, first = feed(aarav)
    assert first["streak"] == 4
    assert first["streak_unit"] == "weeks"
    assert first["milestone"] == 4
    assert newest["streak"] == 4
    assert newest["milestone"] is None


# --- Who sees what ------------------------------------------------------------------


def test_i_see_my_own_check_ins(aarav, run):
    check_in(run)

    assert [item["user"]["username"] for item in feed(aarav)] == ["aarav"]


def test_friends_see_my_check_ins(sam, aarav, run):
    befriend(aarav, sam)  # either direction
    check_in(run)

    assert len(feed(sam)) == 1


def test_strangers_do_not(sam, aarav, run):
    check_in(run)

    assert feed(sam) == []


def test_a_pending_request_is_not_enough(sam, aarav, run):
    Friendship.objects.create(from_user=sam, to_user=aarav)
    check_in(run)

    assert feed(sam) == []


def test_squad_mates_see_each_others_check_ins(sam, aarav, run):
    make_squad(sam, aarav)
    check_in(run)

    assert len(feed(sam)) == 1


def test_unfriending_hides_their_activity_again(sam, aarav, run):
    befriend(sam, aarav)
    check_in(run)
    Friendship.objects.all().delete()

    assert feed(sam) == []


def test_leaving_the_squad_hides_their_activity_again(sam, aarav, run):
    squad = make_squad(sam, aarav)
    check_in(run)
    Membership.objects.filter(squad=squad, user=aarav).delete()

    assert feed(sam) == []


def test_private_habits_never_show_to_others_or_myself(monkeypatch, sam, aarav):
    befriend(sam, aarav)
    diary = make_habit(monkeypatch, aarav, name="Diary", visibility=Habit.Visibility.PRIVATE)
    check_in(diary)

    assert feed(sam) == []
    assert feed(aarav) == []  # the feed shows what others can see


def test_making_a_habit_private_hides_its_past_activity(sam, aarav, run):
    befriend(sam, aarav)
    check_in(run)
    run.visibility = Habit.Visibility.PRIVATE
    run.save()

    assert feed(sam) == []


def test_archived_habits_are_hidden(sam, aarav, run):
    befriend(sam, aarav)
    check_in(run)
    run.archived = True
    run.save()

    assert feed(sam) == []


def test_disabled_accounts_are_hidden(sam, aarav, run):
    befriend(sam, aarav)
    check_in(run)
    aarav.is_active = False
    aarav.save()

    assert feed(sam) == []


def test_friend_and_squad_mate_appears_once(sam, aarav, run):
    befriend(sam, aarav)
    make_squad(sam, aarav)
    check_in(run)

    assert len(feed(sam)) == 1


# --- Squad feed -------------------------------------------------------------------


def test_squad_feed_shows_only_its_members(monkeypatch, sam, aarav, maya, run):
    befriend(sam, maya)  # a friend, but not in this squad
    squad = make_squad(sam, aarav)
    check_in(run)
    check_in(make_habit(monkeypatch, maya, name="Yoga"))

    assert {item["user"]["username"] for item in feed(sam)} == {"aarav", "maya"}
    assert [item["user"]["username"] for item in feed(sam, squad=squad.id)] == ["aarav"]


def test_squad_feed_needs_membership(sam, aarav, maya):
    squad = make_squad(aarav, maya)

    assert client_for(sam).get(FEED, {"squad": squad.id}).status_code == 404


def test_squad_must_be_a_number(sam):
    assert client_for(sam).get(FEED, {"squad": "abc"}).status_code == 400


# --- Order, paging, login, speed --------------------------------------------------------


def test_newest_first(monkeypatch, sam, aarav, maya):
    befriend(sam, aarav)
    befriend(sam, maya)
    check_in(make_habit(monkeypatch, aarav, name="Run"))
    set_now(monkeypatch, NOW + timedelta(minutes=5))
    check_in(make_habit(monkeypatch, maya, name="Yoga"))
    set_now(monkeypatch, NOW + timedelta(minutes=5))

    assert [item["habit"]["name"] for item in feed(sam)] == ["Yoga", "Run"]


def test_feed_comes_20_at_a_time(monkeypatch, sam, aarav):
    befriend(sam, aarav)
    for number in range(25):
        set_now(monkeypatch, NOW + timedelta(seconds=number))
        check_in(make_habit(monkeypatch, aarav, name=f"Habit {number}"))

    client = client_for(sam)
    first = client.get(FEED).data
    assert len(first["results"]) == 20
    assert first["results"][0]["habit"]["name"] == "Habit 24"
    assert first["next"]

    second = client.get(first["next"]).data
    assert len(second["results"]) == 5
    assert second["results"][-1]["habit"]["name"] == "Habit 0"
    assert second["next"] is None


def test_feed_needs_login(db):
    assert APIClient().get(FEED).status_code == 401


def test_query_count_does_not_grow_with_items(monkeypatch, sam, aarav, maya):
    befriend(sam, aarav)
    make_squad(sam, maya)

    def count_queries():
        with CaptureQueriesContext(connection) as queries:
            feed(sam)
        return len(queries)

    check_in(make_habit(monkeypatch, aarav, name="One"))
    few = count_queries()
    for number in range(8):
        check_in(make_habit(monkeypatch, maya, name=f"More {number}"))

    assert count_queries() == few
