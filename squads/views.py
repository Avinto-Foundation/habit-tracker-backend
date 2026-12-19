from collections import defaultdict

from django.db import IntegrityError, transaction
from django.db.models import Count
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import OpenApiExample, OpenApiResponse, extend_schema
from rest_framework import generics, status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from badges import services as badges
from challenges.services import drop_upcoming
from feed import services as feed_services
from habits.models import Habit
from habits.streaks import shared_habits
from notifications import services as notifications
from premium import services as premium

from . import services
from .models import MAX_MEMBERS, Membership, Squad, SquadInvite
from .serializers import (
    InviteCreateSerializer,
    MyInviteSerializer,
    PendingInviteSerializer,
    SquadDetailSerializer,
    SquadSummarySerializer,
    SquadWriteSerializer,
    role_of,
)

NOT_A_MEMBER = OpenApiResponse(description="No such squad, or you're not in it.")
OWNER_ONLY = OpenApiResponse(description="Only the squad owner can do that.")
ONLY_MEMBERS = (
    "Only members can see a squad; for anyone else it doesn't exist (404), so nobody "
    "can find out which squads there are."
)


def my_squad(request, pk) -> Squad:
    """The squad with this id, if the logged-in user is in it; otherwise 404."""
    return get_object_or_404(
        Squad.objects.select_related("owner"), pk=pk, memberships__user=request.user
    )


def check_owner(squad: Squad, user) -> None:
    if squad.owner_id != user.pk:
        raise PermissionDenied("Only the squad owner can do that.")


def members_with_habits(squad: Squad, viewer) -> list[dict]:
    """Every member, oldest first, with the habits they share and their streaks.

    One query for the members and two for all their habits and check-ins together,
    however many members there are. Streaks use each member's own time zone.
    """
    # Deactivated accounts are left out (their membership is kept if they come back).
    memberships = list(squad.memberships.filter(user__is_active=True).select_related("user"))
    habits = (
        Habit.objects.filter(
            owner__in=[m.user_id for m in memberships],
            archived=False,
            visibility=Habit.Visibility.FRIENDS,
        )
        .prefetch_related("checkins")
        .order_by("created_at", "id")
    )
    by_owner = defaultdict(list)
    for habit in habits:
        by_owner[habit.owner_id].append(habit)
    already = feed_services.nudged_today(viewer, [m.user for m in memberships])

    return [
        {
            "user": m.user,
            "role": role_of(squad, m.user),
            "joined_at": m.joined_at,
            "habits": shared_habits(m.user, by_owner[m.user_id]),
            # Squad mates may always nudge each other (see feed.services.may_nudge).
            **feed_services.nudge_info(
                viewer, m.user, by_owner[m.user_id], True, m.user_id in already
            ),
        }
        for m in memberships
    ]


def detail_response(request, squad: Squad, code=status.HTTP_200_OK) -> Response:
    context = {"request": request, "members": members_with_habits(squad, request.user)}
    return Response(SquadDetailSerializer(squad, context=context).data, status=code)


# --- Squads ---------------------------------------------------------------------


class SquadListCreateView(generics.GenericAPIView):
    """GET / POST /api/squads/"""

    serializer_class = SquadWriteSerializer

    @extend_schema(
        summary="My squads",
        description="Every squad you're in, sorted by name, with your role "
        "(`owner` or `member`) and how many members it has.",
        tags=["squads"],
        responses={200: SquadSummarySerializer(many=True)},
    )
    def get(self, request):
        # Pick my squads in a subquery, so the count includes every member (filtering
        # on memberships directly would only count me).
        mine = Membership.objects.filter(user=request.user).values("squad")
        squads = (
            Squad.objects.filter(pk__in=mine)
            .select_related("owner")
            .annotate(member_count=Count("memberships"))
            .order_by("name", "id")
        )
        return Response(
            SquadSummarySerializer(squads, many=True, context={"request": request}).data
        )

    @extend_schema(
        summary="Create a squad",
        description=(
            "You become its **owner** and first member. Then invite friends (up to "
            f"{MAX_MEMBERS} people in a squad). Only `name` is required; the icon "
            "defaults to 👥."
        ),
        tags=["squads"],
        examples=[
            OpenApiExample(
                "Create",
                value={"name": "Morning runners", "icon": "🏃", "description": "5 km before 8"},
                request_only=True,
            )
        ],
        responses={201: SquadDetailSerializer},
    )
    def post(self, request):
        serializer = SquadWriteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        premium.check_can_create_squad(request.user)  # free plan: 2 squads you own
        with transaction.atomic():
            squad = serializer.save(owner=request.user)
            Membership.objects.create(squad=squad, user=request.user)
            badges.joined_squad(request.user, request)
        return detail_response(request, squad, status.HTTP_201_CREATED)


class SquadDetailView(generics.GenericAPIView):
    """GET / PATCH / DELETE /api/squads/<id>/"""

    serializer_class = SquadWriteSerializer

    @extend_schema(
        summary="A squad's page",
        description=(
            "The squad with its **members** (oldest first) and, for each member, the "
            "habits they share: current / best streak and whether they're done today (in "
            "that member's time zone). Private habits and check-in notes are never "
            "shown. `invites` lists invites still waiting for an answer (each holds a "
            f"place; at most {MAX_MEMBERS} members + invites). " + ONLY_MEMBERS
        ),
        tags=["squads"],
        responses={200: SquadDetailSerializer, 404: NOT_A_MEMBER},
    )
    def get(self, request, pk):
        return detail_response(request, my_squad(request, pk))

    @extend_schema(
        summary="Edit a squad",
        description="Owner only. Send just the fields to change.",
        tags=["squads"],
        examples=[OpenApiExample("Rename", value={"name": "Early birds"}, request_only=True)],
        responses={200: SquadDetailSerializer, 403: OWNER_ONLY, 404: NOT_A_MEMBER},
    )
    def patch(self, request, pk):
        squad = my_squad(request, pk)
        check_owner(squad, request.user)
        serializer = SquadWriteSerializer(squad, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return detail_response(request, squad)

    @extend_schema(
        summary="Delete a squad",
        description="Owner only. Removes the squad for everyone (members' habits are "
        "not affected).",
        tags=["squads"],
        responses={204: None, 403: OWNER_ONLY, 404: NOT_A_MEMBER},
    )
    def delete(self, request, pk):
        squad = my_squad(request, pk)
        check_owner(squad, request.user)
        squad.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class SquadLeaveView(generics.GenericAPIView):
    """POST /api/squads/<id>/leave/"""

    serializer_class = SquadSummarySerializer

    @extend_schema(
        summary="Leave a squad",
        description=(
            "Anyone can leave; nobody is told. If the **owner** leaves, the member who "
            "joined earliest becomes the owner. If you were the **last member**, the "
            "squad is deleted."
        ),
        tags=["squads"],
        request=None,
        responses={204: None, 404: NOT_A_MEMBER},
    )
    def post(self, request, pk):
        services.leave(my_squad(request, pk), request.user)
        return Response(status=status.HTTP_204_NO_CONTENT)


class SquadMemberRemoveView(generics.GenericAPIView):
    """DELETE /api/squads/<id>/members/<username>/"""

    serializer_class = SquadSummarySerializer

    @extend_schema(
        summary="Remove a member",
        description="Owner only. They aren't told, and can be invited again later. "
        "To leave yourself, use `leave/`.",
        tags=["squads"],
        responses={
            204: None,
            400: OpenApiResponse(description="Tried to remove yourself."),
            403: OWNER_ONLY,
            404: OpenApiResponse(description="No such squad of yours, or no such member."),
        },
    )
    def delete(self, request, pk, username):
        squad = my_squad(request, pk)
        check_owner(squad, request.user)
        membership = get_object_or_404(
            Membership, squad=squad, user__username__iexact=username
        )
        if membership.user_id == request.user.pk:
            raise ValidationError({"detail": "To leave the squad, use Leave instead."})
        membership.delete()
        drop_upcoming(squad, membership.user)
        return Response(status=status.HTTP_204_NO_CONTENT)


# --- Invites -----------------------------------------------------------------------


class SquadInviteCreateView(generics.GenericAPIView):
    """POST /api/squads/<id>/invites/"""

    serializer_class = InviteCreateSerializer
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "squad_invite"

    @extend_schema(
        summary="Invite a friend",
        description=(
            "Owner only. You can only invite your **friends**; they accept or decline "
            f"(nobody joins without saying yes). An invite holds a place: members + "
            f"pending invites can't be more than {MAX_MEMBERS}. Limited to 30 per hour."
        ),
        tags=["squads"],
        examples=[OpenApiExample("Invite", value={"username": "aarav"}, request_only=True)],
        responses={
            201: PendingInviteSerializer,
            400: OpenApiResponse(description='e.g. {"username": ["You can only invite friends."]}'),
            403: OWNER_ONLY,
            404: NOT_A_MEMBER,
        },
    )
    def post(self, request, pk):
        squad = my_squad(request, pk)
        check_owner(squad, request.user)
        serializer = InviteCreateSerializer(
            data=request.data, context={"request": request, "squad": squad}
        )
        serializer.is_valid(raise_exception=True)
        try:
            with transaction.atomic():
                invite = SquadInvite.objects.create(
                    squad=squad, from_user=request.user, to_user=serializer.validated_data["username"]
                )
        except IntegrityError:
            # Two taps at the same moment: the first one already made it.
            raise ValidationError({"username": ["You've already invited them."]}) from None
        notifications.squad_invite(invite, request)
        return Response(PendingInviteSerializer(invite).data, status=status.HTTP_201_CREATED)


class SquadInviteCancelView(generics.GenericAPIView):
    """DELETE /api/squads/<id>/invites/<invite_id>/"""

    serializer_class = PendingInviteSerializer

    @extend_schema(
        summary="Cancel an invite",
        description="Owner only. Takes back an invite that hasn't been answered yet.",
        tags=["squads"],
        responses={204: None, 403: OWNER_ONLY, 404: NOT_A_MEMBER},
    )
    def delete(self, request, pk, invite_id):
        squad = my_squad(request, pk)
        check_owner(squad, request.user)
        get_object_or_404(SquadInvite, pk=invite_id, squad=squad).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class MyInvitesView(generics.GenericAPIView):
    """GET /api/squads/invites/"""

    serializer_class = MyInviteSerializer

    @extend_schema(
        summary="Squad invites sent to me",
        description="Invites waiting for your answer, newest first.",
        tags=["squads"],
        responses={200: MyInviteSerializer(many=True)},
    )
    def get(self, request):
        invites = SquadInvite.objects.filter(to_user=request.user).select_related(
            "squad", "from_user"
        )
        return Response(MyInviteSerializer(invites, many=True, context={"request": request}).data)


def _my_invite(request, pk) -> SquadInvite:
    return get_object_or_404(
        SquadInvite.objects.select_related("squad"), pk=pk, to_user=request.user
    )


class InviteAcceptView(generics.GenericAPIView):
    """POST /api/squads/invites/<id>/accept/"""

    serializer_class = SquadDetailSerializer

    @extend_schema(
        summary="Accept a squad invite",
        description="You join the squad and get its page back.",
        tags=["squads"],
        request=None,
        responses={
            200: SquadDetailSerializer,
            400: OpenApiResponse(description="The squad is full."),
            404: OpenApiResponse(description="No such invite for you (maybe it was cancelled)."),
        },
    )
    def post(self, request, pk):
        invite = _my_invite(request, pk)
        with transaction.atomic():
            squad = Squad.objects.select_for_update().get(pk=invite.squad_id)
            already_in = services.is_member(squad, request.user)
            if not already_in and squad.memberships.count() >= MAX_MEMBERS:
                raise ValidationError({"detail": "This squad is full."})
            if not already_in:
                Membership.objects.create(squad=squad, user=request.user)
                badges.joined_squad(request.user, request)
            invite.delete()
        return detail_response(request, squad)


class InviteDeclineView(generics.GenericAPIView):
    """POST /api/squads/invites/<id>/decline/"""

    serializer_class = MyInviteSerializer

    @extend_schema(
        summary="Decline a squad invite",
        description="Deletes the invite; nobody is told.",
        tags=["squads"],
        request=None,
        responses={204: None, 404: OpenApiResponse(description="No such invite for you.")},
    )
    def post(self, request, pk):
        _my_invite(request, pk).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
