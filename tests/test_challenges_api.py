"""Squad challenges: starting, joining, leaving, cancelling, the leaderboard, time
zones, live progress, results and their notifications."""

from datetime import date, datetime, timedelta, timezone as dt_timezone
from io import StringIO
from unittest import mock

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework.throttling import ScopedRateThrottle

from challenges import services
from challenges.models import Challenge, Participant
from habits.models import CheckIn, Habit
from notifications.models import Notification
from squads.models import Membership, Squad

# These tests are about other notifications: no badge notifications in the way.
pytestmark = pytest.mark.usefixtures("no_badges")

User = get_user_model()
MINE = reverse("my-challenges")

# Friday 20 Nov 2026, 07:45 in Kathmandu (UTC+5:45); still Thursday 21:00 in New York.
NOW = datetime(2026, 11, 20, 2, 0, tzinfo=dt_timezone.utc)
TODAY = date(2026, 11, 20)
LONG_AGO = datetime(2026, 10, 1, 6, 0, tzinfo=dt_timezone.utc)


def set_now(monkeypatch, moment):
    monkeypatch.setattr(timezone, "now", lambda: moment)


@pytest.fixture(autouse=True)
def frozen_clock(monkeypatch):
    set_now(monkeypatch, NOW)


def make_user(username, tz="Asia/Kathmandu"):
    return User.objects.create_user(
        email=f"{username}@example.com",
        username=username,
        full_name=username.title(),
        password="x-Strong-pass-1",
        timezone=tz,
    )


def make_habit(monkeypatch, owner, name="Read", **fields):
    set_now(monkeypatch, LONG_AGO)  # so any check-in date is allowed
    habit = Habit.objects.create(owner=owner, name=name, **fields)
    set_now(monkeypatch, NOW)
    return habit


def client_for(user):
    client = APIClient()
    client.force_authenticate(user)
    return client


def squad_with(*users):
    squad = Squad.objects.create(name="Readers", owner=users[0])
    for user in users:
        Membership.objects.create(squad=squad, user=user)
    return squad


def challenges_url(squad):
    return reverse("squad-challenges", args=[squad.pk])


def detail_url(challenge_id):
    return reverse("challenge-detail", args=[challenge_id])


def start(user, squad, **fields):
    """`user` starts a challenge; returns the response."""
    body = {"name": "Read every day", "start_date": "2026-11-21", "days": 14, **fields}
    return client_for(user).post(challenges_url(squad), body, format="json")


def make_challenge(squad, by, start_date=TODAY, days=7, goal_days=None, name="Read"):
    return Challenge.objects.create(
        squad=squad,
        created_by=by,
        name=name,
        start_date=start_date,
        days=days,
        goal_days=goal_days or days,
    )


def join(challenge, user, habit):
    return Participant.objects.create(challenge=challenge, user=user, habit=habit)


def check_in(habit, *days):
    for day in days:
        CheckIn.objects.create(habit=habit, date=day)


@pytest.fixture
def sam(db):
    return make_user("sam")


@pytest.fixture
def aarav(db):
    return make_user("aarav")


@pytest.fixture
def nisha(db):
    return make_user("nisha")


@pytest.fixture
def squad(sam, aarav, nisha):
    return squad_with(sam, aarav, nisha)


@pytest.fixture
def read(monkeypatch, sam):
    return make_habit(monkeypatch, sam, "Read", icon="📚")


@pytest.fixture
def run(monkeypatch, aarav):
    return make_habit(monkeypatch, aarav, "Run", icon="🏃")


# --- Starting a challenge -----------------------------------------------------------


def test_a_member_starts_a_challenge_and_joins_with_a_habit(squad, sam, aarav, nisha, read):
    response = start(sam, squad, habit=read.pk)

    assert response.status_code == 201, response.data
    data = response.data
    assert data["name"] == "Read every day"
    assert data["squad"] == {"id": squad.pk, "name": "Readers", "icon": squad.icon}
    assert data["created_by"]["username"] == "sam"
    assert (data["start_date"], data["end_date"]) == ("2026-11-21", "2026-12-04")
    assert (data["days"], data["goal_days"]) == (14, 14)
    assert data["status"] == "upcoming"
    assert data["participant_count"] == 1
    assert data["me"] == {
        "habit": {"id": read.pk, "name": "Read", "icon": "📚"},
        "progress": 0,
        "completed": None,
    }
    assert (data["can_join"], data["can_leave"], data["can_cancel"]) == (False, True, True)


def test_the_other_members_are_told(squad, sam, aarav, nisha):
    challenge_id = start(sam, squad).data["id"]

    notified = Notification.objects.filter(kind="challenge_created")
    assert sorted(n.recipient.username for n in notified) == ["aarav", "nisha"]
    item = client_for(aarav).get(reverse("notifications")).data["results"][0]
    assert item["text"] == "Sam started a challenge in Readers: Read every day"
    assert item["link"] == f"/challenges/{challenge_id}"
    assert item["actor"]["username"] == "sam"


def test_starting_without_a_habit_doesnt_join(squad, sam):
    data = start(sam, squad).data

    assert data["participant_count"] == 0
    assert data["me"] is None
    assert data["can_join"] is True


def test_starting_today_makes_it_active(squad, sam):
    assert start(sam, squad, start_date="2026-11-20").data["status"] == "active"


def test_the_goal_can_be_fewer_days(squad, sam):
    assert start(sam, squad, days=10, goal_days=8).data["goal_days"] == 8


@pytest.mark.parametrize(
    "fields, field, message",
    [
        ({"start_date": "2026-11-19"}, "start_date", "Pick today or a day after."),
        ({"start_date": "2026-12-21"}, "start_date", "Pick a day within the next 30 days."),
        ({"days": 2}, "days", None),
        ({"days": 61}, "days", None),
        ({"days": 10, "goal_days": 11}, "goal_days", "The goal can't be more days than"),
        ({"goal_days": 0}, "goal_days", None),
        ({"name": "  "}, "name", None),
        ({"name": "x" * 61}, "name", None),
    ],
)
def test_the_rules_for_starting(squad, sam, fields, field, message):
    response = start(sam, squad, **fields)

    assert response.status_code == 400
    assert field in response.data
    if message:
        assert str(response.data[field][0]).startswith(message)
    assert not Challenge.objects.exists()


def test_the_habit_must_be_my_own_and_not_archived(monkeypatch, squad, sam, run):
    archived = make_habit(monkeypatch, sam, "Old", archived=True)

    for habit in (run, archived):
        response = start(sam, squad, habit=habit.pk)
        assert response.status_code == 400
        assert response.data["habit"] == ["Pick one of your habits."]


def test_the_start_day_is_the_creators_own_day(monkeypatch, db):
    """It's Thursday 19 Nov in New York: "today" there is fine, though it's Friday in Kathmandu."""
    ny = make_user("ny", tz="America/New_York")
    squad = squad_with(ny)

    response = start(ny, squad, start_date="2026-11-19")

    assert response.status_code == 201, response.data
    assert response.data["status"] == "active"


def test_only_squad_members_can_start_or_see_challenges(squad, sam, db):
    outsider = make_user("outsider")
    challenge = make_challenge(squad, sam)

    assert start(outsider, squad).status_code == 404
    assert client_for(outsider).get(challenges_url(squad)).status_code == 404
    assert client_for(outsider).get(detail_url(challenge.pk)).status_code == 404
    assert APIClient().get(detail_url(challenge.pk)).status_code == 401


def test_at_most_five_open_challenges_per_squad(squad, sam):
    make_challenge(squad, sam, start_date=TODAY - timedelta(days=30), days=7)  # finished
    for n in range(5):
        make_challenge(squad, sam, name=f"C{n}")

    response = start(sam, squad)

    assert response.status_code == 400
    assert "5 challenges going at once" in response.data["detail"]


def test_starting_is_rate_limited(squad, sam, monkeypatch):
    monkeypatch.setitem(ScopedRateThrottle.THROTTLE_RATES, "challenge_create", "2/hour")
    start(sam, squad)
    start(sam, squad)

    assert start(sam, squad).status_code == 429


# --- Lists and the leaderboard ------------------------------------------------------


def test_a_squads_challenges_newest_start_first(squad, sam, aarav, read):
    old = make_challenge(squad, sam, start_date=TODAY - timedelta(days=20), days=7, name="Old")
    now = make_challenge(squad, sam, start_date=TODAY, name="Now")
    later = make_challenge(squad, sam, start_date=TODAY + timedelta(days=3), name="Later")
    join(now, sam, read)

    data = client_for(sam).get(challenges_url(squad)).data

    assert [(c["id"], c["status"]) for c in data] == [
        (later.pk, "upcoming"),
        (now.pk, "active"),
        (old.pk, "finished"),
    ]
    assert data[1]["me"]["habit"]["name"] == "Read"
    assert data[0]["me"] is None


def test_the_leaderboard(monkeypatch, squad, sam, aarav, nisha, read, run):
    challenge = make_challenge(squad, sam, start_date=TODAY - timedelta(days=3), days=7)
    secret = make_habit(monkeypatch, nisha, "Therapy", visibility=Habit.Visibility.PRIVATE)
    join(challenge, sam, read)
    join(challenge, aarav, run)
    join(challenge, nisha, secret)
    check_in(read, TODAY - timedelta(days=3))
    check_in(run, TODAY - timedelta(days=3), TODAY - timedelta(days=2), TODAY)
    check_in(secret, TODAY - timedelta(days=1), TODAY)
    check_in(run, TODAY - timedelta(days=4))  # before the start: doesn't count

    data = client_for(sam).get(detail_url(challenge.pk)).data

    board = [(p["user"]["username"], p["progress"], p["habit"]) for p in data["participants"]]
    assert board == [
        ("aarav", 3, {"id": run.pk, "name": "Run", "icon": "🏃"}),
        ("nisha", 2, None),  # a private habit isn't shown to others
        ("sam", 1, {"id": read.pk, "name": "Read", "icon": "📚"}),
    ]
    assert data["status"] == "active"
    assert (data["can_join"], data["can_leave"], data["can_cancel"]) == (False, False, False)
    mine = client_for(nisha).get(detail_url(challenge.pk)).data["me"]
    assert mine["habit"]["name"] == "Therapy"  # but I see my own


def test_only_check_ins_on_the_chosen_habit_count(monkeypatch, squad, sam, read):
    other = make_habit(monkeypatch, sam, "Walk")
    challenge = make_challenge(squad, sam)
    join(challenge, sam, read)
    check_in(other, TODAY)

    assert client_for(sam).get(detail_url(challenge.pk)).data["me"]["progress"] == 0


def test_status_is_for_each_persons_own_day(squad, sam, db):
    """Friday in Kathmandu, still Thursday in New York: a challenge starting Friday
    is active for one and upcoming for the other."""
    ny = make_user("ny", tz="America/New_York")
    Membership.objects.create(squad=squad, user=ny)
    challenge = make_challenge(squad, sam, start_date=TODAY)

    assert client_for(sam).get(detail_url(challenge.pk)).data["status"] == "active"
    data = client_for(ny).get(detail_url(challenge.pk)).data
    assert data["status"] == "upcoming"
    assert data["can_join"] is True


def test_a_deleted_habit_leaves_the_person_in_with_no_progress(squad, sam, read):
    challenge = make_challenge(squad, sam)
    join(challenge, sam, read)
    check_in(read, TODAY)

    read.delete()

    me = client_for(sam).get(detail_url(challenge.pk)).data["me"]
    assert me == {"habit": None, "progress": 0, "completed": None}


# --- Joining, leaving, cancelling -----------------------------------------------------


def test_join_with_one_of_my_habits(squad, sam, aarav, run):
    challenge = make_challenge(squad, sam, start_date=TODAY + timedelta(days=1))

    response = client_for(aarav).post(
        reverse("challenge-join", args=[challenge.pk]), {"habit": run.pk}, format="json"
    )

    assert response.status_code == 201
    assert response.data["me"]["habit"]["name"] == "Run"
    assert response.data["can_leave"] is True


def test_joining_is_possible_on_the_start_day(squad, sam, aarav, run):
    challenge = make_challenge(squad, sam, start_date=TODAY)

    response = client_for(aarav).post(
        reverse("challenge-join", args=[challenge.pk]), {"habit": run.pk}, format="json"
    )

    assert response.status_code == 201


@pytest.mark.parametrize(
    "case, message",
    [
        ("started", "This challenge has already started."),
        ("twice", "You're already in this challenge."),
    ],
)
def test_cant_join_late_or_twice(squad, sam, aarav, run, case, message):
    first_day = TODAY - timedelta(days=1) if case == "started" else TODAY
    challenge = make_challenge(squad, sam, start_date=first_day)
    if case == "twice":
        join(challenge, aarav, run)

    response = client_for(aarav).post(
        reverse("challenge-join", args=[challenge.pk]), {"habit": run.pk}, format="json"
    )

    assert response.status_code == 400
    assert response.data["detail"] == message


def test_cant_join_with_someone_elses_habit(squad, sam, aarav, read):
    challenge = make_challenge(squad, sam)

    response = client_for(aarav).post(
        reverse("challenge-join", args=[challenge.pk]), {"habit": read.pk}, format="json"
    )

    assert response.status_code == 400
    assert response.data["habit"] == ["Pick one of your habits."]


def test_leave_before_the_start(squad, sam, aarav, run):
    challenge = make_challenge(squad, sam, start_date=TODAY + timedelta(days=1))
    join(challenge, aarav, run)

    response = client_for(aarav).post(reverse("challenge-leave", args=[challenge.pk]))

    assert response.status_code == 200
    assert response.data["me"] is None
    assert not Participant.objects.exists()


@pytest.mark.parametrize(
    "joined, first_day, message",
    [
        (True, TODAY, "It has started, so you can't leave any more."),
        (False, TODAY + timedelta(days=1), "You're not in this challenge."),
    ],
)
def test_cant_leave_once_started_or_if_not_in_it(squad, sam, aarav, run, joined, first_day, message):
    challenge = make_challenge(squad, sam, start_date=first_day)
    if joined:
        join(challenge, aarav, run)

    response = client_for(aarav).post(reverse("challenge-leave", args=[challenge.pk]))

    assert response.status_code == 400
    assert response.data["detail"] == message


def test_whoever_started_it_can_cancel_before_the_start(squad, sam, aarav):
    challenge_id = start(sam, squad).data["id"]

    assert client_for(aarav).delete(detail_url(challenge_id)).status_code == 403
    assert client_for(sam).delete(detail_url(challenge_id)).status_code == 204

    assert not Challenge.objects.exists()
    assert not Notification.objects.exists()  # "Sam started a challenge" goes too


def test_cant_cancel_once_started(squad, sam):
    challenge = make_challenge(squad, sam, start_date=TODAY)

    response = client_for(sam).delete(detail_url(challenge.pk))

    assert response.status_code == 400
    assert Challenge.objects.exists()


def test_leaving_the_squad_drops_upcoming_challenges_only(squad, sam, aarav, run):
    upcoming = make_challenge(squad, sam, start_date=TODAY + timedelta(days=2), name="Soon")
    active = make_challenge(squad, sam, start_date=TODAY, name="Now")
    join(upcoming, aarav, run)
    join(active, aarav, run)

    client_for(aarav).post(reverse("squad-leave", args=[squad.pk]))

    assert list(Participant.objects.values_list("challenge__name", flat=True)) == ["Now"]


def test_being_removed_from_the_squad_drops_upcoming_challenges(squad, sam, aarav, run):
    upcoming = make_challenge(squad, sam, start_date=TODAY + timedelta(days=2))
    join(upcoming, aarav, run)

    client_for(sam).delete(reverse("squad-member", args=[squad.pk, "aarav"]))

    assert not Participant.objects.exists()


# --- My challenges (Today page) -------------------------------------------------------


def test_my_challenges_active_first_then_upcoming(squad, sam, read):
    finished = make_challenge(squad, sam, start_date=TODAY - timedelta(days=20), name="Done")
    later = make_challenge(squad, sam, start_date=TODAY + timedelta(days=5), name="Later")
    soon = make_challenge(squad, sam, start_date=TODAY + timedelta(days=1), name="Soon")
    active = make_challenge(squad, sam, start_date=TODAY - timedelta(days=1), name="Now")
    make_challenge(squad, sam, name="Not joined")
    for challenge in (finished, later, soon, active):
        join(challenge, sam, read)
    check_in(read, TODAY)

    data = client_for(sam).get(MINE).data

    assert [c["name"] for c in data] == ["Now", "Soon", "Later"]
    assert data[0]["me"]["progress"] == 1


# --- Live progress ---------------------------------------------------------------------


class LiveEvents:
    def __init__(self, capture):
        self.calls = []
        self._capture = capture

    def record(self, user_ids, event, data):
        self.calls.append((sorted(set(user_ids)), event, data))

    def do(self, action):
        with self._capture(execute=True):
            return action()

    def progress(self):
        return [(ids, data) for ids, event, data in self.calls if event == "challenge.progress"]


@pytest.fixture
def sent(django_capture_on_commit_callbacks):
    events = LiveEvents(django_capture_on_commit_callbacks)
    with mock.patch("live.events.send_to", side_effect=events.record):
        yield events


def test_a_check_in_moves_the_leaderboard_live(squad, sam, aarav, nisha, read, sent):
    challenge = make_challenge(squad, sam, start_date=TODAY - timedelta(days=1))
    join(challenge, sam, read)
    check_in(read, TODAY - timedelta(days=1))

    sent.do(lambda: client_for(sam).post(reverse("habit-checkins", args=[read.pk]), {}, format="json"))

    members = sorted([sam.pk, aarav.pk, nisha.pk])
    assert sent.progress() == [
        (members, {"challenge": challenge.pk, "username": "sam", "progress": 2})
    ]


def test_undoing_a_check_in_moves_it_back(squad, sam, read, sent):
    challenge = make_challenge(squad, sam, start_date=TODAY - timedelta(days=1))
    join(challenge, sam, read)
    check_in(read, TODAY - timedelta(days=1), TODAY)

    sent.do(
        lambda: client_for(sam).delete(reverse("habit-checkin-detail", args=[read.pk, "2026-11-20"]))
    )

    assert [data["progress"] for _, data in sent.progress()] == [1]


def test_no_live_progress_outside_the_dates_or_for_other_habits(monkeypatch, squad, sam, read, sent):
    later = make_challenge(squad, sam, start_date=TODAY + timedelta(days=1))
    join(later, sam, read)
    other = make_habit(monkeypatch, sam, "Walk")

    sent.do(lambda: client_for(sam).post(reverse("habit-checkins", args=[read.pk]), {}, format="json"))
    sent.do(lambda: client_for(sam).post(reverse("habit-checkins", args=[other.pk]), {}, format="json"))

    assert sent.progress() == []


def test_someone_who_left_the_squad_still_hears_their_own_progress(squad, sam, aarav, run, sent):
    challenge = make_challenge(squad, sam, start_date=TODAY)
    join(challenge, aarav, run)
    Membership.objects.filter(user=aarav).delete()

    sent.do(lambda: client_for(aarav).post(reverse("habit-checkins", args=[run.pk]), {}, format="json"))

    [(ids, data)] = sent.progress()
    assert aarav.pk in ids and sam.pk in ids


# --- Results ----------------------------------------------------------------------------


def run_results(monkeypatch, moment):
    set_now(monkeypatch, moment)
    out = StringIO()
    call_command("finish_challenges", stdout=out)
    return out.getvalue()


def kathmandu(day, hour=0, minute=30):
    """`day` at hour:minute in Kathmandu, as UTC."""
    local = datetime(day.year, day.month, day.day, hour, minute)
    return (local - timedelta(hours=5, minutes=45)).replace(tzinfo=dt_timezone.utc)


@pytest.fixture
def finished_week(squad, sam, aarav, read, run):
    """A 5-day challenge from 16 to 20 Nov, goal 4 days. Sam did 4, Aarav 2."""
    challenge = make_challenge(squad, sam, start_date=date(2026, 11, 16), days=5, goal_days=4)
    join(challenge, sam, read)
    join(challenge, aarav, run)
    check_in(read, *(date(2026, 11, d) for d in (16, 17, 18, 20)))
    check_in(run, date(2026, 11, 16), date(2026, 11, 19))
    return challenge


def test_no_result_until_the_day_after_the_last_day_is_over(monkeypatch, finished_week):
    """The last day (20 Nov) can still be ticked off on 21 Nov, like any yesterday."""
    output = run_results(monkeypatch, kathmandu(date(2026, 11, 21), 23, 50))

    assert output.strip() == "Decided 0 challenge result(s)."
    assert not Participant.objects.filter(completed__isnull=False).exists()


def test_results_are_decided_and_people_are_told(monkeypatch, finished_week, sam, aarav):
    output = run_results(monkeypatch, kathmandu(date(2026, 11, 22)))

    assert output.strip() == "Decided 2 challenge result(s)."
    results = {p.user.username: (p.completed, p.days_done) for p in Participant.objects.all()}
    assert results == {"sam": (True, 4), "aarav": (False, 2)}
    finished_week.refresh_from_db()
    assert finished_week.finished_at is not None

    sam_item = client_for(sam).get(reverse("notifications")).data["results"][0]
    assert sam_item["type"] == "challenge_ended"
    assert sam_item["actor"] is None  # from the app
    assert sam_item["text"] == "You completed “Read”: 4 of 5 days 🎉"
    assert sam_item["link"] == f"/challenges/{finished_week.pk}"
    aarav_item = client_for(aarav).get(reverse("notifications")).data["results"][0]
    assert aarav_item["text"] == "“Read” has ended: you did 2 of the 4 days you aimed for."


def test_a_result_is_decided_once_and_then_fixed(monkeypatch, finished_week, sam, read):
    run_results(monkeypatch, kathmandu(date(2026, 11, 22)))
    check_in(read, date(2026, 11, 19))  # e.g. added by an admin later

    assert run_results(monkeypatch, kathmandu(date(2026, 11, 23))).strip() == (
        "Decided 0 challenge result(s)."
    )
    data = client_for(sam).get(detail_url(finished_week.pk)).data
    assert data["me"] == {
        "habit": {"id": read.pk, "name": "Read", "icon": "📚"},
        "progress": 4,
        "completed": True,
    }
    assert Notification.objects.filter(kind="challenge_ended").count() == 2


def test_results_follow_each_persons_time_zone(monkeypatch, squad, sam, read, db):
    """At 00:30 on 22 Nov in Kathmandu it's still 21 Nov in New York."""
    ny = make_user("ny", tz="America/New_York")
    Membership.objects.create(squad=squad, user=ny)
    walk = make_habit(monkeypatch, ny, "Walk")
    challenge = make_challenge(squad, sam, start_date=date(2026, 11, 16), days=5)
    join(challenge, sam, read)
    join(challenge, ny, walk)

    run_results(monkeypatch, kathmandu(date(2026, 11, 22)))

    decided = {p.user.username: p.completed for p in Participant.objects.all()}
    assert decided == {"sam": False, "ny": None}
    challenge.refresh_from_db()
    assert challenge.finished_at is None  # still waiting for New York


def test_a_challenge_nobody_joined_finishes_quietly(monkeypatch, squad, sam):
    challenge = make_challenge(squad, sam, start_date=date(2026, 11, 1), days=5)

    run_results(monkeypatch, NOW)

    challenge.refresh_from_db()
    assert challenge.finished_at == NOW
    assert not Notification.objects.exists()


def test_a_result_notification_is_pushed_too(monkeypatch, settings, finished_week):
    settings.VAPID_PUBLIC_KEY = "public"
    settings.VAPID_PRIVATE_KEY = "private"
    with mock.patch("push.services.send_after_save") as push:
        run_results(monkeypatch, kathmandu(date(2026, 11, 22)))

    bodies = sorted(call.args[1]["body"] for call in push.call_args_list)
    assert bodies[0].startswith("You completed “Read”")


def test_services_status_rules():
    challenge = Challenge(start_date=date(2026, 11, 20), days=3, goal_days=3)

    assert services.status_for(challenge, date(2026, 11, 19)) == "upcoming"
    assert services.status_for(challenge, date(2026, 11, 22)) == "active"
    assert services.status_for(challenge, date(2026, 11, 23)) == "finished"
    assert services.can_join(challenge, date(2026, 11, 20))
    assert not services.can_leave(challenge, date(2026, 11, 20))
