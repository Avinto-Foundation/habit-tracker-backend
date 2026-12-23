"""GitHub integration: connecting an account, linking habits, and turning pushes into
check-ins.

GitHub is faked at the network level (requests.get / post / delete), so the real
client code in integrations/github.py runs."""

from datetime import date, datetime, timedelta, timezone as dt_timezone
from io import StringIO
from unittest import mock
from urllib.parse import parse_qs, urlparse

import pytest
import requests
from django.contrib.admin.sites import site
from django.contrib.auth import get_user_model
from django.core import signing
from django.core.management import call_command
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from feed.models import Activity
from habits.models import CheckIn, Habit
from integrations import github
from integrations.models import GitHubAccount, GitHubHabitLink

User = get_user_model()
STATUS = reverse("github")
CONNECT = reverse("github-connect")
FINISH = reverse("github-connect-finish")
SYNC = reverse("github-sync")
TOKEN = "gho_secret_token_123"

# Friday 20 Nov 2026, 07:45 in Kathmandu (UTC+5:45).
NOW = datetime(2026, 11, 20, 2, 0, tzinfo=dt_timezone.utc)
TODAY = date(2026, 11, 20)
YESTERDAY = TODAY - timedelta(days=1)
LONG_AGO = datetime(2026, 10, 1, 6, 0, tzinfo=dt_timezone.utc)


def set_now(monkeypatch, moment):
    monkeypatch.setattr(timezone, "now", lambda: moment)


@pytest.fixture(autouse=True)
def frozen_clock(monkeypatch):
    set_now(monkeypatch, NOW)


@pytest.fixture(autouse=True)
def github_app(settings):
    settings.GITHUB_CLIENT_ID = "client-id-1"
    settings.GITHUB_CLIENT_SECRET = "client-secret-1"
    settings.GITHUB_REDIRECT_URI = "http://localhost:5173/github/callback"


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


def make_habit(owner, name="Code", created=LONG_AGO, **fields):
    habit = Habit.objects.create(owner=owner, name=name, **fields)
    Habit.objects.filter(pk=habit.pk).update(created_at=created)
    habit.refresh_from_db()
    return habit


def connect(user, login="octo", github_id=101):
    account = GitHubAccount(user=user, github_id=github_id, login=login)
    account.access_token = TOKEN
    account.save()
    return account


def push(event_id, at, repo="octo/app", kind="PushEvent"):
    """A GitHub event as the events API lists it. `at` is a UTC datetime."""
    return {
        "id": str(event_id),
        "type": kind,
        "repo": {"id": 1, "name": repo},
        "created_at": at.strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def commit(sha, at, author="octo"):
    """A commit as GitHub's commits API lists it. `at` is a UTC datetime."""
    stamp = at.strftime("%Y-%m-%dT%H:%M:%SZ")
    return {
        "sha": sha,
        "commit": {"committer": {"date": stamp}, "author": {"date": stamp}, "message": "x"},
        "author": {"login": author},
    }


def answer(status_code=200, data=None):
    response = mock.Mock(status_code=status_code)
    response.json.return_value = data
    if status_code >= 400:
        response.raise_for_status.side_effect = requests.HTTPError(str(status_code))
    return response


class FakeGitHub:
    """Plays GitHub's API. Change the attributes to change what it says."""

    def __init__(self):
        self.user = {"id": 101, "login": "octo"}
        self.events = []  # newest first, like GitHub
        # {"owner/name": [commit, ...]} newest first, or "empty" (409) / 401; others 404
        self.commits = {}
        self.token_answer = {"access_token": TOKEN, "token_type": "bearer", "scope": ""}
        self.events_status = 200
        self.down = False  # True: every request fails to connect
        self.renamed_to = None  # a new login: the old one gives 404
        self.calls = []

    def _check(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        if self.down:
            raise requests.ConnectionError("no route")

    def get(self, url, headers=None, params=None, timeout=None):
        self._check("GET", url, headers=headers, params=params)
        assert timeout, "every request needs a timeout"
        if url == f"{github.API}/user":
            return answer(200, self.user)
        if url.startswith(f"{github.API}/repos/") and url.endswith("/commits"):
            repo = url[len(f"{github.API}/repos/") : -len("/commits")]
            if repo not in self.commits:
                return answer(404, {"message": "Not Found"})
            if self.commits[repo] == "empty":
                return answer(409, {"message": "Git Repository is empty."})
            if self.commits[repo] == 401:
                return answer(401, {"message": "Bad credentials"})
            return answer(200, self.commits[repo])
        if url.startswith(f"{github.API}/users/"):
            login = url.split("/")[4]
            if self.renamed_to and login != self.renamed_to:
                return answer(404, {"message": "Not Found"})
            return answer(self.events_status, self.events)
        raise AssertionError(f"unexpected GET {url}")

    def post(self, url, data=None, headers=None, timeout=None):
        self._check("POST", url, data=data, headers=headers)
        assert url == github.TOKEN_URL
        return answer(200, self.token_answer)

    def delete(self, url, auth=None, json=None, headers=None, timeout=None):
        self._check("DELETE", url, auth=auth, json=json)
        return answer(204)

    def gets(self):
        return [call for call in self.calls if call[0] == "GET"]


@pytest.fixture
def fake_github(monkeypatch):
    fake = FakeGitHub()
    monkeypatch.setattr(requests, "get", fake.get)
    monkeypatch.setattr(requests, "post", fake.post)
    monkeypatch.setattr(requests, "delete", fake.delete)
    return fake


def finish(user, code="code-1", state=None):
    state = github.make_state(user) if state is None else state
    return client_for(user).post(FINISH, {"code": code, "state": state}, format="json")


def link(user, habit, repo=""):
    return client_for(user).put(
        reverse("habit-github", args=[habit.pk]), {"repo": repo}, format="json"
    )


def sync(user):
    return client_for(user).post(SYNC)


# --- Status --------------------------------------------------------------------------


def test_needs_login(db):
    for method, url in [("get", STATUS), ("post", CONNECT), ("post", FINISH), ("post", SYNC)]:
        assert getattr(APIClient(), method)(url).status_code == 401


def test_status_when_not_connected(sam):
    response = client_for(sam).get(STATUS)

    assert response.status_code == 200
    assert response.data == {
        "available": True,
        "connected": False,
        "login": None,
        "profile_url": None,
        "connected_at": None,
        "last_synced_at": None,
        "last_sync_error": "",
        "habits": [],
    }


def test_status_says_unavailable_without_a_github_app(settings, sam):
    settings.GITHUB_CLIENT_SECRET = ""
    assert client_for(sam).get(STATUS).data["available"] is False


def test_status_when_connected_lists_linked_habits(sam):
    connect(sam)
    code = make_habit(sam, "Code", icon="💻")
    make_habit(sam, "Read")  # not linked
    archived = make_habit(sam, "Old", archived=True)
    GitHubHabitLink.objects.create(habit=code, repo="octo/app")
    GitHubHabitLink.objects.create(habit=archived)

    data = client_for(sam).get(STATUS).data

    assert data["connected"] is True
    assert data["login"] == "octo"
    assert data["profile_url"] == "https://github.com/octo"
    assert data["habits"] == [{"habit": code.pk, "name": "Code", "icon": "💻", "repo": "octo/app"}]


# --- Connecting ----------------------------------------------------------------------


def test_connect_gives_the_github_page_with_a_state_for_this_user(sam):
    response = client_for(sam).post(CONNECT)

    assert response.status_code == 200
    url = urlparse(response.data["authorize_url"])
    query = parse_qs(url.query)
    assert f"{url.scheme}://{url.netloc}{url.path}" == github.AUTHORIZE_URL
    assert query["client_id"] == ["client-id-1"]
    assert query["redirect_uri"] == ["http://localhost:5173/github/callback"]
    assert "scope" not in query  # public information only
    assert github.state_is_valid(query["state"][0], sam)


def test_connect_is_off_without_a_github_app(settings, sam):
    settings.GITHUB_CLIENT_ID = ""
    assert client_for(sam).post(CONNECT).status_code == 503
    assert finish(sam).status_code == 503


def test_finish_connects_and_stores_the_token_encrypted(sam, fake_github):
    response = finish(sam, code="abc")

    assert response.status_code == 200
    assert response.data["connected"] is True
    assert response.data["login"] == "octo"
    account = GitHubAccount.objects.get(user=sam)
    assert account.github_id == 101
    assert account.access_token == TOKEN
    assert TOKEN not in account.access_token_encrypted
    # The code went to GitHub with our secret; the token was used to ask who it is.
    method, url, kwargs = fake_github.calls[0]
    assert kwargs["data"]["code"] == "abc"
    assert kwargs["data"]["client_secret"] == "client-secret-1"
    assert fake_github.gets()[0][2]["headers"]["Authorization"] == f"Bearer {TOKEN}"


def test_finish_refuses_someone_elses_state(sam, aarav, fake_github):
    response = finish(sam, state=github.make_state(aarav))

    assert response.status_code == 400
    assert "state" in response.data
    assert fake_github.calls == []  # GitHub wasn't even asked
    assert not GitHubAccount.objects.exists()


def test_finish_refuses_a_made_up_state(sam, fake_github):
    assert finish(sam, state="not-signed").status_code == 400


def test_finish_refuses_an_old_state(sam, fake_github):
    state = github.make_state(sam)
    later = signing.time.time() + github.STATE_MAX_AGE + 5
    with mock.patch.object(signing.time, "time", return_value=later):
        response = finish(sam, state=state)

    assert response.status_code == 400
    assert "state" in response.data


def test_finish_when_github_refuses_the_code(sam, fake_github):
    fake_github.token_answer = {"error": "bad_verification_code", "error_description": "..."}

    response = finish(sam)

    assert response.status_code == 400
    assert "code" in response.data
    assert not GitHubAccount.objects.exists()


def test_finish_when_github_is_down(sam, fake_github):
    fake_github.down = True

    response = finish(sam)

    assert response.status_code == 503
    assert not GitHubAccount.objects.exists()


def test_finish_when_github_answers_nonsense(sam, fake_github):
    fake_github.user = {"message": "odd"}
    assert finish(sam).status_code == 503


def test_one_github_account_belongs_to_one_user(sam, aarav, fake_github):
    connect(aarav, github_id=101)

    response = finish(sam)

    assert response.status_code == 400
    assert "another HabitSquad account" in response.data["detail"]
    assert not GitHubAccount.objects.filter(user=sam).exists()


def test_connecting_again_replaces_the_old_connection(sam, fake_github):
    connect(sam, login="old-name", github_id=5)
    fake_github.user = {"id": 202, "login": "new-name"}
    fake_github.token_answer = {"access_token": "gho_new"}

    assert finish(sam).status_code == 200

    account = GitHubAccount.objects.get(user=sam)
    assert (account.github_id, account.login, account.access_token) == (202, "new-name", "gho_new")


def test_disconnect_unlinks_habits_keeps_checkins_and_revokes_the_token(sam, fake_github):
    connect(sam)
    habit = make_habit(sam)
    GitHubHabitLink.objects.create(habit=habit)
    CheckIn.objects.create(habit=habit, date=TODAY, source=CheckIn.Source.GITHUB)

    response = client_for(sam).delete(STATUS)

    assert response.status_code == 204
    assert not GitHubAccount.objects.exists()
    assert not GitHubHabitLink.objects.exists()
    assert CheckIn.objects.count() == 1
    method, url, kwargs = fake_github.calls[-1]
    assert method == "DELETE"
    assert url == f"{github.API}/applications/client-id-1/grant"
    assert kwargs["auth"] == ("client-id-1", "client-secret-1")
    assert kwargs["json"] == {"access_token": TOKEN}


def test_disconnect_works_even_if_github_is_down(sam, fake_github):
    connect(sam)
    fake_github.down = True
    assert client_for(sam).delete(STATUS).status_code == 204
    assert not GitHubAccount.objects.exists()


def test_disconnect_when_not_connected(sam):
    assert client_for(sam).delete(STATUS).status_code == 404


# --- Linking habits ------------------------------------------------------------------


def test_link_a_habit_to_any_repository(sam):
    connect(sam)
    habit = make_habit(sam)

    response = link(sam, habit)

    assert response.status_code == 200
    assert response.data == {"habit": habit.pk, "repo": ""}
    assert GitHubHabitLink.objects.get(habit=habit).repo == ""


def test_link_a_habit_to_one_repository(sam):
    connect(sam)
    habit = make_habit(sam)
    assert link(sam, habit, "octo/hello-world").data["repo"] == "octo/hello-world"


@pytest.mark.parametrize(
    "typed",
    [
        "https://github.com/octo/hello.world",
        "github.com/octo/hello.world/",
        "https://www.github.com/octo/hello.world.git",
        "  octo/hello.world  ",
    ],
)
def test_link_accepts_a_github_address(sam, typed):
    connect(sam)
    habit = make_habit(sam)
    assert link(sam, habit, typed).data["repo"] == "octo/hello.world"


@pytest.mark.parametrize("typed", ["hello-world", "octo/hello world", "a/b/c", "https://gitlab.com/a/b"])
def test_link_refuses_something_that_isnt_a_repository(sam, typed):
    connect(sam)
    habit = make_habit(sam)

    response = link(sam, habit, typed)

    assert response.status_code == 400
    assert "repo" in response.data


def test_link_needs_github_connected(sam):
    habit = make_habit(sam)

    response = link(sam, habit)

    assert response.status_code == 400
    assert not GitHubHabitLink.objects.exists()


def test_cant_link_someone_elses_habit(sam, aarav):
    connect(sam)
    assert link(sam, make_habit(aarav)).status_code == 404


def test_changing_the_repository_starts_afresh(sam):
    connect(sam)
    habit = make_habit(sam)
    GitHubHabitLink.objects.create(habit=habit, repo="octo/app", last_event_id=50, last_commit_at=NOW)

    link(sam, habit, "Octo/App")  # only the capitals: nothing to start again
    assert GitHubHabitLink.objects.get(habit=habit).last_event_id == 50

    link(sam, habit, "octo/other")
    saved = GitHubHabitLink.objects.get(habit=habit)
    assert (saved.repo, saved.last_event_id, saved.last_commit_at) == ("octo/other", None, None)
    assert GitHubHabitLink.objects.count() == 1


def test_unlink_a_habit(sam):
    connect(sam)
    habit = make_habit(sam)
    GitHubHabitLink.objects.create(habit=habit)
    url = reverse("habit-github", args=[habit.pk])

    assert client_for(sam).delete(url).status_code == 204
    assert not GitHubHabitLink.objects.exists()
    assert client_for(sam).delete(url).status_code == 404


# --- Syncing -------------------------------------------------------------------------


@pytest.fixture
def linked(sam):
    """Sam connected GitHub and linked "Code" (any repository)."""
    connect(sam)
    habit = make_habit(sam)
    GitHubHabitLink.objects.create(habit=habit)
    return habit


def test_a_push_today_checks_the_habit_in(sam, linked, fake_github):
    fake_github.events = [push(10, NOW - timedelta(hours=1), repo="octo/app")]

    response = sync(sam)

    assert response.status_code == 200
    assert response.data["created"] == 1
    assert response.data["status"]["last_sync_error"] == ""
    assert response.data["status"]["last_synced_at"] is not None
    checkin = CheckIn.objects.get(habit=linked)
    assert (checkin.date, checkin.source, checkin.note) == (
        TODAY,
        CheckIn.Source.GITHUB,
        "Pushed to octo/app",
    )
    # Like any check-in, it shows in the feed.
    assert Activity.objects.get(checkin=checkin).actor == sam
    # The events of the saved username were read, with the token.
    method, url, kwargs = fake_github.gets()[0]
    assert url == f"{github.API}/users/octo/events"
    assert kwargs["headers"]["Authorization"] == f"Bearer {TOKEN}"


def test_push_days_are_the_users_own_days(sam, linked, fake_github):
    # 19 Nov 20:00 UTC is 20 Nov 01:45 in Kathmandu: today, not yesterday.
    fake_github.events = [push(10, datetime(2026, 11, 19, 20, 0, tzinfo=dt_timezone.utc))]

    sync(sam)

    assert list(CheckIn.objects.values_list("date", flat=True)) == [TODAY]


def test_pushes_today_and_yesterday_count_older_ones_dont(sam, linked, fake_github):
    fake_github.events = [
        push(12, NOW - timedelta(hours=1)),
        push(11, NOW - timedelta(days=1)),
        push(10, NOW - timedelta(days=2)),
    ]

    assert sync(sam).data["created"] == 2
    assert sorted(CheckIn.objects.values_list("date", flat=True)) == [YESTERDAY, TODAY]


def test_several_pushes_on_one_day_make_one_checkin(sam, linked, fake_github):
    fake_github.events = [push(12, NOW - timedelta(minutes=5)), push(11, NOW - timedelta(hours=1))]

    assert sync(sam).data["created"] == 1
    assert CheckIn.objects.count() == 1


def test_only_pushes_count(sam, linked, fake_github):
    fake_github.events = [
        push(11, NOW, kind="WatchEvent"),
        push(10, NOW, kind="IssuesEvent"),
    ]

    assert sync(sam).data["created"] == 0
    assert not CheckIn.objects.exists()


def test_odd_events_are_skipped(sam, linked, fake_github):
    fake_github.events = [
        {"id": "x", "type": "PushEvent", "repo": {"name": "a/b"}, "created_at": "2026-11-20T01:00:00Z"},
        {"type": "PushEvent"},
        "not an event",
        push(13, NOW).copy() | {"created_at": "yesterday"},
        push(12, NOW - timedelta(hours=1)),
    ]

    assert sync(sam).data["created"] == 1


# --- Habits linked to one repository: commits (instant) --------------------------------


@pytest.fixture
def repo_linked(sam):
    """Sam connected GitHub and linked "Code" to octo/app."""
    connect(sam)
    habit = make_habit(sam)
    GitHubHabitLink.objects.create(habit=habit, repo="octo/app")
    return habit


def test_a_commit_to_the_repository_checks_the_habit_in_straight_away(
    sam, repo_linked, fake_github
):
    # Pushed a minute ago: in the commits list already, not in the activity list yet.
    fake_github.commits = {"octo/app": [commit("abc", NOW - timedelta(minutes=1))]}

    response = sync(sam)

    assert response.data["created"] == 1
    saved = CheckIn.objects.get(habit=repo_linked)
    assert (saved.date, saved.source, saved.note) == (TODAY, "github", "Pushed to octo/app")
    # Asked for that repository's commits by the connected user, since yesterday
    # began in Kathmandu (19 Nov 00:00 = 18 Nov 18:15 UTC); the activity list isn't needed.
    [(_, url, kwargs)] = fake_github.gets()
    assert url == f"{github.API}/repos/octo/app/commits"
    assert kwargs["params"] == {"author": "octo", "since": "2026-11-18T18:15:00Z", "per_page": 100}
    assert GitHubAccount.objects.get().last_sync_error == ""


def test_commits_today_and_yesterday_count(sam, repo_linked, fake_github):
    fake_github.commits = {
        "octo/app": [
            commit("b", NOW - timedelta(hours=1)),
            commit("a", NOW - timedelta(days=1)),
        ]
    }

    assert sync(sam).data["created"] == 2
    assert set(CheckIn.objects.values_list("date", flat=True)) == {TODAY, YESTERDAY}


def test_a_repository_link_only_counts_that_repository(sam, repo_linked, fake_github):
    other = make_habit(sam, "Docs")
    GitHubHabitLink.objects.create(habit=other, repo="octo/docs")
    fake_github.commits = {"octo/app": [commit("a", NOW)], "octo/docs": []}

    sync(sam)

    assert CheckIn.objects.filter(habit=repo_linked).exists()
    assert not CheckIn.objects.filter(habit=other).exists()


def test_each_commit_is_used_once(sam, repo_linked, fake_github):
    fake_github.commits = {"octo/app": [commit("a", NOW - timedelta(minutes=5))]}
    sync(sam)
    client_for(sam).delete(f"{reverse('habit-checkins', args=[repo_linked.pk])}{TODAY}/")

    assert sync(sam).data["created"] == 0  # the undo sticks
    assert not CheckIn.objects.exists()

    fake_github.commits["octo/app"].insert(0, commit("b", NOW))  # a new commit counts
    assert sync(sam).data["created"] == 1


def test_a_private_or_missing_repository_is_reported(sam, repo_linked, fake_github):
    other = make_habit(sam, "Docs")
    GitHubHabitLink.objects.create(habit=other, repo="octo/docs")
    fake_github.commits = {"octo/docs": [commit("a", NOW)]}  # octo/app: 404

    response = sync(sam)

    assert response.data["created"] == 1  # the other habit still synced
    assert response.data["status"]["last_sync_error"] == (
        "Couldn't read octo/app: it must be a public repository."
    )


def test_an_empty_repository_is_fine(sam, repo_linked, fake_github):
    fake_github.commits = {"octo/app": "empty"}

    response = sync(sam)

    assert response.data["created"] == 0
    assert response.data["status"]["last_sync_error"] == ""


def test_repository_and_any_repository_links_together(sam, linked, fake_github):
    docs = make_habit(sam, "Docs")
    GitHubHabitLink.objects.create(habit=docs, repo="octo/docs")
    fake_github.events = [push(10, NOW - timedelta(hours=1), repo="octo/other")]
    fake_github.commits = {"octo/docs": [commit("a", NOW - timedelta(hours=1))]}

    assert sync(sam).data["created"] == 2
    assert CheckIn.objects.filter(habit__in=[linked, docs]).count() == 2


def test_removed_access_is_reported_for_repository_links_too(sam, repo_linked, fake_github):
    fake_github.commits = {"octo/app": 401}

    response = sync(sam)

    assert "Connect GitHub again" in response.data["status"]["last_sync_error"]


def test_already_done_days_stay_as_they_are(sam, linked, fake_github):
    CheckIn.objects.create(habit=linked, date=TODAY, note="by hand")
    fake_github.events = [push(10, NOW - timedelta(hours=1))]

    assert sync(sam).data["created"] == 0
    checkin = CheckIn.objects.get()
    assert (checkin.note, checkin.source) == ("by hand", CheckIn.Source.MANUAL)


def test_an_undone_automatic_checkin_stays_undone(sam, linked, fake_github):
    fake_github.events = [push(10, NOW - timedelta(hours=1))]
    sync(sam)
    checkin_url = reverse("habit-checkin-detail", args=[linked.pk, TODAY.isoformat()])
    assert client_for(sam).delete(checkin_url).status_code == 204

    assert sync(sam).data["created"] == 0
    assert not CheckIn.objects.exists()

    # A new push is new activity, so it counts again.
    fake_github.events.insert(0, push(11, NOW))
    assert sync(sam).data["created"] == 1


def test_pushes_before_the_habit_was_created_dont_count(sam, fake_github):
    connect(sam)
    habit = make_habit(sam, created=NOW)  # created today
    GitHubHabitLink.objects.create(habit=habit)
    fake_github.events = [push(10, NOW - timedelta(days=1))]

    assert sync(sam).data["created"] == 0


def test_a_newly_linked_habit_counts_earlier_pushes_from_today(sam, linked, fake_github):
    fake_github.events = [push(10, NOW - timedelta(hours=1))]
    sync(sam)
    later = make_habit(sam, "Later")
    link(sam, later)

    assert sync(sam).data["created"] == 1
    assert CheckIn.objects.filter(habit=later, date=TODAY).exists()


def test_archived_habits_arent_checked_in(sam, linked, fake_github):
    Habit.objects.filter(pk=linked.pk).update(archived=True)
    fake_github.events = [push(10, NOW)]

    assert sync(sam).data["created"] == 0
    assert fake_github.calls == []  # nothing to do, so GitHub isn't asked


def test_sync_follows_a_changed_github_username(sam, linked, fake_github):
    fake_github.renamed_to = "octo-new"
    fake_github.user = {"id": 101, "login": "octo-new"}
    fake_github.events = [push(10, NOW)]

    assert sync(sam).data["created"] == 1
    assert GitHubAccount.objects.get().login == "octo-new"


def test_sync_reports_removed_access(sam, linked, fake_github):
    fake_github.events_status = 401

    response = sync(sam)

    assert response.status_code == 200
    assert response.data["created"] == 0
    assert "Connect GitHub again" in response.data["status"]["last_sync_error"]


def test_sync_reports_github_being_down_then_clears_it(sam, linked, fake_github):
    fake_github.down = True
    assert sync(sam).data["status"]["last_sync_error"] == "Couldn't reach GitHub."

    fake_github.down = False
    assert sync(sam).data["status"]["last_sync_error"] == ""


def test_sync_when_the_token_cant_be_read(settings, sam, linked, fake_github):
    settings.SECRET_KEY = "a-different-secret-key"

    response = sync(sam)

    assert "connect GitHub again" in response.data["status"]["last_sync_error"]
    assert fake_github.calls == []


def test_sync_needs_github_connected(sam):
    assert sync(sam).status_code == 400


def test_sync_command_syncs_everyone_with_linked_habits(sam, aarav, linked, fake_github):
    connect(aarav, login="aarav-gh", github_id=202)  # connected, but no linked habit
    fake_github.events = [push(10, NOW)]
    out = StringIO()

    call_command("sync_github", stdout=out)

    assert "Synced 1 GitHub account(s), made 1 check-in(s)." in out.getvalue()
    assert [call[1] for call in fake_github.gets()] == [f"{github.API}/users/octo/events"]


# --- Check-ins show where they came from ---------------------------------------------


def test_checkins_say_where_they_came_from(sam, linked):
    client = client_for(sam)
    url = reverse("habit-checkins", args=[linked.pk])

    assert client.post(url, {}, format="json").data["source"] == "manual"
    CheckIn.objects.create(habit=linked, date=YESTERDAY, source=CheckIn.Source.GITHUB)
    assert [c["source"] for c in client.get(url).data] == ["github", "manual"]


# --- Admin ---------------------------------------------------------------------------


def test_admin_never_shows_the_token(sam):
    connect(sam)
    admin_user = make_user("boss")
    admin_user.is_staff = admin_user.is_superuser = True
    admin_user.save()
    client = APIClient()
    client.force_login(admin_user)
    account = GitHubAccount.objects.get(user=sam)

    page = client.get(reverse("admin:integrations_githubaccount_change", args=[account.pk]))

    assert page.status_code == 200
    assert account.access_token_encrypted not in page.content.decode()
    assert TOKEN not in page.content.decode()
    assert GitHubHabitLink in site._registry
