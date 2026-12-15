"""Live updates: WebSocket tickets, connecting, and who receives which event."""

from datetime import date, datetime, timedelta, timezone as dt_timezone
from unittest import mock

import pytest
from asgiref.sync import async_to_sync, sync_to_async
from channels.testing import WebsocketCommunicator
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework.throttling import ScopedRateThrottle

from config.asgi import application
from friends.models import Friendship
from habits.models import Habit
from squads.models import Membership, Squad

# These tests are about other notifications: no badge notifications in the way.
pytestmark = pytest.mark.usefixtures("no_badges")

User = get_user_model()
TICKET = reverse("ws-ticket")
NOW = datetime(2026, 11, 20, 6, 0, tzinfo=dt_timezone.utc)
TODAY = date(2026, 11, 20)
LONG_AGO = datetime(2026, 11, 1, 6, 0, tzinfo=dt_timezone.utc)
FRONTEND = [(b"origin", b"http://localhost:5173")]
NO_REACTIONS = {"fire": 0, "clap": 0, "strong": 0, "heart": 0}


@pytest.fixture(autouse=True)
def frozen_clock(monkeypatch):
    set_now(monkeypatch, NOW)


@pytest.fixture(autouse=True)
def keep_test_connection(monkeypatch):
    """Channels closes "old" database connections around each database call, which is
    right in a real server. But each test runs inside one transaction that's rolled
    back at the end, so that would close the test's own connection mid-test."""
    monkeypatch.setattr("channels.db.close_old_connections", lambda: None)


def set_now(monkeypatch, moment):
    monkeypatch.setattr(timezone, "now", lambda: moment)


def make_user(username, **fields):
    return User.objects.create_user(
        email=f"{username}@example.com",
        username=username,
        full_name=username.title(),
        password="x-Strong-pass-1",
        timezone="Asia/Kathmandu",
        **fields,
    )


def make_habit(monkeypatch, owner, **fields):
    set_now(monkeypatch, LONG_AGO)
    habit = Habit.objects.create(owner=owner, name=fields.pop("name", "Run"), **fields)
    set_now(monkeypatch, NOW)
    return habit


def client_for(user):
    client = APIClient()
    client.force_authenticate(user)
    return client


def befriend(a, b):
    Friendship.objects.create(
        from_user=a, to_user=b, status=Friendship.Status.ACCEPTED, accepted_at=NOW
    )


def ticket_for(user):
    response = client_for(user).post(TICKET)
    assert response.status_code == 200, response.data
    return response.data["ticket"]


def run(scenario):
    """Run an async test body (WebSockets are async) from a normal test."""
    async_to_sync(scenario)()


async def open_socket(ticket, headers=FRONTEND):
    socket = WebsocketCommunicator(application, f"/ws/?ticket={ticket}", headers=headers)
    connected, _ = await socket.connect()
    assert connected
    return socket


async def connect(user):
    """A logged-in socket for `user`."""
    return await open_socket(await sync_to_async(ticket_for)(user))


async def closed_with(socket):
    message = await socket.receive_output(timeout=1)
    assert message["type"] == "websocket.close"
    return message.get("code")


@pytest.fixture
def act(django_capture_on_commit_callbacks):
    """Do something through the API (sync) from an async test, as if the request had
    really finished: events waiting for the save are sent."""

    async def do(action):
        def wrapped():
            with django_capture_on_commit_callbacks(execute=True):
                return action()

        return await sync_to_async(wrapped)()

    return do


@pytest.fixture
def sam(db):
    return make_user("sam")


@pytest.fixture
def aarav(db):
    return make_user("aarav")


@pytest.fixture
def maya(db):
    return make_user("maya")


@pytest.fixture
def run_habit(monkeypatch, aarav):
    return make_habit(monkeypatch, aarav)


def check_in(habit, day=None):
    body = {"date": day.isoformat()} if day else {}
    response = client_for(habit.owner).post(
        reverse("habit-checkins", args=[habit.id]), body, format="json"
    )
    assert response.status_code in (200, 201), response.data
    return response


# --- Tickets ----------------------------------------------------------------------


def test_ticket_works_for_30_seconds(sam):
    response = client_for(sam).post(TICKET)

    assert response.status_code == 200
    assert len(response.data["ticket"]) >= 30
    assert response.data["expires_at"] == "2026-11-20T06:00:30Z"


def test_each_ticket_is_different(sam):
    assert ticket_for(sam) != ticket_for(sam)


def test_ticket_needs_login(db):
    assert APIClient().post(TICKET).status_code == 401


def test_tickets_are_rate_limited(monkeypatch, sam):
    monkeypatch.setitem(ScopedRateThrottle.THROTTLE_RATES, "ws_ticket", "2/hour")
    ticket_for(sam)
    ticket_for(sam)

    assert client_for(sam).post(TICKET).status_code == 429


# --- Connecting -------------------------------------------------------------------


def test_connect_and_ping(sam):
    async def scenario():
        socket = await connect(sam)
        await socket.send_json_to({"type": "ping"})
        assert await socket.receive_json_from(timeout=1) == {"type": "pong"}
        await socket.disconnect()

    run(scenario)


def test_other_messages_are_ignored(sam):
    async def scenario():
        socket = await connect(sam)
        await socket.send_json_to({"type": "hello"})
        assert await socket.receive_nothing(timeout=0.1)
        await socket.disconnect()

    run(scenario)


@pytest.mark.parametrize("ticket", ["", "made-up"])
def test_no_or_wrong_ticket_is_closed_with_4401(db, ticket):
    async def scenario():
        socket = await open_socket(ticket)
        assert await closed_with(socket) == 4401

    run(scenario)


def test_a_ticket_works_only_once(sam):
    ticket = ticket_for(sam)

    async def scenario():
        first = await open_socket(ticket)
        second = await open_socket(ticket)
        assert await closed_with(second) == 4401
        await first.send_json_to({"type": "ping"})
        assert await first.receive_json_from(timeout=1) == {"type": "pong"}
        await first.disconnect()

    run(scenario)


def test_an_old_ticket_is_refused(monkeypatch, sam):
    ticket = ticket_for(sam)
    set_now(monkeypatch, NOW + timedelta(seconds=31))

    async def scenario():
        assert await closed_with(await open_socket(ticket)) == 4401

    run(scenario)


def test_a_deactivated_account_is_refused(sam):
    ticket = ticket_for(sam)
    sam.is_active = False
    sam.save()

    async def scenario():
        assert await closed_with(await open_socket(ticket)) == 4401

    run(scenario)


def test_other_websites_cannot_connect(sam):
    ticket = ticket_for(sam)

    async def scenario():
        socket = WebsocketCommunicator(
            application, f"/ws/?ticket={ticket}", headers=[(b"origin", b"https://evil.example")]
        )
        connected, _ = await socket.connect()
        assert not connected

    run(scenario)


# --- New check-ins ----------------------------------------------------------------


def test_check_in_reaches_me_friends_and_squad_mates(sam, aarav, maya, run_habit, act):
    befriend(sam, aarav)
    squad = Squad.objects.create(name="Runners", owner=maya)
    Membership.objects.create(squad=squad, user=maya)
    Membership.objects.create(squad=squad, user=aarav)
    stranger = make_user("nira")

    async def scenario():
        sockets = {user.username: await connect(user) for user in (sam, aarav, maya, stranger)}
        await act(lambda: check_in(run_habit))

        for name in ("sam", "aarav", "maya"):
            message = await sockets[name].receive_json_from(timeout=1)
            assert message["type"] == "feed.created"
            item = message["data"]
            assert item["user"]["username"] == "aarav"
            assert item["habit"]["name"] == "Run"
            assert item["date"] == "2026-11-20"
            assert item["reactions"] == NO_REACTIONS
            assert item["my_reaction"] is None
            assert "note" not in item and "email" not in item["user"]
        assert await sockets["nira"].receive_nothing(timeout=0.1)
        for socket in sockets.values():
            await socket.disconnect()

    run(scenario)


def test_private_habits_are_not_sent(monkeypatch, sam, aarav, act):
    befriend(sam, aarav)
    journal = make_habit(monkeypatch, aarav, name="Journal", visibility=Habit.Visibility.PRIVATE)

    async def scenario():
        socket = await connect(sam)
        await act(lambda: check_in(journal))
        assert await socket.receive_nothing(timeout=0.1)
        await socket.disconnect()

    run(scenario)


def test_checking_in_again_sends_nothing(sam, aarav, run_habit, act):
    befriend(sam, aarav)
    check_in(run_habit)

    async def scenario():
        socket = await connect(sam)
        response = await act(lambda: check_in(run_habit))
        assert response.status_code == 200
        assert await socket.receive_nothing(timeout=0.1)
        await socket.disconnect()

    run(scenario)


def test_nobody_listening_is_fine(sam, aarav, run_habit, django_capture_on_commit_callbacks):
    befriend(sam, aarav)

    with django_capture_on_commit_callbacks(execute=True) as callbacks:
        response = check_in(run_habit)

    assert response.status_code == 201
    assert len(callbacks) == 1  # the live update was sent (to nobody)


def test_undo_check_in_sends_its_id(sam, aarav, run_habit, act):
    befriend(sam, aarav)
    check_in(run_habit)
    item_id = run_habit.activities.get().pk

    async def scenario():
        socket = await connect(sam)
        await act(
            lambda: client_for(aarav).delete(
                reverse("habit-checkin-detail", args=[run_habit.id, TODAY.isoformat()])
            )
        )
        assert await socket.receive_json_from(timeout=1) == {
            "type": "feed.deleted",
            "data": {"id": item_id},
        }
        await socket.disconnect()

    run(scenario)


# --- Reactions --------------------------------------------------------------------


def test_reactions_send_new_counts(sam, aarav, maya, run_habit, act):
    befriend(sam, aarav)
    befriend(maya, aarav)
    check_in(run_habit)
    item = run_habit.activities.get()
    url = reverse("feed-reaction", args=[item.pk])

    async def scenario():
        aarav_socket = await connect(aarav)
        maya_socket = await connect(maya)

        await act(lambda: client_for(sam).put(url, {"emoji": "fire"}, format="json"))
        for socket in (aarav_socket, maya_socket):
            assert await socket.receive_json_from(timeout=1) == {
                "type": "reactions.updated",
                "data": {"id": item.pk, "reactions": {**NO_REACTIONS, "fire": 1}},
            }

        await act(lambda: client_for(sam).delete(url))
        message = await maya_socket.receive_json_from(timeout=1)
        assert message["data"]["reactions"] == NO_REACTIONS

        await aarav_socket.disconnect()
        await maya_socket.disconnect()

    run(scenario)


def test_removing_no_reaction_sends_nothing(sam, aarav, run_habit, act):
    befriend(sam, aarav)
    check_in(run_habit)
    url = reverse("feed-reaction", args=[run_habit.activities.get().pk])

    async def scenario():
        socket = await connect(aarav)
        await act(lambda: client_for(sam).delete(url))
        assert await socket.receive_nothing(timeout=0.1)
        await socket.disconnect()

    run(scenario)


# --- Nudges -----------------------------------------------------------------------


def test_nudge_reaches_only_the_person_nudged(sam, aarav, maya, run_habit, act):
    befriend(sam, aarav)
    befriend(sam, maya)

    async def scenario():
        aarav_socket = await connect(aarav)
        maya_socket = await connect(maya)

        await act(
            lambda: client_for(sam).post(
                reverse("nudges"), {"username": "aarav", "message": "you_got_this"}, format="json"
            )
        )

        message = await aarav_socket.receive_json_from(timeout=1)
        assert message["type"] == "nudge.received"
        assert message["data"]["sender"]["username"] == "sam"
        assert message["data"]["message_text"] == "You've got this!"
        assert await maya_socket.receive_nothing(timeout=0.1)
        await aarav_socket.disconnect()
        await maya_socket.disconnect()

    run(scenario)


# --- When sending fails -----------------------------------------------------------


def test_a_broken_live_layer_never_breaks_the_request(
    sam, aarav, run_habit, django_capture_on_commit_callbacks
):
    befriend(sam, aarav)
    broken = mock.Mock()
    broken.group_send = mock.AsyncMock(side_effect=ConnectionError("Redis is down"))

    with mock.patch("live.events.get_channel_layer", return_value=broken):
        with django_capture_on_commit_callbacks(execute=True):
            response = check_in(run_habit)

    assert response.status_code == 201
    assert run_habit.checkins.count() == 1
