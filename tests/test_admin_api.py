"""Roles, reporting people and feed items, and the admin area: reports, users, stats."""

from datetime import date, datetime, timezone as dt_timezone

import pytest
from django.contrib.admin.sites import site
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from accounts.models import Role
from feed.models import Activity
from friends.models import Friendship
from habits.models import CheckIn, Habit
from reports.models import Report
from squads.models import Membership, Squad

User = get_user_model()
REPORTS = reverse("reports")
ADMIN_REPORTS = reverse("admin-reports")
ADMIN_USERS = reverse("admin-users")
STATS = reverse("admin-stats")
PASSWORD = "x-Strong-pass-1"

NOW = datetime(2026, 11, 20, 2, 0, tzinfo=dt_timezone.utc)
TODAY = date(2026, 11, 20)
LONG_AGO = datetime(2026, 10, 1, 6, 0, tzinfo=dt_timezone.utc)


@pytest.fixture(autouse=True)
def frozen_clock(monkeypatch):
    monkeypatch.setattr(timezone, "now", lambda: NOW)


def make_user(username, role=Role.MEMBER, **fields):
    return User.objects.create_user(
        email=f"{username}@example.com",
        username=username,
        full_name=username.title(),
        password=PASSWORD,
        timezone="Asia/Kathmandu",
        role=role,
        **fields,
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
def mod(db):
    return make_user("mod", Role.MODERATOR)


@pytest.fixture
def boss(db):
    return make_user("boss", Role.ADMIN)


def make_friends(a, b):
    return Friendship.objects.create(
        from_user=a, to_user=b, status=Friendship.Status.ACCEPTED, accepted_at=NOW
    )


def feed_item(owner, name="Read"):
    """A check-in by `owner` and its feed item."""
    habit = Habit.objects.create(owner=owner, name=name)
    Habit.objects.filter(pk=habit.pk).update(created_at=LONG_AGO)
    checkin = CheckIn.objects.create(habit=habit, date=TODAY)
    return Activity.objects.create(
        actor=owner, kind=Activity.Kind.CHECKIN, habit=habit, checkin=checkin, date=TODAY, streak=1
    )


def report(reporter, **body):
    return client_for(reporter).post(REPORTS, {"reason": "spam", **body}, format="json")


def resolve(moderator, the_report, action, note=""):
    url = reverse("admin-report-resolve", args=[the_report.pk])
    return client_for(moderator).post(url, {"action": action, "note": note}, format="json")


def update(actor, target, **body):
    return client_for(actor).patch(reverse("admin-user", args=[target.pk]), body, format="json")


# --- Roles ----------------------------------------------------------------------------


def test_everyone_starts_as_a_member_and_me_says_so(sam):
    assert client_for(sam).get(reverse("me")).data["role"] == "member"


def test_logging_in_says_the_role(mod):
    response = APIClient().post(
        reverse("login"), {"email": "mod@example.com", "password": PASSWORD}, format="json"
    )
    assert response.data["user"]["role"] == "moderator"


def test_superusers_are_always_admins(db):
    root = User.objects.create_superuser(
        email="root@example.com", username="root", full_name="Root", password=PASSWORD
    )
    assert root.role == Role.MEMBER
    assert root.effective_role == Role.ADMIN
    assert client_for(root).get(reverse("me")).data["role"] == "admin"


def test_each_role_includes_the_ones_below(sam, mod, boss):
    assert sam.has_role(Role.MEMBER) and not sam.has_role(Role.MODERATOR)
    assert mod.has_role(Role.MODERATOR) and not mod.has_role(Role.ADMIN)
    assert boss.has_role(Role.MODERATOR) and boss.has_role(Role.ADMIN)


@pytest.mark.parametrize(
    "method, url",
    [("get", ADMIN_REPORTS), ("get", ADMIN_USERS), ("get", STATS)],
)
def test_members_cant_use_the_admin_area(sam, method, url):
    response = getattr(client_for(sam), method)(url)
    assert response.status_code == 403


def test_members_cant_handle_reports_or_change_users(sam, aarav):
    the_report = Report.objects.create(reporter=aarav, reported_user=sam, reason="spam")
    assert resolve(sam, the_report, "dismiss").status_code == 403
    assert update(sam, aarav, is_active=False).status_code == 403


def test_the_admin_area_needs_login(db):
    assert APIClient().get(ADMIN_USERS).status_code == 401
    assert APIClient().post(REPORTS, {}).status_code == 401


# --- Reporting ------------------------------------------------------------------------


def test_report_a_person(sam, aarav):
    response = report(sam, username="AARAV", note="Sends me spam links")

    assert response.status_code == 201
    assert response.data["status"] == "open"
    saved = Report.objects.get()
    assert (saved.reporter, saved.reported_user, saved.about_item) == (sam, aarav, False)
    assert saved.note == "Sends me spam links"


def test_cant_report_yourself_or_nobody(sam):
    assert report(sam, username="sam").status_code == 400
    assert report(sam, username="nobody").status_code == 400
    assert not Report.objects.exists()


def test_report_a_person_or_an_item_not_both_or_neither(sam, aarav):
    item = feed_item(aarav)
    make_friends(sam, aarav)
    assert report(sam).status_code == 400
    assert report(sam, username="aarav", feed_item=item.pk).status_code == 400
    assert client_for(sam).post(REPORTS, {"username": "aarav"}, format="json").status_code == 400


def test_one_open_report_per_person_until_its_handled(sam, aarav, mod):
    assert report(sam, username="aarav").status_code == 201

    again = report(sam, username="aarav", reason="harassment")
    assert again.status_code == 400
    assert "already reported" in again.data["detail"]

    resolve(mod, Report.objects.get(), "dismiss")
    assert report(sam, username="aarav").status_code == 201


def test_report_a_feed_item_you_can_see(sam, aarav):
    make_friends(sam, aarav)
    item = feed_item(aarav, "Bad name")

    response = report(sam, feed_item=item.pk, reason="inappropriate")

    assert response.status_code == 201
    saved = Report.objects.get()
    assert (saved.reported_user, saved.activity, saved.about_item) == (aarav, item, True)
    assert saved.item_text == "Check-in: Bad name (20 Nov)"
    # A report about the item doesn't stop a report about the person.
    assert report(sam, username="aarav").status_code == 201
    assert report(sam, feed_item=item.pk).status_code == 400


def test_cant_report_items_you_cant_see_or_your_own(sam, aarav):
    stranger_item = feed_item(aarav)
    mine = feed_item(sam)

    assert report(sam, feed_item=stranger_item.pk).status_code == 400
    assert report(sam, feed_item=mine.pk).status_code == 400


def test_undoing_a_reported_checkin_keeps_the_report(sam, aarav):
    make_friends(sam, aarav)
    item = feed_item(aarav)
    report(sam, feed_item=item.pk)
    report(sam, username="aarav")

    CheckIn.objects.get(pk=item.checkin_id).delete()  # the item goes with it

    item_report = Report.objects.get(about_item=True)
    assert item_report.activity is None
    assert item_report.status == "open"


# --- Handling reports -----------------------------------------------------------------


@pytest.fixture
def reported_item(sam, aarav):
    """Sam reported Aarav's check-in."""
    make_friends(sam, aarav)
    item = feed_item(aarav)
    report(sam, feed_item=item.pk)
    return Report.objects.get()


def test_moderators_see_open_reports(mod, reported_item, sam, aarav):
    response = client_for(mod).get(ADMIN_REPORTS)

    assert response.status_code == 200
    assert response.data["count"] == 1
    entry = response.data["results"][0]
    assert entry["reason"] == "spam"
    assert entry["reason_label"] == "Spam"
    assert entry["reporter"]["username"] == "sam"
    assert entry["reported_user"]["username"] == "aarav"
    assert entry["reported_user"]["is_active"] is True
    assert entry["feed_item"] == {
        "id": reported_item.activity_id,
        "text": "Check-in: Read (20 Nov)",
        "exists": True,
    }
    assert entry["handled_by"] is None


def test_report_list_filters_by_status(mod, reported_item):
    resolve(mod, reported_item, "dismiss")
    client = client_for(mod)

    assert client.get(ADMIN_REPORTS).data["count"] == 0
    assert client.get(ADMIN_REPORTS, {"status": "dismissed"}).data["count"] == 1
    assert client.get(ADMIN_REPORTS, {"status": "all"}).data["count"] == 1
    assert client.get(ADMIN_REPORTS, {"status": "nope"}).status_code == 400


def test_dismiss(mod, reported_item):
    response = resolve(mod, reported_item, "dismiss", "Looks fine")

    assert response.status_code == 200
    assert response.data["status"] == "dismissed"
    assert response.data["action"] == "dismiss"
    assert response.data["handled_by"]["username"] == "mod"
    assert response.data["resolution_note"] == "Looks fine"
    assert Activity.objects.filter(pk=reported_item.activity_id).exists()


def test_remove_content_deletes_the_item_and_closes_its_other_reports(
    mod, reported_item, aarav
):
    other_reporter = make_user("maya")
    make_friends(other_reporter, aarav)
    report(other_reporter, feed_item=reported_item.activity_id)
    checkin_id = reported_item.activity.checkin_id

    response = resolve(mod, reported_item, "remove_content")

    assert response.status_code == 200
    assert response.data["status"] == "resolved"
    assert response.data["feed_item"]["exists"] is False
    assert not Activity.objects.exists()
    assert CheckIn.objects.filter(pk=checkin_id).exists()  # the check-in itself stays
    assert set(Report.objects.values_list("status", "action")) == {("resolved", "remove_content")}


def test_cant_remove_content_from_a_report_about_a_person(mod, sam, aarav):
    report(sam, username="aarav")

    response = resolve(mod, Report.objects.get(), "remove_content")

    assert response.status_code == 400
    assert Report.objects.get().status == "open"


def test_deactivate_from_a_report(mod, reported_item, sam, aarav):
    report(sam, username="aarav")  # another open report about Aarav
    token = RefreshToken.for_user(aarav)

    response = resolve(mod, reported_item, "deactivate_user")

    assert response.status_code == 200
    assert response.data["reported_user"]["is_active"] is False
    aarav.refresh_from_db()
    assert aarav.is_active is False
    assert not Report.objects.filter(status="open").exists()
    # Logged out everywhere: the old refresh token no longer works.
    refreshed = APIClient().post(reverse("token-refresh"), {"refresh": str(token)}, format="json")
    assert refreshed.status_code == 401
    login = APIClient().post(
        reverse("login"), {"email": "aarav@example.com", "password": PASSWORD}, format="json"
    )
    assert login.status_code in (400, 401)


def test_moderators_cant_deactivate_moderators_from_a_report(mod, sam, boss):
    other_mod = make_user("mod2", Role.MODERATOR)
    report(sam, username="mod2")
    the_report = Report.objects.get()

    response = resolve(mod, the_report, "deactivate_user")
    assert response.status_code == 400
    assert "Only admins" in response.data["detail"]

    assert resolve(boss, the_report, "deactivate_user").status_code == 200
    other_mod.refresh_from_db()
    assert other_mod.is_active is False


def test_a_handled_report_cant_be_handled_again(mod, reported_item):
    resolve(mod, reported_item, "dismiss")

    response = resolve(mod, reported_item, "remove_content")

    assert response.status_code == 400
    assert "already been handled" in response.data["detail"]


def test_unknown_action(mod, reported_item):
    assert resolve(mod, reported_item, "ban_forever").status_code == 400


# --- Users -----------------------------------------------------------------------------


def test_moderators_list_users_with_counts(mod, sam, aarav):
    Habit.objects.create(owner=aarav, name="Run")
    Habit.objects.create(owner=aarav, name="Read")
    report(sam, username="aarav")

    response = client_for(mod).get(ADMIN_USERS, {"search": "aar"})

    assert response.status_code == 200
    assert response.data["count"] == 1
    row = response.data["results"][0]
    assert row["username"] == "aarav"
    assert row["email"] == "aarav@example.com"
    assert (row["role"], row["is_active"]) == ("member", True)
    assert (row["habit_count"], row["open_report_count"]) == (2, 1)


def test_user_list_filters(mod, boss, sam, aarav):
    aarav.is_active = False
    aarav.save()
    client = client_for(mod)

    def names(**params):
        return {row["username"] for row in client.get(ADMIN_USERS, params).data["results"]}

    assert names(role="moderator") == {"mod"}
    assert names(role="admin") == {"boss"}
    assert names(active="false") == {"aarav"}
    assert names(search="SAM") == {"sam"}
    assert client.get(ADMIN_USERS, {"role": "king"}).status_code == 400


def test_moderators_deactivate_and_reactivate_members(mod, sam, aarav):
    make_friends(sam, aarav)
    squad = Squad.objects.create(name="Readers", owner=sam)
    for user in (sam, aarav):
        Membership.objects.create(squad=squad, user=user)

    response = update(mod, aarav, is_active=False)

    assert response.status_code == 200
    assert response.data["is_active"] is False
    me = client_for(sam)
    assert me.get(reverse("friend-list")).data == []
    members = me.get(reverse("squad-detail", args=[squad.pk])).data["members"]
    assert [m["user"]["username"] for m in members] == ["sam"]
    assert me.get(reverse("user-search"), {"q": "aarav"}).data == []

    assert update(mod, aarav, is_active=True).data["is_active"] is True
    assert len(me.get(reverse("friend-list")).data) == 1


def test_moderators_manage_members_only(mod, boss, sam):
    other_mod = make_user("mod2", Role.MODERATOR)

    assert update(mod, other_mod, is_active=False).status_code == 400
    assert update(mod, boss, is_active=False).status_code == 400
    assert update(mod, mod, is_active=False).status_code == 400
    response = update(mod, sam, role="moderator")
    assert response.status_code == 400
    assert response.data["detail"] == "Only admins can change roles."


def test_admins_change_roles(boss, sam):
    response = update(boss, sam, role="moderator")
    assert response.status_code == 200
    assert response.data["role"] == "moderator"
    sam.refresh_from_db()
    assert (sam.role, sam.is_staff) == (Role.MODERATOR, False)

    update(boss, sam, role="admin")
    sam.refresh_from_db()
    assert (sam.role, sam.is_staff) == (Role.ADMIN, True)

    update(boss, sam, role="member")
    sam.refresh_from_db()
    assert (sam.role, sam.is_staff) == (Role.MEMBER, False)


def test_admins_can_deactivate_moderators_but_not_admins_or_themselves(boss, mod):
    other_admin = make_user("boss2", Role.ADMIN)

    assert update(boss, mod, is_active=False).status_code == 200
    assert update(boss, other_admin, is_active=False).status_code == 400
    assert update(boss, boss, role="member").status_code == 400
    assert update(boss, boss, is_active=False).status_code == 400


def test_update_needs_something_to_change(boss, sam):
    assert update(boss, sam).status_code == 400
    assert update(boss, sam, role="king").status_code == 400


# --- Stats -----------------------------------------------------------------------------


def test_admins_see_the_numbers(boss, mod, sam, aarav):
    feed_item(sam)
    Squad.objects.create(name="Readers", owner=sam)
    report(sam, username="aarav")
    aarav.is_active = False
    aarav.save()

    response = client_for(boss).get(STATS)

    assert response.status_code == 200
    data = response.data
    assert data["users"]["total"] == 4
    assert data["users"]["deactivated"] == 1
    assert data["checkins"]["total"] == 1
    assert data["squads"] == 1
    assert data["open_reports"] == 1
    assert data["pledges"]["paid"] == {"count": 0, "amount": 0}
    assert client_for(mod).get(STATS).status_code == 403


# --- Django admin ----------------------------------------------------------------------


def test_reports_and_roles_are_in_the_django_admin():
    assert Report in site._registry
    assert "role" in site._registry[User].list_display
