"""Pledges on challenges with eSewa (sandbox, test mode): starting a payment, checking
it with eSewa, paying back and forfeiting, and staying in test mode. The last part
runs the whole flow through our local test page (ESEWA_MODE=local).

eSewa is faked at the network level (requests.get), so the real signing and
checking code runs."""

import base64
import json
from datetime import date, datetime, timedelta, timezone as dt_timezone
from io import StringIO
from unittest import mock
from urllib.parse import parse_qs, urlparse

import pytest
import requests
from django.contrib.admin.sites import site
from django.contrib.auth import get_user_model
from django.core.checks import run_checks
from django.core.management import call_command
from django.test import RequestFactory
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework.throttling import ScopedRateThrottle

from challenges.models import Challenge, Participant
from habits.models import CheckIn, Habit
from payments import esewa
from payments.models import TestPayment
from pledges import services
from pledges.models import Pledge
from squads.models import Membership, Squad

User = get_user_model()
VERIFY = reverse("pledge-esewa-verify")
STATUS = Pledge.Status

# Friday 20 Nov 2026, 07:45 in Kathmandu.
NOW = datetime(2026, 11, 20, 2, 0, tzinfo=dt_timezone.utc)
TODAY = date(2026, 11, 20)
LONG_AGO = datetime(2026, 10, 1, 6, 0, tzinfo=dt_timezone.utc)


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


@pytest.fixture
def squad(sam, aarav):
    squad = Squad.objects.create(name="Readers", owner=sam)
    for user in (sam, aarav):
        Membership.objects.create(squad=squad, user=user)
    return squad


def make_habit(monkeypatch, owner, name="Read"):
    set_now(monkeypatch, LONG_AGO)
    habit = Habit.objects.create(owner=owner, name=name)
    set_now(monkeypatch, NOW)
    return habit


@pytest.fixture
def challenge(monkeypatch, squad, sam, aarav):
    """Starts tomorrow, 5 days, goal 4; Sam and Aarav are in it."""
    challenge = Challenge.objects.create(
        squad=squad,
        created_by=sam,
        name="Read every day",
        start_date=TODAY + timedelta(days=1),
        days=5,
        goal_days=4,
        cause=Challenge.Cause.CLEAN_WATER,
    )
    for user in (sam, aarav):
        Participant.objects.create(challenge=challenge, user=user, habit=make_habit(monkeypatch, user))
    return challenge


def pledge_url(challenge):
    return reverse("challenge-pledge", args=[challenge.pk])


def pledge(user, challenge, amount=500):
    return client_for(user).post(pledge_url(challenge), {"amount": amount}, format="json")


class FakeEsewa:
    """Plays eSewa's status check. `answer` is what it says (or an exception)."""

    def __init__(self):
        self.answer = {"status": "COMPLETE", "ref_id": "000AE01", "total_amount": 500.0}
        self.calls = []

    def get(self, url, params=None, timeout=None):
        self.calls.append((url, params))
        if isinstance(self.answer, Exception):
            raise self.answer
        answer = {"product_code": "EPAYTEST", "transaction_uuid": params["transaction_uuid"], **self.answer}
        response = mock.Mock(status_code=200)
        response.raise_for_status = lambda: None
        response.json = lambda: answer
        return response


@pytest.fixture
def fake_esewa(monkeypatch):
    fake = FakeEsewa()
    monkeypatch.setattr(esewa.requests, "get", fake.get)
    return fake


def return_data(transaction_uuid, total="500.0", status="COMPLETE", tamper=False):
    """What eSewa puts in `?data=` on the success page (signed like eSewa does)."""
    values = {
        "transaction_code": "000AE01",
        "status": status,
        "total_amount": total,
        "transaction_uuid": transaction_uuid,
        "product_code": "EPAYTEST",
        "signed_field_names": "transaction_code,status,total_amount,transaction_uuid,product_code,signed_field_names",
    }
    values["signature"] = esewa.signed(values, values["signed_field_names"])
    if tamper:
        values["total_amount"] = "5.0"
    return base64.b64encode(json.dumps(values).encode()).decode()


def paid_pledge(user, challenge, fake_esewa, amount=500):
    uuid = pledge(user, challenge, amount).data["pledge"]["transaction_uuid"]
    fake_esewa.answer = {"status": "COMPLETE", "ref_id": "R1", "total_amount": float(amount)}
    response = client_for(user).post(VERIFY, {"transaction_uuid": uuid, "data": return_data(uuid, f"{amount}.0")}, format="json")
    assert response.data["pledge"]["status"] == "paid", response.data
    return Pledge.objects.get(transaction_uuid=uuid)


# --- Signing -----------------------------------------------------------------------


def test_the_signature_matches_esewas_documented_example():
    """The example in eSewa's ePay v2 developer docs (sandbox key)."""
    message = "total_amount=110,transaction_uuid=241028,product_code=EPAYTEST"

    assert esewa.sign(message) == "i94zsd3oXF6ZsSr/kGqT4sSzYQzjj1W/waxjWyRwaME="


# --- Starting a pledge ---------------------------------------------------------------


def test_pledging_gives_a_signed_esewa_form(settings, challenge, sam):
    settings.FRONTEND_URL = "http://localhost:5173"

    response = pledge(sam, challenge, 500)

    assert response.status_code == 201, response.data
    saved = Pledge.objects.get()
    assert (saved.status, saved.amount, saved.user, saved.challenge_name) == (
        "pending",
        500,
        sam,
        "Read every day",
    )
    assert response.data["pledge"]["status"] == "pending"
    form = response.data["esewa"]
    assert form["url"] == "https://rc-epay.esewa.com.np/api/epay/main/v2/form"
    fields = form["fields"]
    uuid = saved.transaction_uuid
    assert fields["transaction_uuid"] == uuid and uuid.startswith("HS-")
    assert (fields["amount"], fields["tax_amount"], fields["total_amount"]) == ("500", "0", "500")
    assert fields["product_code"] == "EPAYTEST"
    assert fields["success_url"] == f"http://localhost:5173/pledges/{uuid}/done"
    assert fields["failure_url"] == f"http://localhost:5173/pledges/{uuid}/failed"
    assert fields["signed_field_names"] == "total_amount,transaction_uuid,product_code"
    assert fields["signature"] == esewa.sign(
        f"total_amount=500,transaction_uuid={uuid},product_code=EPAYTEST"
    )


@pytest.mark.parametrize("amount", [99, 5001, "lots", None])
def test_the_amount_must_be_100_to_5000_rupees(challenge, sam, amount):
    response = pledge(sam, challenge, amount)

    assert response.status_code == 400
    assert "amount" in response.data
    assert not Pledge.objects.exists()


def test_only_people_in_the_challenge_can_pledge(monkeypatch, challenge, squad, db):
    nisha = make_user("nisha")
    Membership.objects.create(squad=squad, user=nisha)

    response = pledge(nisha, challenge)

    assert response.status_code == 400
    assert response.data["detail"] == "Join the challenge first, then pledge."


def test_outsiders_get_a_404(challenge, db):
    assert pledge(make_user("outsider"), challenge).status_code == 404


def test_too_late_once_it_has_started(challenge, sam):
    Challenge.objects.filter(pk=challenge.pk).update(start_date=TODAY - timedelta(days=1))

    response = pledge(sam, challenge)

    assert response.status_code == 400
    assert response.data["detail"] == "It has started, so it's too late to pledge."


def test_pledging_on_the_start_day_is_fine(challenge, sam):
    Challenge.objects.filter(pk=challenge.pk).update(start_date=TODAY)

    assert pledge(sam, challenge).status_code == 201


def test_trying_again_replaces_an_unfinished_payment(challenge, sam):
    first = pledge(sam, challenge, 500).data["pledge"]["transaction_uuid"]

    second = pledge(sam, challenge, 800).data["pledge"]["transaction_uuid"]

    assert first != second
    assert list(Pledge.objects.values_list("transaction_uuid", "amount")) == [(second, 800)]


def test_only_one_paid_pledge(challenge, sam, fake_esewa):
    paid_pledge(sam, challenge, fake_esewa)

    response = pledge(sam, challenge)

    assert response.status_code == 400
    assert response.data["detail"] == "You've already pledged on this challenge."


def test_pledging_is_rate_limited(challenge, sam, monkeypatch):
    monkeypatch.setitem(ScopedRateThrottle.THROTTLE_RATES, "pledge", "2/hour")
    pledge(sam, challenge)
    pledge(sam, challenge)

    assert pledge(sam, challenge).status_code == 429


# --- Checking the payment with eSewa ----------------------------------------------------


def verify(user, uuid, data=None):
    body = {"transaction_uuid": uuid} if data is None else {"transaction_uuid": uuid, "data": data}
    return client_for(user).post(VERIFY, body, format="json")


def test_a_payment_counts_once_esewa_confirms_it(challenge, sam, fake_esewa):
    uuid = pledge(sam, challenge).data["pledge"]["transaction_uuid"]

    response = verify(sam, uuid, return_data(uuid))

    assert response.status_code == 200
    assert response.data["pledge"]["status"] == "paid"
    assert response.data["pledge"]["status_label"] == "Paid"
    assert response.data["challenge"] == challenge.pk
    saved = Pledge.objects.get()
    assert (saved.status, saved.esewa_ref, saved.paid_at) == ("paid", "000AE01", NOW)
    [(url, params)] = fake_esewa.calls
    assert url == "https://rc.esewa.com.np/api/epay/transaction/status/"
    assert params == {"product_code": "EPAYTEST", "total_amount": 500, "transaction_uuid": uuid}


def test_forged_return_data_is_refused_without_asking_esewa(challenge, sam, fake_esewa):
    uuid = pledge(sam, challenge).data["pledge"]["transaction_uuid"]

    for data in (return_data(uuid, tamper=True), "not-base64!", return_data("HS-someone-else")):
        response = verify(sam, uuid, data)
        assert response.status_code == 400
        assert response.data["detail"] == (
            "That payment answer isn't from eSewa or isn't for this pledge."
        )

    assert fake_esewa.calls == []
    assert Pledge.objects.get().status == "pending"


def test_genuine_looking_data_alone_isnt_enough(challenge, sam, fake_esewa):
    """eSewa's status check has the last word."""
    uuid = pledge(sam, challenge).data["pledge"]["transaction_uuid"]
    fake_esewa.answer = {"status": "NOT_FOUND", "total_amount": 500.0}

    response = verify(sam, uuid, return_data(uuid))

    assert response.data["pledge"]["status"] == "failed"


@pytest.mark.parametrize(
    "answer, expected",
    [
        ({"status": "NOT_FOUND"}, "failed"),
        ({"status": "CANCELED"}, "failed"),
        ({"status": "PENDING"}, "pending"),
        ({"status": "AMBIGUOUS"}, "pending"),
        ({"status": "COMPLETE", "ref_id": "X", "total_amount": "1,000.0"}, "failed"),  # wrong amount
        ({"status": "COMPLETE", "ref_id": "X", "total_amount": "500.0"}, "paid"),
    ],
)
def test_after_the_failure_page_esewa_decides(challenge, sam, fake_esewa, answer, expected):
    uuid = pledge(sam, challenge).data["pledge"]["transaction_uuid"]
    fake_esewa.answer = answer

    response = verify(sam, uuid)  # no data on the failure page

    assert response.status_code == 200
    assert response.data["pledge"]["status"] == expected


def test_when_esewa_cant_be_reached_it_stays_pending(challenge, sam, fake_esewa):
    uuid = pledge(sam, challenge).data["pledge"]["transaction_uuid"]
    fake_esewa.answer = requests.ConnectionError("down")

    response = verify(sam, uuid, return_data(uuid))

    assert response.status_code == 503
    assert "We couldn't reach eSewa" in response.data["detail"]
    assert Pledge.objects.get().status == "pending"


def test_checking_again_doesnt_ask_esewa_twice(challenge, sam, fake_esewa):
    saved = paid_pledge(sam, challenge, fake_esewa)
    fake_esewa.calls.clear()

    response = verify(sam, saved.transaction_uuid, return_data(saved.transaction_uuid))

    assert response.data["pledge"]["status"] == "paid"
    assert fake_esewa.calls == []


def test_only_my_own_pledges(challenge, sam, aarav, fake_esewa):
    uuid = pledge(sam, challenge).data["pledge"]["transaction_uuid"]

    assert verify(aarav, uuid).status_code == 404
    assert APIClient().post(VERIFY, {"transaction_uuid": uuid}, format="json").status_code == 401


# --- On the challenge -----------------------------------------------------------------


def test_the_challenge_shows_pledges_and_the_total(challenge, sam, aarav, fake_esewa):
    paid_pledge(sam, challenge, fake_esewa, 500)
    pledge(aarav, challenge, 300)  # not paid yet: doesn't count

    sams = client_for(sam).get(reverse("challenge-detail", args=[challenge.pk])).data
    aaravs = client_for(aarav).get(reverse("challenge-detail", args=[challenge.pk])).data

    assert (sams["cause"], sams["cause_label"]) == ("clean_water", "Clean water")
    assert sams["total_pledged"] == 500
    assert {p["user"]["username"]: p["pledged"] for p in sams["participants"]} == {
        "sam": 500,
        "aarav": None,
    }
    assert sams["my_pledge"]["status"] == "paid"
    assert sams["can_pledge"] is False
    assert aaravs["my_pledge"]["status"] == "pending"
    assert aaravs["can_pledge"] is True


def test_my_pledge_endpoint(challenge, sam):
    assert client_for(sam).get(pledge_url(challenge)).data is None
    pledge(sam, challenge, 700)

    assert client_for(sam).get(pledge_url(challenge)).data["amount"] == 700


def test_the_creator_picks_the_cause(squad, sam):
    response = client_for(sam).post(
        reverse("squad-challenges", args=[squad.pk]),
        {"name": "Run", "start_date": "2026-11-21", "days": 7, "cause": "trees"},
        format="json",
    )

    assert response.data["cause"] == "trees"
    assert response.data["cause_label"] == "Planting trees"


# --- Paying back and forfeiting ------------------------------------------------------------


def decide(monkeypatch, challenge):
    """Move the challenge into the past and decide the results (Sam did 4 days, Aarav 0)."""
    start = date(2026, 11, 10)
    Challenge.objects.filter(pk=challenge.pk).update(start_date=start)
    sams_habit = Participant.objects.get(challenge=challenge, user__username="sam").habit
    for day in range(4):
        CheckIn.objects.create(habit=sams_habit, date=start + timedelta(days=day))
    call_command("finish_challenges", stdout=StringIO())


def test_completing_means_paid_back_and_missing_means_forfeited(
    monkeypatch, challenge, sam, aarav, fake_esewa
):
    paid_pledge(sam, challenge, fake_esewa, 500)
    paid_pledge(aarav, challenge, fake_esewa, 1000)

    decide(monkeypatch, challenge)

    statuses = {p.user.username: p.status for p in Pledge.objects.all()}
    assert statuses == {"sam": "refund_due", "aarav": "forfeited"}
    assert result_text(sam).endswith("🎉 Your Rs 500 will be paid back.")
    assert result_text(aarav).endswith("Your Rs 1,000 goes to Clean water.")


def result_text(user):
    """The text of `user`'s "challenge ended" notification."""
    items = client_for(user).get(reverse("notifications")).data["results"]
    return next(item["text"] for item in items if item["type"] == "challenge_ended")


def test_leaving_before_the_start_means_paid_back(challenge, aarav, fake_esewa):
    paid_pledge(aarav, challenge, fake_esewa)

    client_for(aarav).post(reverse("challenge-leave", args=[challenge.pk]))

    saved = Pledge.objects.get()
    assert (saved.status, saved.settled_at) == ("refund_due", NOW)


def test_cancelling_pays_everyone_back_and_keeps_the_records(challenge, sam, aarav, fake_esewa):
    paid_pledge(sam, challenge, fake_esewa)
    pledge(aarav, challenge)  # never paid

    client_for(sam).delete(reverse("challenge-detail", args=[challenge.pk]))

    statuses = {p.user.username: (p.status, p.challenge_id, p.challenge_name) for p in Pledge.objects.all()}
    assert statuses == {
        "sam": ("refund_due", None, "Read every day"),
        "aarav": ("failed", None, "Read every day"),
    }


def test_deleting_the_squad_pays_everyone_back(challenge, squad, sam, fake_esewa):
    paid_pledge(sam, challenge, fake_esewa)

    client_for(sam).delete(reverse("squad-detail", args=[squad.pk]))

    assert Pledge.objects.get().status == "refund_due"


def test_leaving_the_squad_before_the_start_pays_back(challenge, squad, aarav, fake_esewa):
    paid_pledge(aarav, challenge, fake_esewa)

    client_for(aarav).post(reverse("squad-leave", args=[squad.pk]))

    assert Pledge.objects.get().status == "refund_due"


def test_a_decided_pledge_isnt_changed_when_the_challenge_goes_later(
    monkeypatch, challenge, aarav, fake_esewa
):
    paid_pledge(aarav, challenge, fake_esewa)
    decide(monkeypatch, challenge)

    Challenge.objects.filter(pk=challenge.pk).delete()

    assert Pledge.objects.get().status == "forfeited"


# --- Leaving and joining again (issue #65) ---------------------------------------------


def leave_and_rejoin(user, challenge):
    """Leave the challenge, then join again with the same habit."""
    habit = Participant.objects.get(challenge=challenge, user=user).habit_id
    client_for(user).post(reverse("challenge-leave", args=[challenge.pk]))
    return client_for(user).post(
        reverse("challenge-join", args=[challenge.pk]), {"habit": habit}, format="json"
    )


def test_rejoining_before_the_start_puts_the_pledge_back_in_play(
    monkeypatch, challenge, sam, aarav, fake_esewa
):
    paid_pledge(aarav, challenge, fake_esewa, 500)

    response = leave_and_rejoin(aarav, challenge)

    assert response.status_code == 201, response.data
    saved = Pledge.objects.get()
    assert (saved.status, saved.settled_at) == ("paid", None)
    assert response.data["my_pledge"]["status"] == "paid"
    assert response.data["can_pledge"] is False  # still one pledge each
    assert response.data["total_pledged"] == 500
    # ... and the result decides it like anyone else's (Aarav did 0 days).
    decide(monkeypatch, challenge)
    assert Pledge.objects.get().status == "forfeited"


def test_rejoining_is_refused_once_the_money_was_paid_back(challenge, aarav, fake_esewa):
    paid_pledge(aarav, challenge, fake_esewa)
    habit = Participant.objects.get(challenge=challenge, user=aarav).habit_id
    client_for(aarav).post(reverse("challenge-leave", args=[challenge.pk]))
    services.mark_refunded(Pledge.objects.all())

    response = client_for(aarav).post(
        reverse("challenge-join", args=[challenge.pk]), {"habit": habit}, format="json"
    )

    assert response.status_code == 400
    assert response.data["detail"] == (
        "You left this challenge and your pledge was paid back, so you can't join it again."
    )
    assert not Participant.objects.filter(challenge=challenge, user=aarav).exists()
    assert Pledge.objects.get().status == "refunded"


def test_leaving_and_rejoining_without_a_pledge_is_fine(challenge, aarav):
    response = leave_and_rejoin(aarav, challenge)

    assert response.status_code == 201
    assert response.data["can_pledge"] is True


def test_a_failed_payment_doesnt_stop_rejoining(challenge, aarav):
    pledge(aarav, challenge)
    Pledge.objects.update(status=STATUS.FAILED)

    assert leave_and_rejoin(aarav, challenge).status_code == 201
    assert Pledge.objects.get().status == "failed"


def test_the_total_leaves_out_people_who_left(challenge, sam, aarav, fake_esewa):
    paid_pledge(sam, challenge, fake_esewa, 500)
    paid_pledge(aarav, challenge, fake_esewa, 1000)

    client_for(aarav).post(reverse("challenge-leave", args=[challenge.pk]))

    shown = client_for(sam).get(reverse("challenge-detail", args=[challenge.pk])).data
    assert shown["total_pledged"] == 500
    listed = client_for(sam).get(reverse("squad-challenges", args=[challenge.squad_id])).data
    listed = listed["results"] if isinstance(listed, dict) else listed
    assert next(c for c in listed if c["id"] == challenge.pk)["total_pledged"] == 500
    assert Pledge.objects.get(user=aarav).status == "refund_due"


# --- Payments that were never checked ------------------------------------------------------


def test_check_pledges_sorts_out_waiting_payments(monkeypatch, challenge, sam, aarav, fake_esewa):
    pledge(sam, challenge, 500)
    pledge(aarav, challenge, 500)
    Pledge.objects.filter(user=aarav).update(created_at=NOW - timedelta(days=3))
    fake_esewa.answer = {"status": "PENDING"}
    out = StringIO()

    call_command("check_pledges", stdout=out)

    assert out.getvalue().strip() == "Sorted out 1 waiting pledge payment(s)."
    statuses = {p.user.username: p.status for p in Pledge.objects.all()}
    assert statuses == {"sam": "pending", "aarav": "failed"}  # given up after 2 days


def test_a_late_confirmation_for_someone_who_left_is_paid_back(challenge, aarav, fake_esewa):
    uuid = pledge(aarav, challenge).data["pledge"]["transaction_uuid"]
    client_for(aarav).post(reverse("challenge-leave", args=[challenge.pk]))

    call_command("check_pledges", stdout=StringIO())

    assert Pledge.objects.get(transaction_uuid=uuid).status == "refund_due"


def test_check_pledges_skips_payments_when_esewa_is_down(challenge, sam, fake_esewa):
    pledge(sam, challenge)
    fake_esewa.answer = requests.Timeout("slow")

    call_command("check_pledges", stdout=StringIO())

    assert Pledge.objects.get().status == "pending"


# --- Admin and test mode --------------------------------------------------------------------


def test_admin_marks_refunds_done(monkeypatch, challenge, sam, aarav, fake_esewa):
    admin_user = make_user("boss")
    admin_user.is_staff = admin_user.is_superuser = True
    admin_user.save()
    paid_pledge(sam, challenge, fake_esewa)
    paid_pledge(aarav, challenge, fake_esewa)
    decide(monkeypatch, challenge)  # Sam: refund due, Aarav: forfeited
    admin = site._registry[Pledge]
    request = RequestFactory().post("/")
    request.user = admin_user

    with mock.patch.object(admin, "message_user"):
        admin.mark_refunded(request, Pledge.objects.all())

    statuses = {p.user.username: (p.status, p.refunded_at) for p in Pledge.objects.all()}
    assert statuses == {"sam": ("refunded", NOW), "aarav": ("forfeited", None)}
    assert admin.has_add_permission(request) is False


@pytest.mark.parametrize(
    "setting, url",
    [
        ("ESEWA_FORM_URL", "https://epay.esewa.com.np/api/epay/main/v2/form"),
        ("ESEWA_STATUS_URL", "https://esewa.com.np/api/epay/transaction/status/"),
        ("ESEWA_FORM_URL", "http://rc-epay.esewa.com.np/api/epay/main/v2/form"),
    ],
)
def test_real_esewa_addresses_are_refused(settings, setting, url):
    setattr(settings, setting, url)

    errors = [e for e in run_checks() if e.id == "payments.E001"]

    assert len(errors) == 1
    assert "test mode only" in errors[0].msg


def test_the_sandbox_passes_the_check():
    assert not [e for e in run_checks() if e.id == "payments.E001"]


# --- The whole flow on the local test page (ESEWA_MODE=local) -----------------------------


@pytest.fixture
def local_mode(settings):
    settings.ESEWA_MODE = "local"


def post_form(path, fields):
    return APIClient().post(path, fields)  # a normal HTML form post, no login


def pay_locally(user, challenge, amount=500):
    """Pledge, press "Pay" on the test page, come back and verify. Returns the answer."""
    started = pledge(user, challenge, amount)
    assert started.status_code == 201, started.data
    uuid = started.data["pledge"]["transaction_uuid"]
    paid = post_form(reverse("test-esewa-pay"), started.data["esewa"]["fields"])
    location = urlparse(paid["Location"])
    assert location.path == f"/pledges/{uuid}/done"
    data = parse_qs(location.query)["data"][0]
    return client_for(user).post(VERIFY, {"transaction_uuid": uuid, "data": data}, format="json")


def test_local_mode_sends_the_pledge_form_to_our_test_page(challenge, sam, local_mode):
    response = pledge(sam, challenge)

    assert response.data["esewa"]["url"] == "http://testserver/api/payments/test-esewa/"
    page = post_form(reverse("test-esewa"), response.data["esewa"]["fields"]).content.decode()
    assert "Pay Rs 500" in page


def test_the_sandbox_form_address_is_unchanged(settings, challenge, sam):
    assert pledge(sam, challenge).data["esewa"]["url"] == settings.ESEWA_FORM_URL


def test_paying_on_the_test_page_then_the_challenge_decides(
    monkeypatch, challenge, sam, aarav, local_mode
):
    sams = pay_locally(sam, challenge, 500)
    aaravs = pay_locally(aarav, challenge, 1000)

    assert sams.data["pledge"]["status"] == "paid"
    assert aaravs.data["pledge"]["status"] == "paid"
    assert TestPayment.objects.count() == 2
    shown = client_for(sam).get(reverse("challenge-detail", args=[challenge.pk])).data
    assert shown["total_pledged"] == 1500

    decide(monkeypatch, challenge)  # Sam did 4 of 5 days (goal 4), Aarav none

    statuses = {p.user.username: p.status for p in Pledge.objects.all()}
    assert statuses == {"sam": "refund_due", "aarav": "forfeited"}
    assert result_text(sam).endswith("🎉 Your Rs 500 will be paid back.")
    assert result_text(aarav).endswith("Your Rs 1,000 goes to Clean water.")


def test_cancelling_on_the_test_page_then_pledging_again(challenge, sam, local_mode):
    started = pledge(sam, challenge)
    uuid = started.data["pledge"]["transaction_uuid"]

    cancelled = post_form(reverse("test-esewa-cancel"), started.data["esewa"]["fields"])

    assert cancelled["Location"] == f"http://localhost:5173/pledges/{uuid}/failed"
    checked = client_for(sam).post(VERIFY, {"transaction_uuid": uuid}, format="json")
    assert checked.data["pledge"]["status"] == "failed"
    assert pay_locally(sam, challenge).data["pledge"]["status"] == "paid"


def test_leaving_after_paying_on_the_test_page_means_paid_back(challenge, aarav, local_mode):
    pay_locally(aarav, challenge)

    client_for(aarav).post(reverse("challenge-leave", args=[challenge.pk]))

    assert Pledge.objects.get().status == "refund_due"


def test_check_pledges_finds_test_page_payments_nobody_came_back_from(
    challenge, sam, aarav, local_mode
):
    paid = pledge(sam, challenge)
    post_form(reverse("test-esewa-pay"), paid.data["esewa"]["fields"])  # then closed the tab
    pledge(aarav, challenge)  # never paid
    Pledge.objects.filter(user=aarav).update(created_at=NOW - timedelta(days=3))

    call_command("check_pledges", stdout=StringIO())

    statuses = {p.user.username: p.status for p in Pledge.objects.all()}
    assert statuses == {"sam": "paid", "aarav": "failed"}
