"""Daily reminder emails, their settings and unsubscribe links, and inviting by email."""

from datetime import date, datetime, time, timedelta, timezone as dt_timezone
from io import StringIO
from unittest import mock

import pytest
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.management import call_command
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework.throttling import ScopedRateThrottle

from habits.models import CheckIn, Habit
from reminders import services
from reminders.models import ReminderSettings

User = get_user_model()
SETTINGS = reverse("me-reminders")
INVITE_EMAIL = reverse("invite-link-email")

# Friday 20 Nov 2026. Kathmandu is UTC+5:45, so 20:00 there is 14:15 UTC.
TODAY = date(2026, 11, 20)
KTM_8PM = datetime(2026, 11, 20, 14, 15, tzinfo=dt_timezone.utc)
LONG_AGO = datetime(2026, 11, 1, 6, 0, tzinfo=dt_timezone.utc)


@pytest.fixture(autouse=True)
def frozen_clock(monkeypatch):
    set_now(monkeypatch, KTM_8PM)


def set_now(monkeypatch, moment):
    monkeypatch.setattr(timezone, "now", lambda: moment)


def make_user(username, tz="Asia/Kathmandu", **fields):
    return User.objects.create_user(
        email=f"{username}@example.com",
        username=username,
        full_name=fields.pop("full_name", username.title()),
        password="x-Strong-pass-1",
        timezone=tz,
        **fields,
    )


def make_habit(monkeypatch, owner, name="Read", **fields):
    set_now(monkeypatch, LONG_AGO)
    habit = Habit.objects.create(owner=owner, name=name, **fields)
    set_now(monkeypatch, KTM_8PM)
    return habit


def client_for(user):
    client = APIClient()
    client.force_authenticate(user)
    return client


def run_reminders(monkeypatch=None, at=None):
    """Run the job (as cron would), optionally at another moment."""
    if at is not None:
        set_now(monkeypatch, at)
    out = StringIO()
    call_command("send_reminders", stdout=out)
    return out.getvalue()


@pytest.fixture
def sam(db):
    return make_user("sam", full_name="Sam Adhikari")


@pytest.fixture
def read(monkeypatch, sam):
    return make_habit(monkeypatch, sam, "Read", icon="📚")


# --- Settings ---------------------------------------------------------------------


def test_new_accounts_have_reminders_on_at_8pm(sam):
    response = client_for(sam).get(SETTINGS)

    assert response.status_code == 200
    assert response.data == {"enabled": True, "time": "20:00"}
    assert not ReminderSettings.objects.exists()  # nothing saved until changed


def test_change_the_time_and_turn_off(sam):
    response = client_for(sam).patch(SETTINGS, {"time": "07:30"}, format="json")
    assert response.status_code == 200
    assert response.data == {"enabled": True, "time": "07:30"}

    response = client_for(sam).patch(SETTINGS, {"enabled": False}, format="json")
    assert response.data == {"enabled": False, "time": "07:30"}
    assert ReminderSettings.objects.get(user=sam).time == time(7, 30)


@pytest.mark.parametrize("value", ["07:10", "25:00", "soon", ""])
def test_times_must_be_quarter_hours(sam, value):
    response = client_for(sam).patch(SETTINGS, {"time": value}, format="json")

    assert response.status_code == 400
    assert "time" in response.data


def test_settings_need_login(db):
    assert APIClient().get(SETTINGS).status_code == 401
    assert APIClient().patch(SETTINGS, {"enabled": False}, format="json").status_code == 401


# --- Who gets a reminder ----------------------------------------------------------


def test_a_reminder_lists_the_habits_left_today(monkeypatch, sam, read):
    make_habit(monkeypatch, sam, "Run", icon="🏃")
    done = make_habit(monkeypatch, sam, "Meditate")
    CheckIn.objects.create(habit=done, date=TODAY)

    output = run_reminders()

    assert output.strip() == "Sent 1 reminder email(s)."
    [email] = mail.outbox
    assert email.to == ["sam@example.com"]
    assert email.subject == "You still have 2 habits to do today"
    assert "Hi Sam," in email.body
    assert "- 📚 Read" in email.body
    assert "- 🏃 Run" in email.body
    assert "Meditate" not in email.body
    assert "http://localhost:5173/" in email.body
    html, mime = email.alternatives[0]
    assert mime == "text/html"
    assert "📚 Read" in html


def test_one_habit_left_says_habit(sam, read):
    run_reminders()

    assert mail.outbox[0].subject == "You still have 1 habit to do today"


def test_nothing_is_sent_when_everything_is_done(sam, read):
    CheckIn.objects.create(habit=read, date=TODAY)

    assert run_reminders().strip() == "Sent 0 reminder email(s)."
    assert mail.outbox == []


def test_nothing_is_sent_when_nothing_is_due_today(monkeypatch, sam):
    make_habit(monkeypatch, sam, "Gym", schedule_type="weekdays", weekdays=[0])  # Mondays

    run_reminders()

    assert mail.outbox == []


def test_archived_habits_dont_count_but_private_ones_do(monkeypatch, sam):
    make_habit(monkeypatch, sam, "Old", archived=True)
    make_habit(monkeypatch, sam, "Secret", visibility="private")

    run_reminders()

    assert "Secret" in mail.outbox[0].body
    assert "Old" not in mail.outbox[0].body


def test_not_before_the_time(monkeypatch, sam, read):
    run_reminders(monkeypatch, at=KTM_8PM - timedelta(minutes=1))

    assert mail.outbox == []


def test_up_to_an_hour_late_still_sends(monkeypatch, sam, read):
    """A missed run (e.g. a restart) doesn't skip the day."""
    run_reminders(monkeypatch, at=KTM_8PM + timedelta(minutes=59))

    assert len(mail.outbox) == 1


def test_not_more_than_an_hour_late(monkeypatch, sam, read):
    run_reminders(monkeypatch, at=KTM_8PM + timedelta(hours=1))

    assert mail.outbox == []


def test_at_most_one_a_day_then_again_tomorrow(monkeypatch, sam, read):
    run_reminders()
    run_reminders(monkeypatch, at=KTM_8PM + timedelta(minutes=15))
    assert len(mail.outbox) == 1

    run_reminders(monkeypatch, at=KTM_8PM + timedelta(days=1))
    assert len(mail.outbox) == 2


def test_everyone_gets_it_at_their_own_8pm(monkeypatch, sam, read):
    maya = make_user("maya", tz="America/Los_Angeles")
    make_habit(monkeypatch, maya, "Write")

    run_reminders()  # 8 pm in Kathmandu, early morning in Los Angeles
    assert [email.to for email in mail.outbox] == [["sam@example.com"]]

    # 20:00 on 20 Nov in Los Angeles (UTC-8) = 04:00 UTC on 21 Nov.
    run_reminders(monkeypatch, at=datetime(2026, 11, 21, 4, 0, tzinfo=dt_timezone.utc))
    assert mail.outbox[-1].to == ["maya@example.com"]
    assert len(mail.outbox) == 2


def test_my_own_time(monkeypatch, sam, read):
    ReminderSettings.objects.create(user=sam, time=time(7, 0))

    run_reminders()
    assert mail.outbox == []

    # 07:00 in Kathmandu = 01:15 UTC.
    run_reminders(monkeypatch, at=datetime(2026, 11, 20, 1, 15, tzinfo=dt_timezone.utc))
    assert len(mail.outbox) == 1


def test_turned_off_or_deactivated_gets_nothing(sam, read):
    ReminderSettings.objects.create(user=sam, enabled=False)
    other = make_user("aarav", is_active=False)
    Habit.objects.create(owner=other, name="Run")

    run_reminders()

    assert mail.outbox == []


def test_finishing_after_the_check_sends_nothing_more(monkeypatch, sam, read):
    """Everything done at 8 pm: today is checked, so nothing comes later either."""
    CheckIn.objects.create(habit=read, date=TODAY)
    run_reminders()
    CheckIn.objects.filter(habit=read).delete()

    run_reminders(monkeypatch, at=KTM_8PM + timedelta(minutes=15))

    assert mail.outbox == []


def test_one_failure_doesnt_stop_the_others_and_is_tried_again(monkeypatch, sam, read):
    maya = make_user("maya")
    make_habit(monkeypatch, maya, "Write")
    real_send = services.send_reminder

    def fail_for_sam(user, habits):
        if user.pk == sam.pk:
            raise ConnectionError("Mail server down")
        real_send(user, habits)

    with mock.patch("reminders.services.send_reminder", side_effect=fail_for_sam):
        run_reminders()
    assert [email.to for email in mail.outbox] == [["maya@example.com"]]

    run_reminders(monkeypatch, at=KTM_8PM + timedelta(minutes=15))
    assert mail.outbox[-1].to == ["sam@example.com"]


# --- Unsubscribe ------------------------------------------------------------------


def unsubscribe(token):
    return APIClient().post(reverse("reminders-unsubscribe", args=[token]))


def test_every_email_has_a_working_unsubscribe_link(sam, read):
    run_reminders()
    email = mail.outbox[0]
    link = next(line for line in email.body.splitlines() if "/unsubscribe/" in line)
    token = link.rsplit("/unsubscribe/", 1)[1].strip()
    assert email.extra_headers["List-Unsubscribe"] == f"<http://localhost:5173/unsubscribe/{token}>"

    response = unsubscribe(token)  # no login

    assert response.status_code == 200
    assert response.data == {"enabled": False}
    assert ReminderSettings.objects.get(user=sam).enabled is False


@pytest.mark.parametrize("token", ["made-up", "1:abc:def"])
def test_a_broken_unsubscribe_link_is_refused(sam, token):
    response = unsubscribe(token)

    assert response.status_code == 400
    assert "profile page" in response.data["detail"]


def test_a_token_only_works_for_its_own_person(sam):
    maya = make_user("maya")
    token = services.unsubscribe_token(sam)

    unsubscribe(token)

    assert ReminderSettings.objects.get(user=sam).enabled is False
    assert not ReminderSettings.objects.filter(user=maya).exists()


def test_unsubscribing_is_rate_limited(monkeypatch, sam):
    monkeypatch.setitem(ScopedRateThrottle.THROTTLE_RATES, "unsubscribe", "2/hour")
    token = services.unsubscribe_token(sam)
    unsubscribe(token)
    unsubscribe(token)

    assert unsubscribe(token).status_code == 429


# --- Invite by email --------------------------------------------------------------


def invite(user, email):
    return client_for(user).post(INVITE_EMAIL, {"email": email}, format="json")


def test_invite_by_email_sends_my_link(sam):
    response = invite(sam, "nisha@example.com")

    assert response.status_code == 200
    assert response.data == {"detail": "Invite sent to nisha@example.com."}
    [email] = mail.outbox
    assert email.to == ["nisha@example.com"]
    assert email.subject == "Sam Adhikari invited you to HabitSquad"
    assert f"http://localhost:5173/invite/{sam.invite_link.code}" in email.body
    assert "@sam" in email.body


def test_inviting_someone_who_has_an_account_looks_the_same(sam):
    make_user("nisha")

    response = invite(sam, "nisha@example.com")

    assert response.data == {"detail": "Invite sent to nisha@example.com."}
    assert len(mail.outbox) == 1


@pytest.mark.parametrize(
    ("email", "error"),
    [("sam@example.com", "That's your own email."), ("SAM@example.com", "That's your own email.")],
)
def test_not_my_own_email(sam, email, error):
    response = invite(sam, email)

    assert response.status_code == 400
    assert response.data == {"email": [error]}
    assert mail.outbox == []


def test_not_a_valid_email(sam):
    response = invite(sam, "not-an-email")

    assert response.status_code == 400
    assert "email" in response.data


def test_inviting_by_email_is_rate_limited(monkeypatch, sam):
    monkeypatch.setitem(ScopedRateThrottle.THROTTLE_RATES, "invite_email", "2/hour")
    invite(sam, "a@example.com")
    invite(sam, "b@example.com")

    assert invite(sam, "c@example.com").status_code == 429
    assert len(mail.outbox) == 2


def test_a_mail_problem_says_try_again(sam):
    with mock.patch("friends.emails.send_mail", side_effect=ConnectionError("down")):
        response = invite(sam, "nisha@example.com")

    assert response.status_code == 503
    assert response.data == {"detail": "We couldn't send the email. Please try again later."}


def test_inviting_by_email_needs_login(db):
    response = APIClient().post(INVITE_EMAIL, {"email": "a@example.com"}, format="json")

    assert response.status_code == 401
