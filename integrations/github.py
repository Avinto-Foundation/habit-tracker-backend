"""Talking to GitHub: the "Connect GitHub" (OAuth) flow and reading someone's pushes
and commits.

Connecting works like "Sign in with Google", but for permission rather than login:

1. We send the person to GitHub's authorize page (`authorize_url`), with a signed
   `state` that says who asked, so nobody can slip their own GitHub account into
   someone else's profile.
2. GitHub sends them back to the frontend with `?code=...&state=...`; the frontend
   gives both to our API.
3. We swap the code for an access token (`exchange_code`, uses our client secret,
   so only the server can do it) and ask GitHub who it belongs to (`get_user`).

We ask for no scopes, so the token can only see **public** activity and can't
change anything. Pushes to private repositories don't count.

Everything GitHub returns is checked before use; any network trouble or odd answer
becomes `GitHubError`.
"""

from datetime import datetime, timezone as dt_timezone
from urllib.parse import urlencode

import requests
from django.conf import settings
from django.core import signing

AUTHORIZE_URL = "https://github.com/login/oauth/authorize"
TOKEN_URL = "https://github.com/login/oauth/access_token"
API = "https://api.github.com"
TIMEOUT = 10  # seconds
STATE_SALT = "integrations.github.connect"
STATE_MAX_AGE = 10 * 60  # seconds to finish connecting


class GitHubError(Exception):
    """GitHub couldn't be reached or answered something unexpected."""


class TokenRevoked(GitHubError):
    """The person removed our access on GitHub (the token no longer works)."""


class NotFound(GitHubError):
    """GitHub says there's no such user (e.g. they changed their username), or no such
    public repository."""


class EmptyRepository(GitHubError):
    """The repository exists but has no commits yet."""


def is_configured() -> bool:
    return bool(settings.GITHUB_CLIENT_ID and settings.GITHUB_CLIENT_SECRET)


# --- Connecting (OAuth) -------------------------------------------------------------


def make_state(user) -> str:
    return signing.dumps({"user": user.pk}, salt=STATE_SALT)


def state_is_valid(state: str, user) -> bool:
    """True if `state` was made for this user in the last 10 minutes."""
    try:
        data = signing.loads(state, salt=STATE_SALT, max_age=STATE_MAX_AGE)
    except signing.BadSignature:  # also covers "expired"
        return False
    return isinstance(data, dict) and data.get("user") == user.pk


def authorize_url(user) -> str:
    query = {
        "client_id": settings.GITHUB_CLIENT_ID,
        "redirect_uri": settings.GITHUB_REDIRECT_URI,
        # No "scope": the token can read public information only.
        "state": make_state(user),
        "allow_signup": "true",
    }
    return f"{AUTHORIZE_URL}?{urlencode(query)}"


def exchange_code(code: str) -> str | None:
    """The access token for `code`, or None if GitHub refuses the code (wrong,
    already used or too old)."""
    try:
        response = requests.post(
            TOKEN_URL,
            data={
                "client_id": settings.GITHUB_CLIENT_ID,
                "client_secret": settings.GITHUB_CLIENT_SECRET,
                "code": code,
                "redirect_uri": settings.GITHUB_REDIRECT_URI,
            },
            headers={"Accept": "application/json"},
            timeout=TIMEOUT,
        )
        response.raise_for_status()
        data = response.json()
    except (requests.RequestException, ValueError) as error:
        raise GitHubError("Couldn't reach GitHub.") from error
    if not isinstance(data, dict):
        raise GitHubError("GitHub answered something unexpected.")
    token = data.get("access_token")
    if isinstance(token, str) and token:
        return token
    if data.get("error"):  # e.g. "bad_verification_code"
        return None
    raise GitHubError("GitHub answered something unexpected.")


def revoke(token: str) -> None:
    """Tell GitHub we're done with this token (best effort: never raises)."""
    try:
        requests.delete(
            f"{API}/applications/{settings.GITHUB_CLIENT_ID}/grant",
            auth=(settings.GITHUB_CLIENT_ID, settings.GITHUB_CLIENT_SECRET),
            json={"access_token": token},
            headers=_headers(),
            timeout=TIMEOUT,
        )
    except requests.RequestException:
        pass


# --- Reading -----------------------------------------------------------------------


def _headers(token: str | None = None) -> dict:
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _get(path: str, token: str, params: dict | None = None):
    try:
        response = requests.get(
            f"{API}{path}", headers=_headers(token), params=params, timeout=TIMEOUT
        )
    except requests.RequestException as error:
        raise GitHubError("Couldn't reach GitHub.") from error
    if response.status_code == 401:
        raise TokenRevoked("GitHub access was removed. Connect GitHub again.")
    if response.status_code == 404:
        raise NotFound("GitHub couldn't find that.")
    if response.status_code == 409:  # e.g. the repository is empty
        raise EmptyRepository("The repository has no commits yet.")
    if response.status_code != 200:
        raise GitHubError(f"GitHub answered with an error ({response.status_code}).")
    try:
        return response.json()
    except ValueError as error:
        raise GitHubError("GitHub answered something unexpected.") from error


def get_user(token: str) -> dict:
    """{"id": int, "login": str} of the token's owner."""
    data = _get("/user", token)
    if (
        not isinstance(data, dict)
        or not isinstance(data.get("id"), int)
        or not isinstance(data.get("login"), str)
    ):
        raise GitHubError("GitHub answered something unexpected.")
    return {"id": data["id"], "login": data["login"]}


def recent_pushes(login: str, token: str) -> list[dict]:
    """The person's recent pushes (newest 100 events, GitHub keeps ~90 days), oldest
    first, each as {"id": int, "repo": "owner/name", "created_at": "ISO time"}.

    GitHub can take from a few seconds up to a few hours to list a new event.
    """
    events = _get(f"/users/{login}/events", token, params={"per_page": 100})
    if not isinstance(events, list):
        raise GitHubError("GitHub answered something unexpected.")
    pushes = []
    for event in events:
        try:
            if event["type"] != "PushEvent":
                continue
            pushes.append(
                {
                    "id": int(event["id"]),
                    "repo": str(event["repo"]["name"]),
                    "created_at": str(event["created_at"]),
                }
            )
        except (KeyError, TypeError, ValueError):
            continue  # skip anything odd rather than failing the whole sync
    return sorted(pushes, key=lambda push: push["id"])


def recent_commits(repo: str, author: str, since: datetime, token: str) -> list[dict]:
    """Commits to `repo` ("owner/name") by the GitHub user `author`, made since
    `since`, oldest first, each as {"sha": str, "repo": repo, "created_at": "ISO time"}.

    Unlike the events list, a commit shows up here as soon as it's pushed. Only
    public repositories can be read (we ask for no permissions): a private or
    missing one gives NotFound.
    """
    params = {
        "author": author,
        "since": since.astimezone(dt_timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "per_page": 100,
    }
    try:
        data = _get(f"/repos/{repo}/commits", token, params=params)
    except EmptyRepository:
        return []
    if not isinstance(data, list):
        raise GitHubError("GitHub answered something unexpected.")
    commits = []
    for item in data:
        try:
            commits.append(
                {
                    "sha": str(item["sha"]),
                    "repo": repo,
                    # When the commit was made (also for commits edited on github.com).
                    "created_at": str(item["commit"]["committer"]["date"]),
                }
            )
        except (KeyError, TypeError):
            continue  # skip anything odd rather than failing the whole sync
    return sorted(commits, key=lambda commit: commit["created_at"])
