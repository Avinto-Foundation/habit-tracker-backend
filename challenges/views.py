from django.db import IntegrityError, transaction
from django.db.models import Prefetch
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import generics, status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from habits.dates import user_today
from pledges import services as pledges
from pledges.models import Pledge
from squads.views import my_squad

from . import services
from .models import MAX_OPEN_PER_SQUAD, Challenge, Participant
from .serializers import (
    ChallengeCreateSerializer,
    ChallengeDetailSerializer,
    ChallengeSerializer,
    JoinSerializer,
)

NOT_YOURS = OpenApiResponse(
    description="No such challenge, or it isn't in one of your squads (members only)."
)
ONLY_MEMBERS = "Only members of the challenge's squad can see it; for anyone else it's a 404."


def with_participants(queryset):
    return queryset.select_related("squad", "created_by").prefetch_related(
        Prefetch("participants", queryset=Participant.objects.select_related("user", "habit")),
        Prefetch(
            "pledges",
            queryset=Pledge.objects.filter(status__in=Pledge.WITH_MONEY),
            to_attr="money_pledges",
        ),
    )


def my_challenge(request, pk) -> Challenge:
    """The challenge, if it's in one of my squads; otherwise 404."""
    return get_object_or_404(
        with_participants(Challenge.objects.all()), pk=pk, squad__memberships__user=request.user
    )


def context_for(request) -> dict:
    return {"request": request, "today": user_today(request.user)}


def detail_response(request, pk, code=status.HTTP_200_OK) -> Response:
    challenge = my_challenge(request, pk)
    return Response(ChallengeDetailSerializer(challenge, context=context_for(request)).data, code)


class SquadChallengesView(generics.GenericAPIView):
    """GET / POST /api/squads/<id>/challenges/"""

    serializer_class = ChallengeCreateSerializer
    throttle_scope = "challenge_create"

    def get_throttles(self):
        return [ScopedRateThrottle()] if self.request.method == "POST" else []

    @extend_schema(
        summary="A squad's challenges",
        description="Newest start first. `status` and `me` are for you. Members only (404).",
        tags=["challenges"],
        responses={200: ChallengeSerializer(many=True)},
    )
    def get(self, request, pk):
        squad = my_squad(request, pk)
        challenges = with_participants(squad.challenges.all())
        return Response(ChallengeSerializer(challenges, many=True, context=context_for(request)).data)

    @extend_schema(
        summary="Start a challenge in a squad",
        description=(
            "Any member can. Starts today (your day) or up to 30 days ahead, lasts 3–60 "
            "days; `goal_days` defaults to all of them. Give `habit` to join it yourself. "
            "The other members get a notification. At most 5 not-finished challenges per "
            "squad; max 20 new ones per hour."
        ),
        tags=["challenges"],
        responses={
            201: ChallengeDetailSerializer,
            400: OpenApiResponse(description="A rule was broken (see the field)."),
            404: OpenApiResponse(description="No such squad, or you're not in it."),
        },
    )
    def post(self, request, pk):
        squad = my_squad(request, pk)
        context = context_for(request)
        serializer = ChallengeCreateSerializer(data=request.data, context=context)
        serializer.is_valid(raise_exception=True)
        today = context["today"]
        if sum(services.is_open(c, today) for c in squad.challenges.all()) >= MAX_OPEN_PER_SQUAD:
            raise ValidationError(
                {
                    "detail": f"A squad can have {MAX_OPEN_PER_SQUAD} challenges going at once. "
                    "Wait for one to finish."
                }
            )
        challenge = services.create(squad, request.user, request=request, **serializer.validated_data)
        return detail_response(request, challenge.pk, status.HTTP_201_CREATED)


class ChallengeDetailView(generics.GenericAPIView):
    """GET / DELETE /api/challenges/<id>/"""

    serializer_class = ChallengeDetailSerializer

    @extend_schema(
        summary="A challenge with its leaderboard",
        description=(
            "Everyone in it, most days done first, with the habit they picked (unless "
            "it's private). `can_join`, `can_leave` and `can_cancel` say what you can do. "
            + ONLY_MEMBERS
        ),
        tags=["challenges"],
        responses={200: ChallengeDetailSerializer, 404: NOT_YOURS},
    )
    def get(self, request, pk):
        return detail_response(request, pk)

    @extend_schema(
        summary="Cancel a challenge",
        description="Only whoever started it, and only before it starts (your day).",
        tags=["challenges"],
        responses={
            204: None,
            400: OpenApiResponse(description="It has already started."),
            403: OpenApiResponse(description="Only whoever started it can cancel it."),
            404: NOT_YOURS,
        },
    )
    def delete(self, request, pk):
        challenge = my_challenge(request, pk)
        if challenge.created_by_id != request.user.pk:
            raise PermissionDenied("Only whoever started the challenge can cancel it.")
        if not services.can_leave(challenge, user_today(request.user)):
            raise ValidationError({"detail": "It has already started, so it can't be cancelled."})
        challenge.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class ChallengeJoinView(generics.GenericAPIView):
    """POST /api/challenges/<id>/join/"""

    serializer_class = JoinSerializer

    @extend_schema(
        summary="Join a challenge",
        description="With one of your habits; until the end of the start day (yours). "
        "Rejoining after leaving puts a pledge that hasn't been paid back yet back in play; "
        "once it has been paid back you can't rejoin.",
        tags=["challenges"],
        responses={
            201: ChallengeDetailSerializer,
            400: OpenApiResponse(
                description="Already in it, it has started, not your habit, or you left "
                "it and your pledge was paid back."
            ),
            404: NOT_YOURS,
        },
    )
    def post(self, request, pk):
        challenge = my_challenge(request, pk)
        serializer = JoinSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        if not services.can_join(challenge, user_today(request.user)):
            raise ValidationError({"detail": "This challenge has already started."})
        if pledges.paid_back_before_start(challenge.pk, request.user.pk):
            raise ValidationError(
                {
                    "detail": "You left this challenge and your pledge was paid back, "
                    "so you can't join it again."
                }
            )
        try:
            with transaction.atomic():
                Participant.objects.create(
                    challenge=challenge, user=request.user, habit=serializer.validated_data["habit"]
                )
                pledges.restore_on_rejoin(challenge.pk, request.user.pk)
        except IntegrityError:
            raise ValidationError({"detail": "You're already in this challenge."}) from None
        return detail_response(request, pk, status.HTTP_201_CREATED)


class ChallengeLeaveView(generics.GenericAPIView):
    """POST /api/challenges/<id>/leave/"""

    serializer_class = ChallengeDetailSerializer

    @extend_schema(
        summary="Leave a challenge",
        description="Only before it starts (your day).",
        tags=["challenges"],
        request=None,
        responses={
            200: ChallengeDetailSerializer,
            400: OpenApiResponse(description="Not in it, or it has started."),
            404: NOT_YOURS,
        },
    )
    def post(self, request, pk):
        challenge = my_challenge(request, pk)
        entry = Participant.objects.filter(challenge=challenge, user=request.user).first()
        if entry is None:
            raise ValidationError({"detail": "You're not in this challenge."})
        if not services.can_leave(challenge, user_today(request.user)):
            raise ValidationError({"detail": "It has started, so you can't leave any more."})
        entry.delete()
        return detail_response(request, pk)


class MyChallengesView(generics.GenericAPIView):
    """GET /api/challenges/mine/"""

    serializer_class = ChallengeSerializer

    @extend_schema(
        summary="My challenges that are going on or coming up",
        description="Ones I joined, active first, then upcoming (soonest first). For the Today page.",
        tags=["challenges"],
        responses={200: ChallengeSerializer(many=True)},
    )
    def get(self, request):
        today = user_today(request.user)
        challenges = with_participants(
            Challenge.objects.filter(
                participants__user=request.user, squad__memberships__user=request.user
            )
        )
        going = [c for c in challenges if services.is_open(c, today)]
        going.sort(key=lambda c: (services.status_for(c, today) != services.ACTIVE, c.start_date, c.pk))
        return Response(ChallengeSerializer(going, many=True, context=context_for(request)).data)
