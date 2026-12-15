"""In-app notifications: who gets what, read / unread, privacy, and the live events."""

from datetime import date, datetime, timedelta, timezone as dt_timezone
from unittest import mock

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from feed.models import Activity
from friends.models import Friendship, InviteLink
from habits.models import Habit
from notifications.models import Notification
from squads.models import Membership, Squad, SquadInvite

# These tests are about other notifications: no badge notifications in the way.
pytestmark = pytest.mark.usefixtures("no_badges")

User = get_user_model()
NOTIFICATIONS = reverse("notifications")
UNREAD = reverse("notifications-unread-count")
READ_ALL = reverse("notifications-read-all")
REQUESTS = reverse("friend-requests")

NOW = datetime(2026, 11, 20, 6, 0, tzinfo=dt_timezone.utc)
TODAY = date(2026, 11, 20)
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


def client_for(user):
    client = APIClient()
    client.force_authenticate(user)
    return client


def befriend(a, b):
    return Friendship.objects.create(
        from_user=a, to_user=b, status=Friendship.Status.ACCEPTED, accepted_at=NOW
    )


def make_habit(monkeypatch, owner, **fields):
    set_now(monkeypatch, LONG_AGO)
    habit = Habit.objects.create(owner=owner, name=fields.pop("name", "Run"), **fields)
    set_now(monkeypatch, NOW)
    return habit


def check_in(habit):
    response = client_for(habit.owner).post(reverse("habit-checkins", args=[habit.id]))
    assert response.status_code == 201, response.data
    return Activity.objects.get(checkin__habit=habit, checkin__date=TODAY)


def react(user, item, emoji="fire"):
    response = client_for(user).put(
        reverse("feed-reaction", args=[item.pk]), {"emoji": emoji}, format="json"
    )
    assert response.status_code == 200, response.data
    return response


def ask(sender, receiver):
    """`sender` sends `receiver` a friend request; returns the request's id."""
    response = client_for(sender).post(REQUESTS, {"username": receiver.username}, format="json")
    assert response.status_code == 201, response.data
    return response.data["id"]


def listed(user):
    response = client_for(user).get(NOTIFICATIONS)
    assert response.status_code == 200
    return response.data["results"]


def unread_count(user):
    return client_for(user).get(UNREAD).data["count"]


def make(recipient, actor, created_at=NOW, **fields):
    """A notification made directly (for list / read tests)."""
    friendship = Friendship.objects.create(from_user=actor, to_user=recipient)
    return Notification.objects.create(
        recipient=recipient,
        actor=actor,
        kind=Notification.Kind.FRIEND_REQUEST,
        friendship=friendship,
        created_at=created_at,
        **fields,
    )


@pytest.fixture
def sam(db):
    return make_user("sam", "Sam Adhikari")


@pytest.fixture
def aarav(db):
    return make_user("aarav", "Aarav Shrestha")


@pytest.fixture
def maya(db):
    return make_user("maya", "Maya Gurung")


class LiveEvents:
    """Records live events as (user_ids, event, data)."""

    def __init__(self, capture):
        self.calls = []
        self._capture = capture

    def record(self, user_ids, event, data):
        self.calls.append((sorted(set(user_ids)), event, data))

    def do(self, action):
        """Do something as if the request had really finished (events waiting for
        the save are sent)."""
        with self._capture(execute=True):
            return action()

    def named(self, name):
        return [(ids, data) for ids, event, data in self.calls if event == name]


@pytest.fixture
def sent(django_capture_on_commit_callbacks):
    events = LiveEvents(django_capture_on_commit_callbacks)
    with mock.patch("live.events.send_to", side_effect=events.record):
        yield events


# --- Friend requests --------------------------------------------------------------


def test_a_friend_request_notifies_the_person_asked(sam, aarav):
    ask(sam, aarav)

    [item] = listed(aarav)
    assert item["type"] == "friend_request"
    assert item["actor"]["username"] == "sam"
    assert item["text"] == "Sam Adhikari sent you a friend request."
    assert item["link"] == "/friends"
    assert item["read"] is False
    assert item["created_at"] == "2026-11-20T06:00:00Z"
    assert listed(sam) == []


@pytest.mark.parametrize("answer", ["cancel", "decline"])
def test_a_cancelled_or_declined_request_disappears_and_nobody_is_told(sam, aarav, answer):
    request_id = ask(sam, aarav)

    if answer == "cancel":
        client_for(sam).delete(reverse("friend-request", args=[request_id]))
    else:
        client_for(aarav).post(reverse("friend-request-decline", args=[request_id]))

    assert listed(aarav) == []
    assert listed(sam) == []


def test_accepting_tells_the_sender_and_removes_the_request(sam, aarav):
    request_id = ask(sam, aarav)

    client_for(aarav).post(reverse("friend-request-accept", args=[request_id]))

    assert listed(aarav) == []
    [item] = listed(sam)
    assert item["type"] == "friend_accepted"
    assert item["text"] == "You and Aarav Shrestha are now friends."
    assert item["link"] == "/people/aarav"


def test_asking_back_counts_as_accepting(sam, aarav):
    ask(sam, aarav)

    client_for(aarav).post(REQUESTS, {"username": "sam"}, format="json")

    assert listed(aarav) == []
    assert [item["type"] for item in listed(sam)] == ["friend_accepted"]


def test_unfriending_removes_the_friends_now_notification_silently(sam, aarav):
    request_id = ask(sam, aarav)
    client_for(aarav).post(reverse("friend-request-accept", args=[request_id]))

    client_for(aarav).delete(reverse("friend-detail", args=[request_id]))

    assert listed(sam) == []
    assert listed(aarav) == []


def test_signing_up_through_an_invite_link_notifies_the_new_user(sam):
    code = InviteLink.objects.create(user=sam).code
    response = APIClient().post(
        reverse("register"),
        {
            "full_name": "Nisha Rai",
            "username": "nisha",
            "email": "nisha@example.com",
            "password": "my-Strong-pass-1",
            "password_confirm": "my-Strong-pass-1",
            "invite_code": code,
        },
        format="json",
    )
    assert response.status_code == 201, response.data

    [item] = listed(User.objects.get(username="nisha"))
    assert item["text"] == "Sam Adhikari sent you a friend request."


def test_accepting_an_invite_link_tells_the_inviter(sam, aarav):
    code = InviteLink.objects.create(user=sam).code

    client_for(aarav).post(reverse("invite-accept", args=[code]))

    [item] = listed(sam)
    assert item["type"] == "friend_accepted"
    assert item["actor"]["username"] == "aarav"


def test_accepting_an_invite_link_when_already_friends_tells_nobody(sam, aarav):
    befriend(sam, aarav)
    code = InviteLink.objects.create(user=sam).code

    client_for(aarav).post(reverse("invite-accept", args=[code]))

    assert listed(sam) == []


# --- Squad invites ----------------------------------------------------------------


@pytest.fixture
def squad(sam):
    squad = Squad.objects.create(name="Morning runners", owner=sam)
    Membership.objects.create(squad=squad, user=sam)
    return squad


def invite(squad, user):
    response = client_for(squad.owner).post(
        reverse("squad-invites", args=[squad.pk]), {"username": user.username}, format="json"
    )
    assert response.status_code == 201, response.data
    return SquadInvite.objects.get(squad=squad, to_user=user)


def test_a_squad_invite_notifies_the_friend(sam, aarav, squad):
    befriend(sam, aarav)

    invite(squad, aarav)

    [item] = listed(aarav)
    assert item["type"] == "squad_invite"
    assert item["text"] == "Sam Adhikari invited you to join Morning runners."
    assert item["link"] == "/squads"


@pytest.mark.parametrize("answer", ["accept", "decline", "cancel"])
def test_an_answered_or_cancelled_squad_invite_disappears(sam, aarav, squad, answer):
    befriend(sam, aarav)
    pending = invite(squad, aarav)

    if answer == "cancel":
        client_for(sam).delete(reverse("squad-invite", args=[squad.pk, pending.pk]))
    else:
        client_for(aarav).post(reverse(f"squad-invite-{answer}", args=[pending.pk]))

    assert listed(aarav) == []
    assert listed(sam) == []  # declining is silent; accepting isn't a notification either


# --- Reactions --------------------------------------------------------------------


@pytest.fixture
def item(monkeypatch, sam, aarav):
    """Aarav's check-in on "Morning run", which Sam (a friend) can react to."""
    befriend(sam, aarav)
    return check_in(make_habit(monkeypatch, aarav, name="Morning run"))


def test_a_reaction_notifies_the_owner_of_the_check_in(sam, aarav, item):
    react(sam, item, "fire")

    [notification] = listed(aarav)
    assert notification["type"] == "reaction"
    assert notification["text"] == "Sam Adhikari reacted 🔥 to your check-in: Morning run"
    assert notification["link"] == "/feed"


def test_changing_the_emoji_changes_the_text_but_makes_no_new_one(sam, aarav, item):
    react(sam, item, "fire")
    client_for(aarav).post(READ_ALL)

    react(sam, item, "heart")

    [notification] = listed(aarav)
    assert notification["text"] == "Sam Adhikari reacted ❤️ to your check-in: Morning run"
    assert notification["read"] is True  # not "new" again


def test_removing_the_reaction_removes_the_notification(sam, aarav, item):
    react(sam, item)

    client_for(sam).delete(reverse("feed-reaction", args=[item.pk]))

    assert listed(aarav) == []


def test_undoing_the_check_in_removes_its_reaction_notifications(sam, aarav, item):
    react(sam, item)

    client_for(aarav).delete(reverse("habit-checkin-detail", args=[item.habit_id, TODAY.isoformat()]))

    assert listed(aarav) == []


# --- Nudges -----------------------------------------------------------------------


def test_a_nudge_notifies_the_person_nudged(monkeypatch, sam, aarav):
    befriend(sam, aarav)
    make_habit(monkeypatch, aarav)

    response = client_for(sam).post(
        reverse("nudges"), {"username": "aarav", "message": "keep_going"}, format="json"
    )
    assert response.status_code == 201, response.data

    [item] = listed(aarav)
    assert item["type"] == "nudge"
    assert item["text"] == "Sam Adhikari nudged you: “Keep going!”"
    assert item["link"] == "/"


# --- The list ---------------------------------------------------------------------


def test_newest_first_and_only_mine(sam, aarav, maya):
    older = make(sam, aarav, created_at=NOW - timedelta(hours=2))
    newer = make(sam, maya, created_at=NOW - timedelta(hours=1))
    make(aarav, maya)

    assert [item["id"] for item in listed(sam)] == [newer.pk, older.pk]


def test_twenty_at_a_time(sam):
    for number in range(23):
        make(sam, make_user(f"user{number}"), created_at=NOW - timedelta(minutes=number))

    first = client_for(sam).get(NOTIFICATIONS).data
    second = client_for(sam).get(first["next"]).data

    assert len(first["results"]) == 20
    assert len(second["results"]) == 3
    assert second["next"] is None


def test_older_than_30_days_is_hidden_and_not_counted(sam, aarav, maya):
    make(sam, aarav, created_at=NOW - timedelta(days=31))
    kept = make(sam, maya, created_at=NOW - timedelta(days=29))

    assert [item["id"] for item in listed(sam)] == [kept.pk]
    assert unread_count(sam) == 1


def test_notifications_from_deactivated_accounts_are_hidden(sam, aarav):
    make(sam, aarav)
    aarav.is_active = False
    aarav.save()

    assert listed(sam) == []
    assert unread_count(sam) == 0


def test_the_list_uses_a_fixed_number_of_queries(
    monkeypatch, sam, aarav, maya, django_assert_max_num_queries
):
    befriend(sam, aarav)
    befriend(sam, maya)
    squad = Squad.objects.create(name="Runners", owner=aarav)
    Membership.objects.create(squad=squad, user=aarav)
    invite(squad, sam)
    for friend in (aarav, maya):
        react(friend, check_in(make_habit(monkeypatch, sam, name=f"Habit {friend.username}")))
    ask(make_user("nisha"), sam)

    with django_assert_max_num_queries(4):  # login user, page, (no count: cursor)
        assert len(listed(sam)) == 4


# --- Read / unread ----------------------------------------------------------------


def test_unread_count_and_mark_one_read(sam, aarav, maya):
    first = make(sam, aarav)
    make(sam, maya)
    assert unread_count(sam) == 2

    response = client_for(sam).post(reverse("notification-read", args=[first.pk]))

    assert response.status_code == 204
    assert unread_count(sam) == 1
    first.refresh_from_db()
    assert first.read_at == NOW
    # Again: nothing changes.
    assert client_for(sam).post(reverse("notification-read", args=[first.pk])).status_code == 204


def test_someone_elses_notification_is_404(sam, aarav, maya):
    theirs = make(aarav, maya)

    response = client_for(sam).post(reverse("notification-read", args=[theirs.pk]))

    assert response.status_code == 404
    theirs.refresh_from_db()
    assert theirs.read_at is None


def test_mark_all_read_only_touches_mine(sam, aarav, maya):
    make(sam, aarav)
    make(sam, maya)
    theirs = make(aarav, maya)

    assert client_for(sam).post(READ_ALL).status_code == 204

    assert unread_count(sam) == 0
    assert all(item["read"] for item in listed(sam))
    theirs.refresh_from_db()
    assert theirs.read_at is None


@pytest.mark.parametrize(
    ("method", "name", "args"),
    [
        ("get", "notifications", []),
        ("get", "notifications-unread-count", []),
        ("post", "notifications-read-all", []),
        ("post", "notification-read", [1]),
    ],
)
def test_login_required(db, method, name, args):
    assert getattr(APIClient(), method)(reverse(name, args=args)).status_code == 401


# --- Live events ------------------------------------------------------------------


def test_a_new_notification_is_pushed_only_to_its_person(sam, aarav, sent):
    sent.do(lambda: ask(sam, aarav))

    [(user_ids, data)] = sent.named("notification.created")
    assert user_ids == [aarav.pk]
    assert data["type"] == "friend_request"
    assert data["text"] == "Sam Adhikari sent you a friend request."
    assert data["read"] is False


def test_a_reaction_sends_the_counts_first_then_the_notification(sam, aarav, item, sent):
    sent.do(lambda: react(sam, item))

    names = [event for _, event, _ in sent.calls]
    assert names == ["reactions.updated", "notification.created"]


def test_a_removed_notification_is_announced_with_whether_it_was_read(sam, aarav, item, sent):
    sent.do(lambda: react(sam, item))
    notification = Notification.objects.get(recipient=aarav)

    sent.do(lambda: client_for(sam).delete(reverse("feed-reaction", args=[item.pk])))

    assert sent.named("notification.deleted") == [
        ([aarav.pk], {"id": notification.pk, "read": False})
    ]


def test_marking_read_is_pushed_to_my_other_tabs(sam, aarav, maya, sent):
    first = make(sam, aarav)
    second = make(sam, maya)

    as_sam = client_for(sam)
    sent.do(lambda: as_sam.post(reverse("notification-read", args=[first.pk])))
    sent.do(lambda: as_sam.post(reverse("notification-read", args=[first.pk])))  # read already
    sent.do(lambda: as_sam.post(READ_ALL))
    sent.do(lambda: as_sam.post(READ_ALL))  # nothing left

    assert sent.named("notifications.read") == [
        ([sam.pk], {"ids": [first.pk]}),
        ([sam.pk], {"ids": [second.pk]}),
    ]


# --- Cleaning up ------------------------------------------------------------------


def test_delete_old_notifications_command(sam, aarav, maya, sent):
    make(sam, aarav, created_at=NOW - timedelta(days=31))
    kept = make(sam, maya, created_at=NOW - timedelta(days=29))

    sent.do(lambda: call_command("delete_old_notifications", stdout=mock.Mock()))

    assert list(Notification.objects.values_list("pk", flat=True)) == [kept.pk]
    assert sent.named("notification.deleted") == []  # old ones aren't announced


def test_never_a_notification_to_yourself(sam):
    from notifications import services

    assert services.notify(sam, sam, Notification.Kind.NUDGE) is None
    assert Notification.objects.count() == 0
