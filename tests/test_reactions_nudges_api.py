"""Reactions on feed items, and nudges to friends / squad mates."""

from datetime import date, datetime, timedelta, timezone as dt_timezone

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework.throttling import ScopedRateThrottle

from feed.models import Activity, Nudge, Reaction
from friends.models import Friendship
from habits.models import Habit
from squads.models import Membership, Squad

User = get_user_model()
FEED = reverse("feed")
NUDGES = reverse("nudges")

# "Now": Friday 20 Nov 2026, 06:00 UTC = 11:45 the same day in Kathmandu.
NOW = datetime(2026, 11, 20, 6, 0, tzinfo=dt_timezone.utc)
TODAY = date(2026, 11, 20)
LONG_AGO = datetime(2026, 11, 1, 6, 0, tzinfo=dt_timezone.utc)


@pytest.fixture(autouse=True)
def frozen_clock(monkeypatch):
    set_now(monkeypatch, NOW)


def set_now(monkeypatch, moment):
    monkeypatch.setattr(timezone, "now", lambda: moment)


def make_user(username, full_name=None, tz="Asia/Kathmandu"):
    return User.objects.create_user(
        email=f"{username}@example.com",
        username=username,
        full_name=full_name or username.title(),
        password="x-Strong-pass-1",
        timezone=tz,
    )


def make_habit(monkeypatch, owner, **fields):
    set_now(monkeypatch, LONG_AGO)
    habit = Habit.objects.create(owner=owner, name=fields.pop("name", "Read"), **fields)
    set_now(monkeypatch, NOW)
    return habit


def client_for(user):
    client = APIClient()
    client.force_authenticate(user)
    return client


def check_in(habit, day=None):
    body = {"date": day.isoformat()} if day else {}
    response = client_for(habit.owner).post(
        reverse("habit-checkins", args=[habit.id]), body, format="json"
    )
    assert response.status_code in (200, 201), response.data
    return Activity.objects.get(checkin__habit=habit, checkin__date=day or TODAY)


def befriend(a, b):
    Friendship.objects.create(
        from_user=a, to_user=b, status=Friendship.Status.ACCEPTED, accepted_at=NOW
    )


def make_squad(owner, *members):
    squad = Squad.objects.create(name="Runners", owner=owner)
    for user in (owner, *members):
        Membership.objects.create(squad=squad, user=user)
    return squad


def reaction_url(item):
    return reverse("feed-reaction", args=[item.pk])


def reactions_url(item):
    return reverse("feed-reactions", args=[item.pk])


def react(user, item, emoji="fire"):
    return client_for(user).put(reaction_url(item), {"emoji": emoji}, format="json")


def nudge(sender, username, **body):
    return client_for(sender).post(NUDGES, {"username": username, **body}, format="json")


NO_REACTIONS = {"fire": 0, "clap": 0, "strong": 0, "heart": 0}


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
    """Aarav's daily "Run" habit, shared with friends (not done today yet)."""
    return make_habit(monkeypatch, aarav, name="Run")


@pytest.fixture
def item(sam, aarav, run):
    """Aarav ran yesterday; Sam is his friend and sees it in the feed."""
    befriend(sam, aarav)
    return check_in(run, TODAY - timedelta(days=1))


# --- Reacting ---------------------------------------------------------------------


def test_react_to_a_friends_checkin(sam, item):
    response = react(sam, item, "fire")

    assert response.status_code == 200
    assert response.data == {"reactions": {**NO_REACTIONS, "fire": 1}, "my_reaction": "fire"}
    assert Reaction.objects.get().user == sam


def test_another_emoji_replaces_mine(sam, item):
    react(sam, item, "fire")
    response = react(sam, item, "heart")

    assert response.data == {"reactions": {**NO_REACTIONS, "heart": 1}, "my_reaction": "heart"}
    assert Reaction.objects.count() == 1


def test_counts_add_up_across_people(sam, maya, aarav, item):
    befriend(maya, aarav)
    react(sam, item, "clap")
    response = react(maya, item, "clap")

    assert response.data["reactions"]["clap"] == 2
    assert response.data["my_reaction"] == "clap"


def test_unknown_emoji_is_rejected(sam, item):
    response = react(sam, item, "poop")

    assert response.status_code == 400
    assert "emoji" in response.data
    assert not Reaction.objects.exists()


def test_cant_react_to_own_checkin(aarav, item):
    response = react(aarav, item)

    assert response.status_code == 400
    assert response.data["detail"] == "You can't react to your own check-in."


def test_cant_react_to_a_strangers_checkin(maya, item):
    assert react(maya, item).status_code == 404


def test_cant_react_to_a_private_habits_checkin(sam, item, run):
    run.visibility = Habit.Visibility.PRIVATE
    run.save()

    assert react(sam, item).status_code == 404


def test_squad_mates_can_react(maya, aarav, item):
    make_squad(aarav, maya)

    assert react(maya, item).status_code == 200


def test_remove_my_reaction(sam, maya, aarav, item):
    befriend(maya, aarav)
    react(sam, item, "fire")
    react(maya, item, "fire")

    response = client_for(sam).delete(reaction_url(item))

    assert response.status_code == 204
    assert list(Reaction.objects.values_list("user__username", flat=True)) == ["maya"]


def test_removing_when_none_is_fine(sam, item):
    assert client_for(sam).delete(reaction_url(item)).status_code == 204


def test_reactions_go_with_the_checkin(sam, aarav, item, run):
    react(sam, item)

    client_for(aarav).delete(
        reverse("habit-checkin-detail", args=[run.id, (TODAY - timedelta(days=1)).isoformat()])
    )

    assert not Reaction.objects.exists()


# --- In the feed ------------------------------------------------------------------


def test_feed_items_show_counts_and_my_reaction(sam, maya, aarav, item):
    befriend(maya, aarav)
    react(maya, item, "strong")

    [for_sam] = client_for(sam).get(FEED).data["results"]
    [for_maya] = client_for(maya).get(FEED).data["results"]

    assert for_sam["reactions"] == {**NO_REACTIONS, "strong": 1}
    assert for_sam["my_reaction"] is None
    assert for_maya["my_reaction"] == "strong"


def test_feed_without_reactions_shows_zeros(sam, item):
    [entry] = client_for(sam).get(FEED).data["results"]

    assert entry["reactions"] == NO_REACTIONS
    assert entry["my_reaction"] is None


def test_feed_query_count_does_not_grow_with_reactions(
    monkeypatch, sam, aarav, django_assert_max_num_queries
):
    befriend(sam, aarav)
    for number in range(6):
        friend = make_user(f"friend{number}")
        befriend(friend, aarav)
        habit = make_habit(monkeypatch, aarav, name=f"Habit {number}")
        react(friend, check_in(habit), "fire")

    with django_assert_max_num_queries(6):
        client_for(sam).get(FEED)


# --- Who reacted ------------------------------------------------------------------


def test_who_reacted(sam, maya, aarav, item):
    befriend(maya, aarav)
    react(sam, item, "fire")
    react(maya, item, "heart")

    response = client_for(aarav).get(reactions_url(item))

    assert response.status_code == 200
    assert {(r["user"]["username"], r["emoji"]) for r in response.data} == {
        ("sam", "fire"),
        ("maya", "heart"),
    }
    assert "email" not in response.data[0]["user"]


def test_who_reacted_is_hidden_from_strangers(maya, item):
    assert client_for(maya).get(reactions_url(item)).status_code == 404


# --- Nudging ----------------------------------------------------------------------


def test_nudge_a_friend(sam, aarav, run):
    befriend(sam, aarav)

    response = nudge(sam, "aarav", message="you_got_this")

    assert response.status_code == 201
    assert response.data["sender"]["username"] == "sam"
    assert response.data["receiver"]["username"] == "aarav"
    assert response.data["message"] == "you_got_this"
    assert response.data["message_text"] == "You've got this!"
    assert Nudge.objects.get().day == TODAY


def test_message_defaults_to_keep_going(sam, aarav, run):
    befriend(sam, aarav)

    response = nudge(sam, "@AARAV")

    assert response.status_code == 201
    assert response.data["message_text"] == "Keep going!"


def test_nudge_a_squad_mate(maya, aarav, run):
    make_squad(maya, aarav)

    assert nudge(maya, "aarav").status_code == 201


def test_unknown_message_is_rejected(sam, aarav, run):
    befriend(sam, aarav)

    response = nudge(sam, "aarav", message="hurry up")

    assert response.status_code == 400
    assert "message" in response.data


@pytest.mark.parametrize(
    "username, error",
    [
        ("nobody", "We couldn't find anyone with that username."),
        ("sam", "You can't nudge yourself."),
        ("maya", "You can only nudge friends and squad mates."),
    ],
)
def test_who_you_cant_nudge(sam, aarav, maya, run, username, error):
    befriend(sam, aarav)

    response = nudge(sam, username)

    assert response.status_code == 400
    assert response.data == {"username": [error]}
    assert not Nudge.objects.exists()


def test_only_once_a_day(sam, aarav, run):
    befriend(sam, aarav)
    nudge(sam, "aarav")

    response = nudge(sam, "aarav", message="dont_break_streak")

    assert response.status_code == 400
    assert response.data == {"username": ["You've already nudged them today."]}


def test_again_the_next_day(monkeypatch, sam, aarav, run):
    befriend(sam, aarav)
    nudge(sam, "aarav")

    set_now(monkeypatch, NOW + timedelta(days=1))

    assert nudge(sam, "aarav").status_code == 201
    assert Nudge.objects.count() == 2


def test_the_day_is_the_receivers(monkeypatch, sam, run):
    """06:00 UTC on the 20th is still the 19th in Los Angeles."""
    la = make_user("lee", tz="America/Los_Angeles")
    make_habit(monkeypatch, la, name="Walk")
    befriend(sam, la)

    nudge(sam, "lee")

    assert Nudge.objects.get().day == TODAY - timedelta(days=1)


def test_two_people_can_nudge_the_same_person(sam, maya, aarav, run):
    befriend(sam, aarav)
    befriend(maya, aarav)

    assert nudge(sam, "aarav").status_code == 201
    assert nudge(maya, "aarav").status_code == 201


def test_not_when_everything_is_done(sam, aarav, run):
    befriend(sam, aarav)
    check_in(run)

    response = nudge(sam, "aarav")

    assert response.status_code == 400
    assert response.data == {"username": ["Aarav has done everything for today 🎉"]}


def test_private_habits_dont_count(monkeypatch, sam, aarav, run):
    """Only a private habit left to do: friends can't see it, so no nudge."""
    befriend(sam, aarav)
    check_in(run)
    make_habit(monkeypatch, aarav, name="Journal", visibility=Habit.Visibility.PRIVATE)

    assert nudge(sam, "aarav").status_code == 400


def test_habits_not_due_today_dont_count(monkeypatch, sam, aarav):
    """A Monday-only habit on a Friday: nothing to do today."""
    befriend(sam, aarav)
    make_habit(
        monkeypatch, aarav, name="Gym", schedule_type=Habit.Schedule.WEEKDAYS, weekdays=[0]
    )

    assert nudge(sam, "aarav").status_code == 400


def test_archived_habits_dont_count(sam, aarav, run):
    befriend(sam, aarav)
    run.archived = True
    run.save()

    assert nudge(sam, "aarav").status_code == 400


# --- Nudges I received ------------------------------------------------------------


def test_list_nudges_i_received(monkeypatch, sam, maya, aarav, run):
    befriend(sam, aarav)
    befriend(maya, aarav)
    nudge(sam, "aarav")
    set_now(monkeypatch, NOW + timedelta(minutes=5))
    nudge(maya, "aarav", message="dont_break_streak")

    response = client_for(aarav).get(NUDGES)

    assert response.status_code == 200
    assert [n["sender"]["username"] for n in response.data] == ["maya", "sam"]
    assert response.data[0]["message_text"] == "Don't break your streak!"
    assert client_for(sam).get(NUDGES).data == []


def test_old_nudges_drop_off_the_list(monkeypatch, sam, aarav, run):
    befriend(sam, aarav)
    nudge(sam, "aarav")

    set_now(monkeypatch, NOW + timedelta(days=8))

    assert client_for(aarav).get(NUDGES).data == []


# --- The Nudge button (profiles and squad pages) ----------------------------------


def profile(viewer, username):
    return client_for(viewer).get(reverse("user-profile", args=[username])).data


def test_profile_shows_can_nudge(sam, aarav, run):
    befriend(sam, aarav)

    body = profile(sam, "aarav")

    assert body["can_nudge"] is True
    assert body["nudged_today"] is False


def test_profile_after_nudging(sam, aarav, run):
    befriend(sam, aarav)
    nudge(sam, "aarav")

    body = profile(sam, "aarav")

    assert body["can_nudge"] is False
    assert body["nudged_today"] is True


def test_profile_when_they_are_done(sam, aarav, run):
    befriend(sam, aarav)
    check_in(run)

    assert profile(sam, "aarav")["can_nudge"] is False


def test_profile_of_a_stranger_or_myself(sam, maya, run):
    for username in ("aarav", "sam"):
        body = profile(sam, username)
        assert (body["can_nudge"], body["nudged_today"]) == (False, False)


def test_squad_page_shows_can_nudge(monkeypatch, sam, maya, aarav, run):
    squad = make_squad(sam, aarav, maya)
    nudge(sam, "aarav")

    body = client_for(sam).get(reverse("squad-detail", args=[squad.pk])).data
    members = {m["user"]["username"]: m for m in body["members"]}

    assert (members["aarav"]["nudged_today"], members["aarav"]["can_nudge"]) == (True, False)
    # Maya has no habits, so nothing to nudge about; Sam is me.
    assert members["maya"]["can_nudge"] is False
    assert members["sam"]["can_nudge"] is False


def test_squad_page_can_nudge_a_mate_with_work_left(sam, aarav, run):
    squad = make_squad(sam, aarav)

    body = client_for(sam).get(reverse("squad-detail", args=[squad.pk])).data
    [mate] = [m for m in body["members"] if m["user"]["username"] == "aarav"]

    assert mate["can_nudge"] is True


# --- Limits and login -------------------------------------------------------------


def test_reactions_are_rate_limited(monkeypatch, sam, item):
    monkeypatch.setitem(ScopedRateThrottle.THROTTLE_RATES, "reaction", "2/hour")

    assert react(sam, item, "fire").status_code == 200
    assert react(sam, item, "clap").status_code == 200
    assert react(sam, item, "heart").status_code == 429


def test_nudges_are_rate_limited(monkeypatch, sam, aarav, run):
    monkeypatch.setitem(ScopedRateThrottle.THROTTLE_RATES, "nudge", "2/hour")
    befriend(sam, aarav)

    nudge(sam, "aarav")
    nudge(sam, "aarav")

    assert nudge(sam, "aarav").status_code == 429
    assert client_for(sam).get(NUDGES).status_code == 200  # reading isn't limited


@pytest.mark.parametrize("method, url", [("put", "reaction"), ("delete", "reaction"),
                                         ("get", "reactions"), ("get", "nudges"),
                                         ("post", "nudges")])
def test_login_required(item, method, url):
    path = {"reaction": reaction_url(item), "reactions": reactions_url(item), "nudges": NUDGES}
    response = getattr(APIClient(), method)(path[url])

    assert response.status_code == 401
