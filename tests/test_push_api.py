"""Browser push notifications: saving devices, sending on notifications and reminders,
cleaning up expired devices, and staying out of the way when push is off."""

import json
from datetime import date, datetime, timezone as dt_timezone
from io import StringIO
from unittest import mock

import pytest
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.management import call_command
from django.urls import reverse
from django.utils import timezone
from py_vapid import Vapid01, b64urldecode
from pywebpush import WebPushException
from rest_framework.test import APIClient
from rest_framework.throttling import ScopedRateThrottle

from habits.models import Habit
from push import services
from push.models import PushSubscription

# These tests are about other notifications: no badge notifications in the way.
pytestmark = pytest.mark.usefixtures("no_badges")

User = get_user_model()
PUBLIC_KEY = reverse("push-public-key")
SUBSCRIPTIONS = reverse("push-subscriptions")
REQUESTS = reverse("friend-requests")

# 20:00 in Kathmandu (UTC+5:45) on Friday 20 Nov 2026: the default reminder time.
KTM_8PM = datetime(2026, 11, 20, 14, 15, tzinfo=dt_timezone.utc)
LONG_AGO = datetime(2026, 11, 1, 6, 0, tzinfo=dt_timezone.utc)
TODAY = date(2026, 11, 20)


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


def device(n=1):
    """What a browser's `subscription.toJSON()` looks like."""
    return {
        "endpoint": f"https://fcm.googleapis.com/fcm/send/device-{n}",
        "expirationTime": None,
        "keys": {"p256dh": f"BPublicKey{n}", "auth": f"auth{n}"},
    }


def save_device(user, n=1):
    PushSubscription.objects.create(
        user=user,
        endpoint=device(n)["endpoint"],
        p256dh=device(n)["keys"]["p256dh"],
        auth=device(n)["keys"]["auth"],
    )


def push_failure(status):
    return WebPushException("push failed", response=mock.Mock(status_code=status))


@pytest.fixture
def push_on(settings):
    settings.VAPID_PUBLIC_KEY = "BPublic-test-key"
    settings.VAPID_PRIVATE_KEY = "private-test-key"
    settings.VAPID_SUBJECT = "mailto:admin@example.com"


@pytest.fixture
def webpush(monkeypatch):
    """Records pushes instead of sending them (to Google, Mozilla, …)."""
    sent = mock.Mock(return_value=None)
    monkeypatch.setattr(services, "webpush", sent)
    return sent


def pushed(webpush):
    """(endpoint, payload) for every push sent."""
    return [
        (call.args[0]["endpoint"], json.loads(call.kwargs["data"]))
        for call in webpush.call_args_list
    ]


@pytest.fixture
def sam(db):
    return make_user("sam", "Sam Adhikari")


@pytest.fixture
def aarav(db):
    return make_user("aarav", "Aarav Shrestha")


# --- The public key ------------------------------------------------------------


def test_public_key_when_push_is_on(push_on, sam):
    response = client_for(sam).get(PUBLIC_KEY)

    assert response.status_code == 200
    assert response.data == {"enabled": True, "public_key": "BPublic-test-key"}


def test_push_is_off_without_keys(sam):
    response = client_for(sam).get(PUBLIC_KEY)

    assert response.data == {"enabled": False, "public_key": None}


def test_public_key_needs_login(push_on, db):
    assert APIClient().get(PUBLIC_KEY).status_code == 401


# --- Saving and removing a device ---------------------------------------------------


def test_save_a_device(push_on, sam):
    response = client_for(sam).post(
        SUBSCRIPTIONS, device(), format="json", HTTP_USER_AGENT="Chrome on Windows"
    )

    assert response.status_code == 201
    saved = PushSubscription.objects.get()
    assert saved.user == sam
    assert saved.endpoint == device()["endpoint"]
    assert (saved.p256dh, saved.auth) == ("BPublicKey1", "auth1")
    assert saved.user_agent == "Chrome on Windows"


def test_several_devices_and_saving_again_updates(push_on, sam):
    client = client_for(sam)
    client.post(SUBSCRIPTIONS, device(1), format="json")
    client.post(SUBSCRIPTIONS, device(2), format="json")
    changed = device(1)
    changed["keys"]["auth"] = "new-auth"

    assert client.post(SUBSCRIPTIONS, changed, format="json").status_code == 201

    assert PushSubscription.objects.count() == 2
    assert PushSubscription.objects.get(endpoint=device(1)["endpoint"]).auth == "new-auth"


def test_a_shared_browser_belongs_to_whoever_turned_push_on_last(push_on, sam, aarav):
    """Sam logs out and Aarav logs in on the same browser: Sam's pushes must not go there."""
    client_for(sam).post(SUBSCRIPTIONS, device(), format="json")

    client_for(aarav).post(SUBSCRIPTIONS, device(), format="json")

    assert PushSubscription.objects.get().user == aarav


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"endpoint": "https://push.example.com/1"},
        {"endpoint": "not a url", "keys": {"p256dh": "a", "auth": "b"}},
        {"endpoint": "http://push.example.com/1", "keys": {"p256dh": "a", "auth": "b"}},
        {"endpoint": "https://push.example.com/1", "keys": {"p256dh": "a"}},
    ],
)
def test_bad_subscriptions_are_refused(push_on, sam, body):
    response = client_for(sam).post(SUBSCRIPTIONS, body, format="json")

    assert response.status_code == 400
    assert not PushSubscription.objects.exists()


def test_cannot_save_a_device_when_push_is_off(sam):
    response = client_for(sam).post(SUBSCRIPTIONS, device(), format="json")

    assert response.status_code == 503
    assert response.data["detail"] == "Push notifications aren't set up on this server."
    assert not PushSubscription.objects.exists()


def test_saving_needs_login(push_on, db):
    assert APIClient().post(SUBSCRIPTIONS, device(), format="json").status_code == 401


def test_saving_is_rate_limited(push_on, sam, monkeypatch):
    monkeypatch.setitem(ScopedRateThrottle.THROTTLE_RATES, "push_subscribe", "2/hour")
    client = client_for(sam)
    client.post(SUBSCRIPTIONS, device(1), format="json")
    client.post(SUBSCRIPTIONS, device(2), format="json")

    assert client.post(SUBSCRIPTIONS, device(3), format="json").status_code == 429


def test_remove_this_device(push_on, sam):
    save_device(sam, 1)
    save_device(sam, 2)

    response = client_for(sam).delete(
        SUBSCRIPTIONS, {"endpoint": device(1)["endpoint"]}, format="json"
    )

    assert response.status_code == 204
    assert list(PushSubscription.objects.values_list("endpoint", flat=True)) == [
        device(2)["endpoint"]
    ]


def test_cannot_remove_someone_elses_device(push_on, sam, aarav):
    save_device(aarav)

    response = client_for(sam).delete(SUBSCRIPTIONS, {"endpoint": device()["endpoint"]}, format="json")

    assert response.status_code == 204  # nothing to say: it isn't Sam's
    assert PushSubscription.objects.get().user == aarav


def test_removing_works_even_when_push_is_off(sam):
    save_device(sam)

    client_for(sam).delete(SUBSCRIPTIONS, {"endpoint": device()["endpoint"]}, format="json")

    assert not PushSubscription.objects.exists()


def test_removing_needs_an_endpoint(push_on, sam):
    assert client_for(sam).delete(SUBSCRIPTIONS, {}, format="json").status_code == 400


def test_devices_go_when_the_account_does(push_on, sam):
    save_device(sam)

    sam.delete()

    assert not PushSubscription.objects.exists()


# --- Pushes for notifications --------------------------------------------------


def send_friend_request(sender, receiver, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        response = client_for(sender).post(
            REQUESTS, {"username": receiver.username}, format="json"
        )
    assert response.status_code == 201, response.data
    return response.data["id"]


def test_a_new_notification_is_pushed_to_every_device(
    push_on, webpush, sam, aarav, django_capture_on_commit_callbacks
):
    save_device(aarav, 1)
    save_device(aarav, 2)
    save_device(sam, 3)  # the sender: gets nothing

    send_friend_request(sam, aarav, django_capture_on_commit_callbacks)

    sent = pushed(webpush)
    assert [endpoint for endpoint, _ in sent] == [device(1)["endpoint"], device(2)["endpoint"]]
    payload = sent[0][1]
    assert payload["title"] == "HabitSquad"
    assert payload["body"] == "Sam Adhikari sent you a friend request."
    assert payload["url"] == "/friends"
    assert payload["tag"].startswith("notification-")
    options = webpush.call_args.kwargs
    assert options["vapid_private_key"] == "private-test-key"
    assert options["vapid_claims"] == {"sub": "mailto:admin@example.com"}
    assert options["ttl"] == 24 * 60 * 60


def test_the_push_has_the_same_text_and_link_as_the_notification(
    push_on, webpush, sam, aarav, django_capture_on_commit_callbacks
):
    save_device(sam)
    request_id = send_friend_request(sam, aarav, django_capture_on_commit_callbacks)

    with django_capture_on_commit_callbacks(execute=True):
        client_for(aarav).post(reverse("friend-request-accept", args=[request_id]))

    _, payload = pushed(webpush)[-1]
    assert payload["body"] == "You and Aarav Shrestha are now friends."
    assert payload["url"] == "/people/aarav"


def test_nothing_is_pushed_before_the_change_is_saved(push_on, webpush, sam, aarav):
    save_device(aarav)

    with mock.patch("django.db.transaction.on_commit") as on_commit:
        client_for(sam).post(REQUESTS, {"username": "aarav"}, format="json")

    assert on_commit.called
    webpush.assert_not_called()


def test_nothing_is_pushed_when_push_is_off(webpush, sam, aarav, django_capture_on_commit_callbacks):
    save_device(aarav)

    send_friend_request(sam, aarav, django_capture_on_commit_callbacks)

    webpush.assert_not_called()


def test_people_without_devices_get_no_push(
    push_on, webpush, sam, aarav, django_capture_on_commit_callbacks
):
    send_friend_request(sam, aarav, django_capture_on_commit_callbacks)

    webpush.assert_not_called()


@pytest.mark.parametrize("status", [404, 410])
def test_expired_devices_are_removed(
    push_on, webpush, sam, aarav, django_capture_on_commit_callbacks, status
):
    save_device(aarav, 1)
    save_device(aarav, 2)
    webpush.side_effect = [push_failure(status), None]

    send_friend_request(sam, aarav, django_capture_on_commit_callbacks)

    assert list(PushSubscription.objects.values_list("endpoint", flat=True)) == [
        device(2)["endpoint"]
    ]


@pytest.mark.parametrize("error", [push_failure(500), push_failure(None), ConnectionError("down")])
def test_a_failed_push_keeps_the_device_and_never_breaks_the_request(
    push_on, webpush, sam, aarav, django_capture_on_commit_callbacks, error, caplog
):
    save_device(aarav)
    webpush.side_effect = error

    send_friend_request(sam, aarav, django_capture_on_commit_callbacks)  # still 201

    assert PushSubscription.objects.count() == 1
    assert "failed" in caplog.text


def test_pushes_are_sent_in_the_background_outside_tests(push_on, settings, webpush, sam):
    """In the app, sending happens on a worker thread so requests don't wait for it."""
    settings.PUSH_IN_BACKGROUND = True
    save_device(sam)

    with mock.patch.object(services._pool, "submit") as submit:
        services._send_in_background(sam.pk, services.message("Hi", "/", "t"))
        webpush.assert_not_called()  # not yet
        worker, *arguments = submit.call_args.args
        with mock.patch.object(services, "close_old_connections") as close:
            worker(*arguments)  # what the worker thread runs
        close.assert_called_once()  # it tidies up its own database connection

    assert len(pushed(webpush)) == 1


def test_send_now_counts_deliveries(push_on, webpush, sam):
    save_device(sam, 1)
    save_device(sam, 2)
    webpush.side_effect = [None, push_failure(410)]

    assert services.send_now(sam.pk, services.message("Hi", "/", "t")) == 1


# --- Pushes for the daily reminder ------------------------------------------------


def run_reminders(monkeypatch):
    monkeypatch.setattr(timezone, "now", lambda: KTM_8PM)
    call_command("send_reminders", stdout=StringIO())


def make_habit(monkeypatch, owner, name):
    monkeypatch.setattr(timezone, "now", lambda: LONG_AGO)
    return Habit.objects.create(owner=owner, name=name)


def test_the_reminder_is_pushed_too(push_on, webpush, sam, monkeypatch):
    for name in ["Read", "Run", "Stretch", "Journal"]:
        make_habit(monkeypatch, sam, name)
    save_device(sam)

    run_reminders(monkeypatch)

    assert len(mail.outbox) == 1
    [(endpoint, payload)] = pushed(webpush)
    assert endpoint == device()["endpoint"]
    assert payload == {
        "title": "HabitSquad",
        "body": "You still have 4 habits to do today: Read, Run, Stretch and 1 more",
        "url": "/",
        "tag": "reminder",
    }


def test_no_reminder_push_when_nothing_is_left_to_do(
    push_on, webpush, sam, monkeypatch
):
    save_device(sam)  # no habits left to do

    run_reminders(monkeypatch)

    webpush.assert_not_called()


def test_no_reminder_push_if_the_email_failed(push_on, webpush, sam, monkeypatch):
    """The email is tried again on the next run; pushing now would push twice."""
    make_habit(monkeypatch, sam, "Read")
    save_device(sam)

    with mock.patch("reminders.services.send_reminder", side_effect=OSError("mail down")):
        run_reminders(monkeypatch)

    webpush.assert_not_called()


def test_a_failed_reminder_push_still_counts_the_reminder_as_sent(
    push_on, webpush, sam, monkeypatch
):
    make_habit(monkeypatch, sam, "Read")
    save_device(sam)
    webpush.side_effect = ConnectionError("down")

    run_reminders(monkeypatch)

    assert len(mail.outbox) == 1
    assert sam.reminder_settings.last_checked_on == TODAY


# --- Making keys -----------------------------------------------------------------


def test_generate_vapid_keys_makes_a_working_pair():
    out = StringIO()

    call_command("generate_vapid_keys", stdout=out)

    lines = dict(
        line.split("=", 1) for line in out.getvalue().splitlines() if line.startswith("VAPID_")
    )
    public, private = lines["VAPID_PUBLIC_KEY"], lines["VAPID_PRIVATE_KEY"]
    assert len(b64urldecode(public.encode())) == 65  # what browsers expect
    vapid = Vapid01.from_string(private)  # what pywebpush does with it
    assert vapid.private_key is not None


def test_a_real_push_is_encrypted_and_signed_with_our_keys(settings, sam):
    """No fakes except the network: pywebpush encrypts for the browser's keys and
    signs with the keys from generate_vapid_keys."""
    import base64
    import os

    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    out = StringIO()
    call_command("generate_vapid_keys", stdout=out)
    keys = dict(line.split("=", 1) for line in out.getvalue().splitlines() if "=" in line)
    settings.VAPID_PUBLIC_KEY = keys["VAPID_PUBLIC_KEY"]
    settings.VAPID_PRIVATE_KEY = keys["VAPID_PRIVATE_KEY"]

    def b64(raw):
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()

    browser_key = ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    PushSubscription.objects.create(
        user=sam, endpoint="https://push.example.com/abc", p256dh=b64(browser_key), auth=b64(os.urandom(16))
    )

    with mock.patch("pywebpush.requests.post", return_value=mock.Mock(status_code=201)) as post:
        assert services.send_now(sam.pk, services.message("Hi", "/", "t")) == 1

    url = post.call_args.args[0]
    headers = post.call_args.kwargs["headers"]
    assert url == "https://push.example.com/abc"
    assert headers["content-encoding"] == "aes128gcm"
    assert headers["Authorization"].startswith("vapid t=")
    assert keys["VAPID_PUBLIC_KEY"] in headers["Authorization"]
    assert b"Hi" not in post.call_args.kwargs["data"]  # encrypted
