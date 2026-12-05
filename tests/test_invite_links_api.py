"""Personal invite links: my link, a new link, opening a link, accept / decline, and
signing up (email or Google) through a link."""

from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse
from rest_framework.test import APIClient

from friends import invites, services
from friends.models import Friendship, InviteLink

User = get_user_model()
MY_LINK = reverse("invite-link")
RESET = reverse("invite-link-reset")
REGISTER = reverse("register")
GOOGLE = reverse("google-login")


def make_user(username, full_name=None, **fields):
    return User.objects.create_user(
        email=f"{username}@example.com",
        username=username,
        full_name=full_name or username.title(),
        password="x-Strong-pass-1",
        **fields,
    )


def client_for(user):
    client = APIClient()
    client.force_authenticate(user)
    return client


def detail(code):
    return reverse("invite-detail", args=[code])


def accept_url(code):
    return reverse("invite-accept", args=[code])


def decline_url(code):
    return reverse("invite-decline", args=[code])


def sign_up(**extra):
    data = {
        "full_name": "Nisha Rai",
        "username": "nisha",
        "email": "nisha@example.com",
        "password": "my-Strong-pass-1",
        "password_confirm": "my-Strong-pass-1",
        **extra,
    }
    return APIClient().post(REGISTER, data, format="json")


@pytest.fixture
def sam(db):
    return make_user("sam", "Sam Adhikari", bio="Reading daily")


@pytest.fixture
def aarav(db):
    return make_user("aarav", "Aarav Shrestha")


@pytest.fixture
def code(sam):
    """Sam's invite code."""
    return invites.link_for(sam).code


def pending_from(inviter, user):
    return Friendship.objects.filter(
        from_user=inviter, to_user=user, status=Friendship.Status.PENDING
    )


# --- My link --------------------------------------------------------------------


def test_my_link_is_made_on_first_request(sam, settings):
    settings.FRONTEND_URL = "https://habitsquad.example"
    response = client_for(sam).get(MY_LINK)

    assert response.status_code == 200
    link = InviteLink.objects.get(user=sam)
    assert response.data["code"] == link.code
    assert response.data["url"] == f"https://habitsquad.example/invite/{link.code}"
    assert "created_at" in response.data


def test_my_link_stays_the_same(sam):
    first = client_for(sam).get(MY_LINK).data["code"]
    second = client_for(sam).get(MY_LINK).data["code"]

    assert first == second
    assert InviteLink.objects.filter(user=sam).count() == 1


def test_codes_are_long_and_different_for_everyone(sam, aarav):
    sams, aaravs = invites.link_for(sam).code, invites.link_for(aarav).code

    assert len(sams) >= 12
    assert sams != aaravs


def test_my_link_needs_login(db):
    assert APIClient().get(MY_LINK).status_code == 401


def test_new_link_replaces_the_old_one(sam, code):
    response = client_for(sam).post(RESET)

    assert response.status_code == 200
    assert response.data["code"] != code
    assert InviteLink.objects.get(user=sam).code == response.data["code"]
    assert APIClient().get(detail(code)).status_code == 404
    assert APIClient().get(detail(response.data["code"])).status_code == 200


def test_new_link_keeps_requests_already_sent(sam, code):
    sign_up(invite_code=code)
    client_for(sam).post(RESET)

    assert pending_from(sam, User.objects.get(username="nisha")).exists()


# --- Opening a link ---------------------------------------------------------------


def test_anyone_can_see_whose_link_it_is(code):
    response = APIClient().get(detail(code))

    assert response.status_code == 200
    assert response.data["inviter"] == {
        "username": "sam",
        "full_name": "Sam Adhikari",
        "bio": "Reading daily",
        "avatar": None,
    }
    assert response.data["friendship_status"] is None
    assert response.data["friendship_id"] is None


def test_opening_a_link_never_shows_private_details(code):
    inviter = APIClient().get(detail(code)).data["inviter"]

    assert "email" not in inviter
    assert "timezone" not in inviter


def test_unknown_code_gives_404(db):
    response = APIClient().get(detail("not-a-real-code"))

    assert response.status_code == 404
    assert "doesn't work any more" in response.data["detail"]


def test_link_of_a_disabled_account_gives_404(sam, code):
    sam.is_active = False
    sam.save()

    assert APIClient().get(detail(code)).status_code == 404


@pytest.mark.parametrize(
    "setup, expected",
    [
        (None, services.NONE),
        ("friends", services.FRIENDS),
        ("they_asked", services.REQUEST_RECEIVED),
        ("i_asked", services.REQUEST_SENT),
    ],
)
def test_logged_in_user_sees_how_they_relate(sam, aarav, code, setup, expected):
    row = None
    if setup == "friends":
        row = Friendship.objects.create(
            from_user=sam, to_user=aarav, status=Friendship.Status.ACCEPTED
        )
    elif setup == "they_asked":
        row = Friendship.objects.create(from_user=sam, to_user=aarav)
    elif setup == "i_asked":
        row = Friendship.objects.create(from_user=aarav, to_user=sam)

    response = client_for(aarav).get(detail(code))

    assert response.data["friendship_status"] == expected
    assert response.data["friendship_id"] == (row.pk if row else None)


def test_my_own_link_says_self(sam, code):
    assert client_for(sam).get(detail(code)).data["friendship_status"] == services.SELF


def test_opening_links_is_rate_limited(code):
    client = APIClient()
    for _ in range(60):
        assert client.get(detail(code)).status_code == 200

    assert client.get(detail(code)).status_code == 429


# --- Accept -----------------------------------------------------------------------


def test_accept_makes_us_friends(sam, aarav, code):
    response = client_for(aarav).post(accept_url(code))

    assert response.status_code == 200
    assert response.data["status"] == "accepted"
    assert response.data["user"]["username"] == "sam"
    assert response.data["accepted_at"] is not None
    assert services.are_friends(sam, aarav)


def test_accept_turns_the_sign_up_request_into_a_friendship(sam, aarav, code):
    request = Friendship.objects.create(from_user=sam, to_user=aarav)

    response = client_for(aarav).post(accept_url(code))

    assert response.data["id"] == request.pk
    assert services.are_friends(sam, aarav)
    assert Friendship.objects.count() == 1


def test_accept_also_completes_a_request_i_had_sent(sam, aarav, code):
    Friendship.objects.create(from_user=aarav, to_user=sam)

    client_for(aarav).post(accept_url(code))

    assert services.are_friends(sam, aarav)
    assert Friendship.objects.count() == 1


def test_accept_when_already_friends_changes_nothing(sam, aarav, code):
    friendship = Friendship.objects.create(
        from_user=sam, to_user=aarav, status=Friendship.Status.ACCEPTED
    )

    response = client_for(aarav).post(accept_url(code))

    assert response.status_code == 200
    assert response.data["id"] == friendship.pk
    assert Friendship.objects.count() == 1


def test_accepting_twice_is_fine(sam, aarav, code):
    client_for(aarav).post(accept_url(code))
    response = client_for(aarav).post(accept_url(code))

    assert response.status_code == 200
    assert Friendship.objects.count() == 1


def test_cannot_accept_my_own_link(sam, code):
    response = client_for(sam).post(accept_url(code))

    assert response.status_code == 400
    assert "your own invite link" in response.data["detail"]
    assert not Friendship.objects.exists()


def test_accept_with_unknown_code_gives_404(aarav):
    assert client_for(aarav).post(accept_url("nope")).status_code == 404


def test_accept_needs_login(code):
    assert APIClient().post(accept_url(code)).status_code == 401


def test_accept_does_not_count_towards_the_friend_request_limit(sam, aarav, code):
    # Accepting goes through its own endpoint, which has no friend_request limit.
    for _ in range(25):
        assert client_for(aarav).post(accept_url(code)).status_code == 200


# --- Decline ----------------------------------------------------------------------


def test_decline_deletes_the_sign_up_request(sam, aarav, code):
    Friendship.objects.create(from_user=sam, to_user=aarav)

    response = client_for(aarav).post(decline_url(code))

    assert response.status_code == 204
    assert not Friendship.objects.exists()


def test_decline_without_a_request_does_nothing(sam, aarav, code):
    assert client_for(aarav).post(decline_url(code)).status_code == 204
    assert not Friendship.objects.exists()


def test_decline_never_unfriends(sam, aarav, code):
    Friendship.objects.create(from_user=sam, to_user=aarav, status=Friendship.Status.ACCEPTED)

    client_for(aarav).post(decline_url(code))

    assert services.are_friends(sam, aarav)


def test_decline_keeps_a_request_i_sent(sam, aarav, code):
    Friendship.objects.create(from_user=aarav, to_user=sam)

    client_for(aarav).post(decline_url(code))

    assert Friendship.objects.filter(from_user=aarav, to_user=sam).exists()


def test_cannot_decline_my_own_link(sam, code):
    assert client_for(sam).post(decline_url(code)).status_code == 400


def test_decline_with_unknown_code_gives_404(aarav):
    assert client_for(aarav).post(decline_url("nope")).status_code == 404


def test_decline_needs_login(code):
    assert APIClient().post(decline_url(code)).status_code == 401


# --- Signing up through a link ------------------------------------------------------


def test_sign_up_with_a_code_gets_a_friend_request_not_a_friendship(sam, code):
    response = sign_up(invite_code=code)

    assert response.status_code == 201
    assert "invite_code" not in response.data
    nisha = User.objects.get(username="nisha")
    assert pending_from(sam, nisha).exists()
    assert not services.are_friends(sam, nisha)


def test_new_user_sees_the_request_and_can_accept_it(sam, code):
    sign_up(invite_code=code)
    nisha = User.objects.get(username="nisha")

    incoming = client_for(nisha).get(reverse("friend-requests")).data["incoming"]
    assert [r["user"]["username"] for r in incoming] == ["sam"]

    client_for(nisha).post(reverse("friend-request-accept", args=[incoming[0]["id"]]))
    assert services.are_friends(sam, nisha)


@pytest.mark.parametrize("bad_code", ["", "not-a-real-code"])
def test_wrong_or_missing_code_never_blocks_sign_up(db, bad_code):
    response = sign_up(invite_code=bad_code)

    assert response.status_code == 201
    assert not Friendship.objects.exists()


def test_old_code_is_ignored_at_sign_up(sam, code):
    invites.reset_link(sam)

    assert sign_up(invite_code=code).status_code == 201
    assert not Friendship.objects.exists()


def test_sign_up_without_a_code_still_works(db):
    assert sign_up().status_code == 201
    assert not Friendship.objects.exists()


def test_failed_sign_up_sends_no_request(sam, code):
    response = sign_up(invite_code=code, password_confirm="something-else-1")

    assert response.status_code == 400
    assert not Friendship.objects.exists()


def google_sign_in(email="nisha@gmail.com", **body):
    claims = {"email": email, "name": "Nisha Rai", "email_verified": True}
    with patch("accounts.google.verify_google_token", return_value=claims):
        return APIClient().post(GOOGLE, {"id_token": "fake", **body}, format="json")


@pytest.fixture
def google_configured(settings):
    settings.GOOGLE_CLIENT_ID = "test-client-id.apps.googleusercontent.com"


def test_google_sign_up_with_a_code_gets_a_friend_request(sam, code, google_configured):
    response = google_sign_in(invite_code=code)

    assert response.status_code == 201
    nisha = User.objects.get(email="nisha@gmail.com")
    assert pending_from(sam, nisha).exists()


def test_google_log_in_of_an_existing_user_ignores_the_code(sam, aarav, code, google_configured):
    response = google_sign_in(email="aarav@example.com", invite_code=code)

    assert response.status_code == 200
    assert not Friendship.objects.exists()


def test_google_sign_up_with_a_wrong_code_still_works(db, google_configured):
    assert google_sign_in(invite_code="nope").status_code == 201
    assert not Friendship.objects.exists()
