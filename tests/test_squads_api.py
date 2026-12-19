"""Squads: create, see, edit, delete, invite friends, accept / decline, leave, remove."""

from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from friends.models import Friendship
from habits.models import CheckIn, Habit
from squads import services
from squads.models import MAX_MEMBERS, Membership, Squad, SquadInvite

User = get_user_model()
KTM = ZoneInfo("Asia/Kathmandu")
SQUADS = reverse("squad-list")
MY_INVITES = reverse("my-squad-invites")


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
    Friendship.objects.create(
        from_user=a, to_user=b, status=Friendship.Status.ACCEPTED, accepted_at=timezone.now()
    )


def make_squad(owner, *members, name="Morning runners"):
    squad = Squad.objects.create(owner=owner, name=name)
    for user in (owner, *members):
        Membership.objects.create(squad=squad, user=user)
    return squad


def detail(squad):
    return reverse("squad-detail", args=[squad.pk])


def invites_url(squad):
    return reverse("squad-invites", args=[squad.pk])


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
def as_sam(sam):
    return client_for(sam)


@pytest.fixture
def as_aarav(aarav):
    return client_for(aarav)


# --- Create and list ------------------------------------------------------------


def test_login_is_required(db):
    assert APIClient().get(SQUADS).status_code == 401


def test_create_a_squad_makes_you_owner_and_first_member(as_sam, sam):
    response = as_sam.post(
        SQUADS,
        {"name": "  Morning runners ", "icon": "🏃", "description": "5 km before 8"},
        format="json",
    )

    assert response.status_code == 201
    body = response.json()
    assert body["name"] == "Morning runners"
    assert body["icon"] == "🏃"
    assert body["description"] == "5 km before 8"
    assert body["owner"]["username"] == "sam"
    assert body["my_role"] == "owner"
    assert body["member_count"] == 1
    assert body["max_members"] == MAX_MEMBERS
    assert [m["user"]["username"] for m in body["members"]] == ["sam"]
    assert body["members"][0]["role"] == "owner"
    assert body["invites"] == []
    assert Membership.objects.filter(squad_id=body["id"], user=sam).exists()


def test_only_a_name_is_needed(as_sam):
    body = as_sam.post(SQUADS, {"name": "Readers"}, format="json").json()

    assert body["icon"] == "👥"
    assert body["description"] == ""


@pytest.mark.parametrize(
    "data, field",
    [
        ({"name": "   "}, "name"),
        ({}, "name"),
        ({"name": "x" * 41}, "name"),
        ({"name": "Ok", "description": "x" * 161}, "description"),
        ({"name": "Ok", "icon": "run"}, "icon"),
    ],
)
def test_bad_squad_details_are_refused(as_sam, data, field):
    response = as_sam.post(SQUADS, data, format="json")

    assert response.status_code == 400
    assert field in response.json()


def test_list_shows_only_my_squads_with_counts(as_sam, sam, aarav, maya):
    mine = make_squad(sam, aarav, name="Runners")
    joined = make_squad(aarav, sam, maya, name="Bookworms")
    make_squad(maya, name="Not mine")

    body = as_sam.get(SQUADS).json()

    assert [(s["name"], s["member_count"], s["my_role"]) for s in body] == [
        ("Bookworms", 3, "member"),
        ("Runners", 2, "owner"),
    ]
    assert {s["id"] for s in body} == {mine.pk, joined.pk}


def test_a_person_can_be_in_many_squads(as_sam, sam, aarav):
    # Joining has no limit (creating squads does on the free plan: see test_premium_api).
    for number in range(8):
        make_squad(aarav, sam, name=f"Squad {number}")

    assert len(as_sam.get(SQUADS).json()) == 8


# --- The squad page ------------------------------------------------------------


def test_members_see_each_others_shared_habits_with_streaks(monkeypatch, as_sam, sam, aarav):
    monkeypatch.setattr(timezone, "now", lambda: datetime(2026, 11, 1, 9, tzinfo=KTM))
    run = Habit.objects.create(owner=aarav, name="Run", icon="🏃")
    Habit.objects.create(owner=aarav, name="Therapy", visibility=Habit.Visibility.PRIVATE)
    Habit.objects.create(owner=aarav, name="Old", archived=True)
    monkeypatch.setattr(timezone, "now", lambda: datetime(2026, 11, 27, 18, tzinfo=KTM))
    for day in (25, 26, 27):
        CheckIn.objects.create(habit=run, date=date(2026, 11, day), note="secret note")
    squad = make_squad(sam, aarav)  # Sam and Aarav are not friends: the squad is enough

    response = as_sam.get(detail(squad))

    assert response.status_code == 200
    members = {m["user"]["username"]: m for m in response.json()["members"]}
    assert members["aarav"]["role"] == "member"
    habits = members["aarav"]["habits"]
    assert [h["habit"]["name"] for h in habits] == ["Run"]
    assert habits[0]["current_streak"] == 3
    assert habits[0]["done_today"] is True
    assert "secret note" not in response.content.decode()


def test_members_are_listed_oldest_first(as_sam, sam, aarav, maya):
    squad = make_squad(sam, aarav, maya)

    members = as_sam.get(detail(squad)).json()["members"]

    assert [m["user"]["username"] for m in members] == ["sam", "aarav", "maya"]


def test_non_members_get_404(as_aarav, sam):
    squad = make_squad(sam)

    assert as_aarav.get(detail(squad)).status_code == 404
    assert as_aarav.patch(detail(squad), {"name": "Mine"}, format="json").status_code == 404
    assert as_aarav.delete(detail(squad)).status_code == 404


def test_unknown_squad_gives_404(as_sam):
    assert as_sam.get(reverse("squad-detail", args=[999])).status_code == 404


def test_squad_page_query_count_does_not_grow_with_members(
    as_sam, sam, django_assert_max_num_queries
):
    others = [make_user(f"user{number}") for number in range(8)]
    squad = make_squad(sam, *others)
    for user in [sam, *others]:
        Habit.objects.create(owner=user, name="Read")

    with django_assert_max_num_queries(8):
        as_sam.get(detail(squad))


# --- Edit and delete (owner only) ------------------------------------------------


def test_owner_can_edit(as_sam, sam):
    squad = make_squad(sam)

    response = as_sam.patch(detail(squad), {"name": "Early birds", "icon": "🐦"}, format="json")

    assert response.status_code == 200
    assert response.json()["name"] == "Early birds"
    squad.refresh_from_db()
    assert squad.icon == "🐦"


def test_members_cannot_edit_or_delete(as_aarav, sam, aarav):
    squad = make_squad(sam, aarav)

    edit = as_aarav.patch(detail(squad), {"name": "Mine now"}, format="json")
    delete = as_aarav.delete(detail(squad))

    assert edit.status_code == 403
    assert edit.json()["detail"] == "Only the squad owner can do that."
    assert delete.status_code == 403
    assert Squad.objects.filter(pk=squad.pk, name="Morning runners").exists()


def test_owner_can_delete(as_sam, sam, aarav):
    squad = make_squad(sam, aarav)
    SquadInvite.objects.create(squad=squad, from_user=sam, to_user=make_user("kiran"))

    assert as_sam.delete(detail(squad)).status_code == 204
    assert not Squad.objects.filter(pk=squad.pk).exists()
    assert not Membership.objects.exists()
    assert not SquadInvite.objects.exists()


# --- Invites -----------------------------------------------------------------------


def test_owner_invites_a_friend(as_sam, sam, aarav):
    befriend(sam, aarav)
    squad = make_squad(sam)

    response = as_sam.post(invites_url(squad), {"username": "@Aarav"}, format="json")

    assert response.status_code == 201
    assert response.json()["user"]["username"] == "aarav"
    assert response.json()["invited_by"]["username"] == "sam"
    assert not services.is_member(squad, aarav)  # not until they say yes
    assert as_sam.get(detail(squad)).json()["invites"][0]["user"]["username"] == "aarav"


@pytest.mark.parametrize(
    "username, message",
    [
        ("nobody", "We couldn't find anyone with that username."),
        ("sam", "You're already in this squad."),
        ("maya", "You can only invite friends."),
    ],
)
def test_invite_is_refused(as_sam, sam, maya, username, message):
    squad = make_squad(sam)

    response = as_sam.post(invites_url(squad), {"username": username}, format="json")

    assert response.status_code == 400
    assert response.json()["username"] == [message]


def test_cannot_invite_a_member_or_invite_twice(as_sam, sam, aarav, maya):
    befriend(sam, aarav)
    befriend(sam, maya)
    squad = make_squad(sam, aarav)
    as_sam.post(invites_url(squad), {"username": "maya"}, format="json")

    member = as_sam.post(invites_url(squad), {"username": "aarav"}, format="json")
    twice = as_sam.post(invites_url(squad), {"username": "maya"}, format="json")

    assert member.json()["username"] == ["They're already in this squad."]
    assert twice.json()["username"] == ["You've already invited them."]
    assert SquadInvite.objects.count() == 1


def test_only_the_owner_can_invite(as_aarav, sam, aarav, maya):
    befriend(aarav, maya)
    squad = make_squad(sam, aarav)

    response = as_aarav.post(invites_url(squad), {"username": "maya"}, format="json")

    assert response.status_code == 403


def test_invites_hold_a_place_so_a_squad_never_goes_over_ten(as_sam, sam):
    others = [make_user(f"user{number}") for number in range(MAX_MEMBERS)]
    for user in others:
        befriend(sam, user)
    squad = make_squad(sam, *others[:6])  # 7 members
    for user in others[6:9]:  # + 3 invites = 10
        SquadInvite.objects.create(squad=squad, from_user=sam, to_user=user)

    response = as_sam.post(invites_url(squad), {"username": others[9].username}, format="json")

    assert response.status_code == 400
    assert "This squad is full" in response.json()["username"][0]


def test_owner_can_cancel_an_invite(as_sam, sam, aarav):
    squad = make_squad(sam)
    invite = SquadInvite.objects.create(squad=squad, from_user=sam, to_user=aarav)

    response = as_sam.delete(reverse("squad-invite", args=[squad.pk, invite.pk]))

    assert response.status_code == 204
    assert not SquadInvite.objects.exists()


def test_members_cannot_cancel_invites(as_aarav, sam, aarav, maya):
    squad = make_squad(sam, aarav)
    invite = SquadInvite.objects.create(squad=squad, from_user=sam, to_user=maya)

    response = as_aarav.delete(reverse("squad-invite", args=[squad.pk, invite.pk]))

    assert response.status_code == 403


def test_i_see_my_invites(as_aarav, sam, aarav, maya):
    squad = make_squad(sam, maya)
    SquadInvite.objects.create(squad=squad, from_user=sam, to_user=aarav)
    SquadInvite.objects.create(squad=make_squad(maya), from_user=maya, to_user=sam)  # not mine

    body = as_aarav.get(MY_INVITES).json()

    assert len(body) == 1
    assert body[0]["squad"] == {
        "id": squad.pk,
        "name": "Morning runners",
        "icon": "👥",
        "description": "",
        "member_count": 2,
    }
    assert body[0]["invited_by"]["username"] == "sam"


def test_accepting_an_invite_joins_the_squad(as_aarav, sam, aarav):
    squad = make_squad(sam)
    invite = SquadInvite.objects.create(squad=squad, from_user=sam, to_user=aarav)

    response = as_aarav.post(reverse("squad-invite-accept", args=[invite.pk]))

    assert response.status_code == 200
    assert response.json()["my_role"] == "member"
    assert [m["user"]["username"] for m in response.json()["members"]] == ["sam", "aarav"]
    assert response.json()["invites"] == []
    assert not SquadInvite.objects.exists()


def test_declining_deletes_the_invite(as_aarav, sam, aarav):
    squad = make_squad(sam)
    invite = SquadInvite.objects.create(squad=squad, from_user=sam, to_user=aarav)

    response = as_aarav.post(reverse("squad-invite-decline", args=[invite.pk]))

    assert response.status_code == 204
    assert not SquadInvite.objects.exists()
    assert not services.is_member(squad, aarav)


def test_someone_elses_invite_gives_404(as_sam, sam, aarav):
    invite = SquadInvite.objects.create(squad=make_squad(sam), from_user=sam, to_user=aarav)

    assert as_sam.post(reverse("squad-invite-accept", args=[invite.pk])).status_code == 404
    assert as_sam.post(reverse("squad-invite-decline", args=[invite.pk])).status_code == 404


def test_cannot_accept_into_a_full_squad(as_aarav, sam, aarav):
    squad = make_squad(sam, *[make_user(f"user{number}") for number in range(MAX_MEMBERS - 1)])
    invite = SquadInvite.objects.create(squad=squad, from_user=sam, to_user=aarav)

    response = as_aarav.post(reverse("squad-invite-accept", args=[invite.pk]))

    assert response.status_code == 400
    assert response.json()["detail"] == "This squad is full."
    assert squad.memberships.count() == MAX_MEMBERS


# --- Leaving and removing ----------------------------------------------------------


def test_a_member_can_leave(as_aarav, sam, aarav):
    squad = make_squad(sam, aarav)

    response = as_aarav.post(reverse("squad-leave", args=[squad.pk]))

    assert response.status_code == 204
    assert not services.is_member(squad, aarav)
    assert as_aarav.get(detail(squad)).status_code == 404


def test_when_the_owner_leaves_the_longest_member_takes_over(as_sam, sam, aarav, maya):
    squad = make_squad(sam, aarav, maya)

    as_sam.post(reverse("squad-leave", args=[squad.pk]))

    squad.refresh_from_db()
    assert squad.owner == aarav
    assert squad.memberships.count() == 2


def test_when_the_last_member_leaves_the_squad_is_deleted(as_sam, sam, aarav):
    squad = make_squad(sam)
    SquadInvite.objects.create(squad=squad, from_user=sam, to_user=aarav)

    as_sam.post(reverse("squad-leave", args=[squad.pk]))

    assert not Squad.objects.filter(pk=squad.pk).exists()
    assert not SquadInvite.objects.exists()


def test_owner_can_remove_a_member(as_sam, sam, aarav):
    squad = make_squad(sam, aarav)

    response = as_sam.delete(reverse("squad-member", args=[squad.pk, "Aarav"]))

    assert response.status_code == 204
    assert not services.is_member(squad, aarav)


def test_owner_cannot_remove_themselves(as_sam, sam):
    squad = make_squad(sam)

    response = as_sam.delete(reverse("squad-member", args=[squad.pk, "sam"]))

    assert response.status_code == 400
    assert services.is_member(squad, sam)


def test_members_cannot_remove_others(as_aarav, sam, aarav, maya):
    squad = make_squad(sam, aarav, maya)

    response = as_aarav.delete(reverse("squad-member", args=[squad.pk, "maya"]))

    assert response.status_code == 403
    assert services.is_member(squad, maya)


def test_removing_someone_not_in_the_squad_gives_404(as_sam, sam, maya):
    squad = make_squad(sam)

    assert as_sam.delete(reverse("squad-member", args=[squad.pk, "maya"])).status_code == 404


# --- Squad mates on profiles ------------------------------------------------------


def test_squad_mates_see_shared_habits_on_profiles(as_sam, sam, aarav):
    Habit.objects.create(owner=aarav, name="Run")
    Habit.objects.create(owner=aarav, name="Journal", visibility=Habit.Visibility.PRIVATE)
    profile = reverse("user-profile", args=["aarav"])
    assert as_sam.get(profile).json()["habits"] is None  # strangers: nothing

    make_squad(sam, aarav)
    body = as_sam.get(profile).json()

    assert body["friendship_status"] == "none"  # still not friends
    assert [h["habit"]["name"] for h in body["habits"]] == ["Run"]


def test_are_squad_mates(sam, aarav, maya):
    make_squad(sam, aarav)

    assert services.are_squad_mates(sam, aarav)
    assert services.are_squad_mates(aarav, sam)
    assert not services.are_squad_mates(sam, maya)
