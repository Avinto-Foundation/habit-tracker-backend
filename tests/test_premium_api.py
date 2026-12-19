"""Premium (eSewa, test mode only): plans, buying, confirming with eSewa, the free
limits, and the local stand-in for eSewa's test page (ESEWA_MODE=local).

eSewa is faked at the network level (requests.get), like in test_pledges_api.py, so
the real signing and checking code runs.
"""

import base64
import json
from datetime import datetime, timedelta
from datetime import timezone as dt_timezone
from unittest import mock
from urllib.parse import parse_qs, urlparse

import pytest
import requests
from django.contrib.auth import get_user_model
from django.core.checks import run_checks
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from friends.models import Friendship
from habits.models import Habit
from notifications.models import Notification
from payments import esewa
from payments.models import TestPayment
from premium import services
from premium.models import PremiumPayment
from squads.models import Membership, Squad

User = get_user_model()
PREMIUM = reverse("premium")
BUY = reverse("premium-buy")
VERIFY = reverse("premium-esewa-verify")
HABITS = reverse("habit-list")
SQUADS = reverse("squad-list")
NOW = datetime(2026, 12, 20, 6, 0, tzinfo=dt_timezone.utc)


@pytest.fixture(autouse=True)
def frozen_clock(monkeypatch):
    monkeypatch.setattr(timezone, "now", lambda: NOW)


def make_user(username, **fields):
    return User.objects.create_user(
        email=f"{username}@example.com",
        username=username,
        full_name=username.title(),
        password="x-Strong-pass-1",
        timezone="Asia/Kathmandu",
        **fields,
    )


@pytest.fixture
def sam(db):
    return make_user("sam")


def client_for(user):
    client = APIClient()
    client.force_authenticate(user)
    return client


class FakeEsewa:
    """Answers eSewa's status check with `answer` (or raises it), remembering calls."""

    def __init__(self):
        self.answer = {"status": "COMPLETE", "ref_id": "R1", "total_amount": 150.0}
        self.calls = []

    def get(self, url, params=None, timeout=None):
        self.calls.append((url, params))
        if isinstance(self.answer, Exception):
            raise self.answer
        answer = {"transaction_uuid": params["transaction_uuid"], **self.answer}
        response = mock.Mock(status_code=200)
        response.raise_for_status = lambda: None
        response.json = lambda: answer
        return response


@pytest.fixture
def fake_esewa(monkeypatch):
    fake = FakeEsewa()
    monkeypatch.setattr(esewa.requests, "get", fake.get)
    return fake


def buy(user, plan="monthly"):
    return client_for(user).post(BUY, {"plan": plan}, format="json")


def verify(user, uuid, data=None):
    body = {"transaction_uuid": uuid} if data is None else {"transaction_uuid": uuid, "data": data}
    return client_for(user).post(VERIFY, body, format="json")


def pay(user, fake_esewa, plan="monthly"):
    """Buy a plan and have eSewa say it's paid. Returns the verify response."""
    response = buy(user, plan)
    payment = response.data["payment"]
    fake_esewa.answer = {"status": "COMPLETE", "ref_id": "R1", "total_amount": float(payment["amount"])}
    uuid = payment["transaction_uuid"]
    return verify(user, uuid, esewa.return_data(uuid, payment["amount"], "R1"))


def make_habits(user, count, archived=False):
    for number in range(count):
        Habit.objects.create(owner=user, name=f"Habit {number}", archived=archived)


def new_habit(user):
    return client_for(user).post(HABITS, {"name": "One more", "schedule_type": "daily"}, format="json")


def new_squad(user, name="Runners"):
    return client_for(user).post(SQUADS, {"name": name}, format="json")


def make_squads(user, count):
    for number in range(count):
        squad = Squad.objects.create(name=f"Squad {number}", owner=user)
        Membership.objects.create(squad=squad, user=user)


# --- My plan --------------------------------------------------------------------------


def test_everyone_starts_free_with_limits_and_the_plans(sam):
    make_habits(sam, 2)
    make_habits(sam, 3, archived=True)  # archived ones don't count

    data = client_for(sam).get(PREMIUM).data

    assert data["is_premium"] is False
    assert data["premium_until"] is None
    assert data["limits"] == {"habits": {"used": 2, "limit": 5}, "squads": {"used": 0, "limit": 2}}
    assert data["free_limits"] == {"habits": 5, "squads": 2}
    assert data["plans"] == [
        {"key": "monthly", "name": "Monthly", "amount": 150, "days": 30},
        {"key": "yearly", "name": "Yearly", "amount": 1500, "days": 365},
    ]


def test_me_says_whether_im_premium(sam):
    data = client_for(sam).get(reverse("me")).data
    assert (data["is_premium"], data["premium_until"]) == (False, None)

    sam.premium_until = NOW + timedelta(days=3)
    sam.save()

    assert client_for(sam).get(reverse("me")).data["is_premium"] is True


def test_premium_needs_login(db):
    assert APIClient().get(PREMIUM).status_code == 401
    assert APIClient().post(BUY, {"plan": "monthly"}).status_code == 401


# --- Buying ---------------------------------------------------------------------------


def test_buying_gives_a_signed_esewa_form(sam):
    response = buy(sam, "yearly")

    assert response.status_code == 201
    payment = response.data["payment"]
    assert (payment["plan"], payment["amount"], payment["days"], payment["status"]) == (
        "yearly",
        1500,
        365,
        "pending",
    )
    form = response.data["esewa"]
    assert form["url"] == "https://rc-epay.esewa.com.np/api/epay/main/v2/form"
    fields = form["fields"]
    uuid = payment["transaction_uuid"]
    assert (fields["total_amount"], fields["transaction_uuid"]) == ("1500", uuid)
    assert fields["success_url"] == f"http://localhost:5173/premium/{uuid}/done"
    assert fields["failure_url"] == f"http://localhost:5173/premium/{uuid}/failed"
    assert fields["signature"] == esewa.signed(fields, fields["signed_field_names"])


def test_an_unknown_plan_is_refused(sam):
    assert buy(sam, "forever").status_code == 400


def test_a_new_attempt_drops_unfinished_ones(sam):
    buy(sam)
    buy(sam, "yearly")

    assert list(PremiumPayment.objects.values_list("plan", "status")) == [("yearly", "pending")]


def test_paying_makes_you_premium_for_the_plans_days(sam, fake_esewa):
    response = pay(sam, fake_esewa)

    assert response.status_code == 200
    assert response.data["payment"]["status"] == "paid"
    assert response.data["is_premium"] is True
    sam.refresh_from_db()
    assert sam.premium_until == NOW + timedelta(days=30)
    payment = PremiumPayment.objects.get()
    assert (payment.esewa_ref, payment.paid_at, payment.premium_until) == (
        "R1",
        NOW,
        NOW + timedelta(days=30),
    )
    # eSewa was asked about this payment and amount.
    [(url, params)] = fake_esewa.calls
    assert url == "https://rc.esewa.com.np/api/epay/transaction/status/"
    assert (params["transaction_uuid"], params["total_amount"]) == (payment.transaction_uuid, 150)


def test_paying_sends_a_premium_notification(sam, fake_esewa):
    pay(sam, fake_esewa)

    [item] = client_for(sam).get(reverse("notifications")).data["results"]
    assert item["type"] == "premium_started"
    assert item["actor"] is None
    # 30 days from 20 Dec 06:00 UTC is 19 Jan, in Kathmandu too.
    assert item["text"] == "⭐ You're Premium until 19 Jan 2027. Thank you!"
    assert item["link"] == "/premium"


def test_buying_again_adds_to_the_end_date(sam, fake_esewa):
    sam.premium_until = NOW + timedelta(days=10)
    sam.save()

    pay(sam, fake_esewa, "yearly")

    sam.refresh_from_db()
    assert sam.premium_until == NOW + timedelta(days=10 + 365)


def test_after_premium_ended_it_starts_again_from_now(sam, fake_esewa):
    sam.premium_until = NOW - timedelta(days=5)
    sam.save()

    pay(sam, fake_esewa)

    sam.refresh_from_db()
    assert sam.premium_until == NOW + timedelta(days=30)


def test_verifying_twice_doesnt_add_twice(sam, fake_esewa):
    response = pay(sam, fake_esewa)
    uuid = response.data["payment"]["transaction_uuid"]
    fake_esewa.calls.clear()

    again = verify(sam, uuid)

    assert again.data["payment"]["status"] == "paid"
    assert fake_esewa.calls == []
    sam.refresh_from_db()
    assert sam.premium_until == NOW + timedelta(days=30)


def test_fake_return_data_is_refused(sam, fake_esewa):
    uuid = buy(sam).data["payment"]["transaction_uuid"]
    data = esewa.return_data(uuid, 150, "R1")
    values = json.loads(base64.b64decode(data))
    values["total_amount"] = "1.0"  # changed after signing
    tampered = base64.b64encode(json.dumps(values).encode()).decode()

    response = verify(sam, uuid, tampered)

    assert response.status_code == 400
    assert fake_esewa.calls == []
    assert PremiumPayment.objects.get().status == "pending"


def test_return_data_for_another_payment_is_refused(sam, fake_esewa):
    uuid = buy(sam).data["payment"]["transaction_uuid"]

    response = verify(sam, uuid, esewa.return_data("HSP-someone-else", 150, "R1"))

    assert response.status_code == 400


def test_only_esewas_check_makes_it_paid(sam, fake_esewa):
    uuid = buy(sam).data["payment"]["transaction_uuid"]
    fake_esewa.answer = {"status": "NOT_FOUND", "total_amount": 150.0}

    response = verify(sam, uuid, esewa.return_data(uuid, 150, "R1"))

    assert response.data["payment"]["status"] == "failed"
    assert response.data["is_premium"] is False


@pytest.mark.parametrize(
    "answer, expected",
    [
        ({"status": "COMPLETE", "total_amount": 15.0}, "failed"),  # wrong amount
        ({"status": "CANCELED", "total_amount": 150.0}, "failed"),
        ({"status": "PENDING", "total_amount": 150.0}, "pending"),
        ({"status": "AMBIGUOUS", "total_amount": 150.0}, "pending"),
    ],
)
def test_esewas_answer_decides_the_status(sam, fake_esewa, answer, expected):
    uuid = buy(sam).data["payment"]["transaction_uuid"]
    fake_esewa.answer = answer

    response = verify(sam, uuid)

    assert response.data["payment"]["status"] == expected
    sam.refresh_from_db()
    assert sam.premium_until is None


def test_esewa_being_down_keeps_it_pending(sam, fake_esewa):
    uuid = buy(sam).data["payment"]["transaction_uuid"]
    fake_esewa.answer = requests.ConnectionError("down")

    response = verify(sam, uuid)

    assert response.status_code == 503
    assert PremiumPayment.objects.get().status == "pending"


def test_only_your_own_payments(sam, fake_esewa):
    uuid = buy(sam).data["payment"]["transaction_uuid"]

    assert verify(make_user("aarav"), uuid).status_code == 404


def test_waiting_payments_are_checked_later_and_given_up_on(sam, fake_esewa, monkeypatch):
    paid = buy(sam).data["payment"]["transaction_uuid"]
    PremiumPayment.objects.update(created_at=NOW - timedelta(days=3))
    # Not dropped by the next attempt: it's someone else's.
    old = buy(make_user("aarav")).data["payment"]["transaction_uuid"]
    PremiumPayment.objects.filter(transaction_uuid=old).update(created_at=NOW - timedelta(days=3))

    def answer(url, params=None, timeout=None):
        status = "COMPLETE" if params["transaction_uuid"] == paid else "PENDING"
        response = mock.Mock(status_code=200)
        response.raise_for_status = lambda: None
        response.json = lambda: {"status": status, "ref_id": "R9", "total_amount": 150.0}
        return response

    monkeypatch.setattr(esewa.requests, "get", answer)

    assert services.check_pending() == 2
    assert PremiumPayment.objects.get(transaction_uuid=paid).status == "paid"
    assert PremiumPayment.objects.get(transaction_uuid=old).status == "failed"
    sam.refresh_from_db()
    assert sam.is_premium


# --- The free limits ------------------------------------------------------------------


def test_free_plan_has_five_active_habits(sam):
    make_habits(sam, 4)
    make_habits(sam, 2, archived=True)
    assert new_habit(sam).status_code == 201

    response = new_habit(sam)

    assert response.status_code == 403
    assert response.data["code"] == "premium_required"
    assert "up to 5 active habits" in response.data["detail"]
    assert Habit.objects.filter(owner=sam, archived=False).count() == 5


def test_premium_has_no_habit_limit(sam):
    sam.premium_until = NOW + timedelta(days=1)
    sam.save()
    make_habits(sam, 8)

    assert new_habit(sam).status_code == 201
    assert client_for(sam).get(PREMIUM).data["limits"]["habits"] == {"used": 9, "limit": None}


def test_nothing_is_taken_away_when_premium_ends(sam):
    sam.premium_until = NOW - timedelta(seconds=1)  # just ended
    sam.save()
    make_habits(sam, 8)

    assert len(client_for(sam).get(HABITS).data) == 8
    assert new_habit(sam).status_code == 403  # only adding more is blocked


def test_unarchiving_counts_as_adding(sam):
    make_habits(sam, 5)
    archived = Habit.objects.create(owner=sam, name="Old", archived=True)
    url = reverse("habit-detail", args=[archived.pk])

    assert client_for(sam).patch(url, {"archived": False}, format="json").status_code == 403
    # Other changes to an archived habit are fine.
    assert client_for(sam).patch(url, {"name": "Older"}, format="json").status_code == 200
    archived.refresh_from_db()
    assert archived.archived is True


def test_free_plan_can_create_two_squads(sam):
    make_squads(sam, 1)
    assert new_squad(sam).status_code == 201

    response = new_squad(sam, "Readers")

    assert response.status_code == 403
    assert response.data["code"] == "premium_required"
    assert Squad.objects.filter(owner=sam).count() == 2


def test_squads_you_only_joined_dont_count(sam):
    other = make_user("aarav")
    for number in range(3):
        squad = Squad.objects.create(name=f"Theirs {number}", owner=other)
        Membership.objects.create(squad=squad, user=sam)

    assert new_squad(sam).status_code == 201


def test_premium_can_create_more_squads(sam):
    sam.premium_until = NOW + timedelta(days=1)
    sam.save()
    make_squads(sam, 2)

    assert new_squad(sam).status_code == 201


# --- Profiles -------------------------------------------------------------------------


def test_profiles_show_premium(sam):
    aarav = make_user("aarav", premium_until=NOW + timedelta(days=5))
    Friendship.objects.create(
        from_user=sam, to_user=aarav, status=Friendship.Status.ACCEPTED, accepted_at=NOW
    )

    assert client_for(sam).get(reverse("user-profile", args=["aarav"])).data["is_premium"] is True
    assert client_for(sam).get(reverse("user-profile", args=["sam"])).data["is_premium"] is False


# --- The local stand-in for eSewa (ESEWA_MODE=local) --------------------------------------


@pytest.fixture
def local_mode(settings):
    settings.ESEWA_MODE = "local"


def post_form(path, fields):
    return APIClient().post(path, fields)  # a normal HTML form post, no login


def test_local_mode_sends_the_form_to_our_test_page(sam, local_mode):
    response = buy(sam)

    assert response.data["esewa"]["url"] == "http://testserver/api/payments/test-esewa/"


def test_the_test_page_shows_the_payment(sam, local_mode):
    fields = buy(sam).data["esewa"]["fields"]

    response = post_form(reverse("test-esewa"), fields)

    assert response.status_code == 200
    page = response.content.decode()
    assert "Pretend eSewa" in page
    assert "Test mode: no real money" in page
    assert "Pay Rs 150" in page
    assert '<html lang="en">' in page


def test_the_test_page_refuses_changed_forms(sam, local_mode):
    fields = buy(sam).data["esewa"]["fields"]

    cheaper = {**fields, "total_amount": "1"}
    assert post_form(reverse("test-esewa-pay"), cheaper).status_code == 400
    elsewhere = {**fields, "success_url": "https://evil.example/steal"}
    assert post_form(reverse("test-esewa-pay"), elsewhere).status_code == 400
    assert not TestPayment.objects.exists()


def test_paying_on_the_test_page_works_end_to_end(sam, local_mode):
    response = buy(sam)
    uuid = response.data["payment"]["transaction_uuid"]

    paid = post_form(reverse("test-esewa-pay"), response.data["esewa"]["fields"])

    assert paid.status_code == 302
    location = urlparse(paid["Location"])
    assert f"http://localhost:5173{location.path}" == f"http://localhost:5173/premium/{uuid}/done"
    data = parse_qs(location.query)["data"][0]
    # The app then checks it the normal way: the status comes from TestPayment.
    checked = verify(sam, uuid, data)
    assert checked.data["payment"]["status"] == "paid"
    assert checked.data["payment"]["amount"] == 150
    assert TestPayment.objects.get().transaction_uuid == uuid
    sam.refresh_from_db()
    assert sam.is_premium


def test_cancelling_on_the_test_page(sam, local_mode):
    response = buy(sam)
    uuid = response.data["payment"]["transaction_uuid"]

    cancelled = post_form(reverse("test-esewa-cancel"), response.data["esewa"]["fields"])

    assert cancelled["Location"] == f"http://localhost:5173/premium/{uuid}/failed"
    assert verify(sam, uuid).data["payment"]["status"] == "failed"  # NOT_FOUND


def test_the_test_page_is_off_in_sandbox_mode(sam):
    fields = buy(sam).data["esewa"]["fields"]

    assert post_form(reverse("test-esewa"), fields).status_code == 404
    assert post_form(reverse("test-esewa-pay"), fields).status_code == 404


def test_local_mode_needs_debug(settings):
    settings.ESEWA_MODE = "local"
    settings.DEBUG = False

    assert [e.id for e in run_checks() if e.id.startswith("payments.")] == ["payments.E003"]

    settings.DEBUG = True
    assert not [e for e in run_checks() if e.id.startswith("payments.")]


def test_an_unknown_mode_is_refused(settings):
    settings.ESEWA_MODE = "live"

    assert "payments.E002" in [e.id for e in run_checks()]
