from django.shortcuts import get_object_or_404
from drf_spectacular.utils import OpenApiExample, OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from habits.models import Habit

from . import github, services
from .models import GitHubAccount, GitHubHabitLink
from .serializers import (
    ConnectFinishSerializer,
    ConnectStartSerializer,
    GitHubStatusSerializer,
    HabitLinkResultSerializer,
    HabitLinkSerializer,
    SyncResultSerializer,
)

NOT_SET_UP = "Connecting GitHub isn't set up on this server."
CANT_REACH = "Couldn't reach GitHub. Please try again in a moment."
NOT_CONNECTED = "Connect your GitHub account first."
PUBLIC_ONLY = (
    "Only **public** activity is read (the app asks GitHub for no extra permissions), "
    "so pushes to private repositories don't count."
)


def status_of(user) -> dict:
    account = GitHubAccount.objects.filter(user=user).first()
    links = (
        GitHubHabitLink.objects.filter(habit__owner=user, habit__archived=False)
        .select_related("habit")
        .order_by("habit__created_at", "habit__id")
    )
    return {
        "available": github.is_configured(),
        "connected": account is not None,
        "login": account.login if account else None,
        "profile_url": f"https://github.com/{account.login}" if account else None,
        "connected_at": account.connected_at if account else None,
        "last_synced_at": account.last_synced_at if account else None,
        "last_sync_error": account.last_sync_error if account else "",
        "habits": list(links) if account else [],
    }


def status_response(user, code=status.HTTP_200_OK) -> Response:
    return Response(GitHubStatusSerializer(status_of(user)).data, status=code)


def not_set_up() -> Response:
    return Response({"detail": NOT_SET_UP}, status=status.HTTP_503_SERVICE_UNAVAILABLE)


@extend_schema(tags=["github"])
class GitHubView(APIView):
    """GET / DELETE /api/github/"""

    @extend_schema(
        summary="My GitHub connection",
        description="Whether GitHub is connected, which account, when it last synced (and "
        "why it failed, if it did), and the habits checked in from GitHub. " + PUBLIC_ONLY,
        responses=GitHubStatusSerializer,
    )
    def get(self, request):
        return status_response(request.user)

    @extend_schema(
        summary="Disconnect GitHub",
        description="Forgets the account, unlinks all habits (their check-ins stay) and "
        "tells GitHub to cancel the app's access. 404 if GitHub isn't connected.",
        responses={204: None},
    )
    def delete(self, request):
        account = get_object_or_404(GitHubAccount, user=request.user)
        services.disconnect(account)
        return Response(status=status.HTTP_204_NO_CONTENT)


@extend_schema(tags=["github"])
class GitHubConnectView(APIView):
    """POST /api/github/connect/"""

    @extend_schema(
        summary="Start connecting GitHub",
        description=(
            "Gives the GitHub page to send the browser to. There the person agrees, and "
            "GitHub sends them back to the frontend's `/github/callback` page with `code` "
            "and `state`, which go to **POST /api/github/connect/finish/** (within 10 "
            "minutes). " + PUBLIC_ONLY + "\n\n503 if the server has no GitHub app set up."
        ),
        request=None,
        responses={
            200: ConnectStartSerializer,
            503: OpenApiResponse(description=NOT_SET_UP),
        },
    )
    def post(self, request):
        if not github.is_configured():
            return not_set_up()
        return Response({"authorize_url": github.authorize_url(request.user)})


@extend_schema(tags=["github"])
class GitHubConnectFinishView(APIView):
    """POST /api/github/connect/finish/"""

    throttle_scope = "github_connect"

    @extend_schema(
        summary="Finish connecting GitHub",
        description=(
            "Send the `code` and `state` GitHub added to the return address. Connecting "
            "again replaces the old connection. A GitHub account can belong to only one "
            "HabitSquad account.\n\n"
            "400 if the state isn't yours or is over 10 minutes old, or GitHub refuses the "
            "code (it works only once). 503 if GitHub can't be reached."
        ),
        request=ConnectFinishSerializer,
        responses={
            200: GitHubStatusSerializer,
            503: OpenApiResponse(description=CANT_REACH),
        },
    )
    def post(self, request):
        if not github.is_configured():
            return not_set_up()
        data = ConnectFinishSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        if not github.state_is_valid(data.validated_data["state"], request.user):
            return Response(
                {"state": ["This GitHub link has expired or isn't yours. Try connecting again."]},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            token = github.exchange_code(data.validated_data["code"])
            if token is None:
                return Response(
                    {"code": ["GitHub didn't accept this. Try connecting again."]},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            services.connect(request.user, token)
        except services.AlreadyConnected:
            return Response(
                {"detail": "This GitHub account is already connected to another HabitSquad account."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except github.GitHubError:
            return Response({"detail": CANT_REACH}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        return status_response(request.user)


@extend_schema(tags=["github"])
class GitHubSyncView(APIView):
    """POST /api/github/sync/"""

    throttle_scope = "github_sync"

    @extend_schema(
        summary="Sync GitHub now",
        description=(
            "Checks in linked habits from new pushes right away, instead of waiting for "
            "the automatic sync (every 15 minutes). Pushes on **today or yesterday** (your "
            "time zone) count; each push is used once, so an undone automatic check-in "
            "stays undone. GitHub itself can take a while to list a new push.\n\n"
            "If GitHub can't be read, `created` is 0 and `status.last_sync_error` says "
            "why. 400 if GitHub isn't connected."
        ),
        request=None,
        responses=SyncResultSerializer,
    )
    def post(self, request):
        account = GitHubAccount.objects.filter(user=request.user).first()
        if account is None:
            return Response({"detail": NOT_CONNECTED}, status=status.HTTP_400_BAD_REQUEST)
        created = services.sync_account(account, request)
        return Response(
            SyncResultSerializer({"created": created, "status": status_of(request.user)}).data
        )


@extend_schema(tags=["github"])
class HabitGitHubView(APIView):
    """PUT / DELETE /api/habits/<habit_id>/github/"""

    def get_habit(self) -> Habit:
        return get_object_or_404(Habit, pk=self.kwargs["habit_id"], owner=self.request.user)

    @extend_schema(
        summary="Check a habit in from GitHub",
        description=(
            "From now on a push to GitHub ticks this habit off for that day. Send `repo` "
            "to count only one repository, or leave it empty for any. Sending again "
            "changes the repository. 400 if GitHub isn't connected. " + PUBLIC_ONLY
        ),
        request=HabitLinkSerializer,
        responses=HabitLinkResultSerializer,
        examples=[
            OpenApiExample("Any repository", value={"repo": ""}, request_only=True),
            OpenApiExample(
                "One repository", value={"repo": "octocat/hello-world"}, request_only=True
            ),
        ],
    )
    def put(self, request, habit_id):
        habit = self.get_habit()
        if not GitHubAccount.objects.filter(user=request.user).exists():
            return Response({"detail": NOT_CONNECTED}, status=status.HTTP_400_BAD_REQUEST)
        data = HabitLinkSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        link = services.link_habit(habit, data.validated_data["repo"])
        return Response(HabitLinkResultSerializer(link).data)

    @extend_schema(
        summary="Stop checking a habit in from GitHub",
        description="Its check-ins stay. 404 if it isn't linked.",
        responses={204: None},
    )
    def delete(self, request, habit_id):
        link = get_object_or_404(GitHubHabitLink, habit=self.get_habit())
        link.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
