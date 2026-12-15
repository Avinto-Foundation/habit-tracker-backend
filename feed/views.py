from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiExample, OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import generics, serializers, status
from rest_framework.exceptions import ValidationError
from rest_framework.pagination import CursorPagination
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from badges import services as badges
from habits.dates import user_today
from live import events as live
from notifications import services as notifications
from squads.models import Squad

from . import services
from .models import Activity, Nudge, Reaction
from .serializers import (
    FeedItemSerializer,
    NudgeCreateSerializer,
    NudgeSerializer,
    ReactionInputSerializer,
    ReactionSerializer,
    ReactionSummarySerializer,
    reaction_counts,
)

User = get_user_model()


class FeedPagination(CursorPagination):
    """20 at a time, newest first. A cursor (not page numbers), so items added
    meanwhile never shift what "load more" returns."""

    page_size = 20
    ordering = ("-created_at", "-id")


class SquadQuerySerializer(serializers.Serializer):
    squad = serializers.IntegerField(required=False, min_value=1)


class FeedView(generics.ListAPIView):
    """GET /api/feed/: recent check-ins from me, my friends and my squad mates."""

    serializer_class = FeedItemSerializer
    pagination_class = FeedPagination

    @extend_schema(
        summary="Activity feed",
        description=(
            "Newest first: check-ins from **you, your friends and your squad mates**, "
            "with the streak right after each one and a `milestone` when it reached "
            "7, 30, 100 or 365 days (4, 12 or 52 weeks for weekly habits).\n\n"
            "Each item has `reactions` (how many of each emoji) and `my_reaction`.\n\n"
            "Same privacy rules as profiles: only habits with `visibility: friends` that "
            "aren't archived. Making a habit private later hides its past activity too. "
            "Check-in notes are never shown. Undoing a check-in removes it.\n\n"
            "20 at a time: follow `next` to load more.\n\n"
            "`?squad=<id>`: only that squad's members (404 if you're not a member)."
        ),
        tags=["feed"],
        parameters=[OpenApiParameter("squad", OpenApiTypes.INT, description="A squad's id.")],
        responses={
            200: FeedItemSerializer(many=True),
            404: OpenApiResponse(description="No such squad of yours."),
        },
    )
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    def list(self, request, *args, **kwargs):
        page = self.paginate_queryset(self.get_queryset())
        counts, mine = services.reactions_for([item.pk for item in page], request.user)
        context = {**self.get_serializer_context(), "reaction_counts": counts, "my_reactions": mine}
        return self.get_paginated_response(FeedItemSerializer(page, many=True, context=context).data)

    def get_queryset(self):
        query = SquadQuerySerializer(data=self.request.query_params)
        query.is_valid(raise_exception=True)
        squad = None
        if "squad" in query.validated_data:
            squad = get_object_or_404(
                Squad, pk=query.validated_data["squad"], memberships__user=self.request.user
            )
        return services.feed_for(self.request.user, squad)


# --- Reactions ------------------------------------------------------------------------

ITEM_NOT_FOUND = OpenApiResponse(description="No such feed item that you can see.")


def visible_item(user, pk) -> Activity:
    """A feed item `user` may see (same rules as the feed), or 404."""
    return get_object_or_404(services.feed_for(user), pk=pk)


def summary(activity, user) -> dict:
    counts, mine = services.reactions_for([activity.pk], user)
    return {"reactions": reaction_counts(counts.get(activity.pk, {})), "my_reaction": mine.get(activity.pk)}


class ReactionView(generics.GenericAPIView):
    """PUT / DELETE /api/feed/<id>/reaction/: my reaction on a feed item."""

    serializer_class = ReactionInputSerializer
    throttle_scope = "reaction"

    def get_throttles(self):
        return [ScopedRateThrottle()] if self.request.method == "PUT" else []

    @extend_schema(
        summary="React to a feed item",
        description=(
            "Set your reaction: `fire` 🔥, `clap` 👏, `strong` 💪 or `heart` ❤️. One per person "
            "per item: sending another emoji replaces yours. Only items you can see in your "
            "feed, and not your own. Max 120 per hour. Returns the item's new counts."
        ),
        tags=["feed"],
        examples=[OpenApiExample("Fire", value={"emoji": "fire"}, request_only=True)],
        responses={
            200: ReactionSummarySerializer,
            400: OpenApiResponse(description="Your own check-in, or an unknown emoji."),
            404: ITEM_NOT_FOUND,
        },
    )
    def put(self, request, pk):
        activity = visible_item(request.user, pk)
        if activity.actor_id == request.user.pk:
            raise ValidationError({"detail": "You can't react to your own check-in."})
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        emoji = serializer.validated_data["emoji"]
        created = False
        try:
            with transaction.atomic():
                reaction, created = Reaction.objects.update_or_create(
                    activity=activity, user=request.user, defaults={"emoji": emoji}
                )
        except IntegrityError:  # two taps at the same moment: the other one won
            Reaction.objects.filter(activity=activity, user=request.user).update(emoji=emoji)
        live.reactions_updated(activity)
        if created:  # changing the emoji only changes the existing notification's text
            notifications.reaction(reaction, request)
            badges.reacted(request.user, request)
        return Response(summary(activity, request.user))

    @extend_schema(
        summary="Remove my reaction",
        description="Takes your reaction away (nothing happens if you had none).",
        tags=["feed"],
        responses={204: None, 404: ITEM_NOT_FOUND},
    )
    def delete(self, request, pk):
        activity = visible_item(request.user, pk)
        if Reaction.objects.filter(activity=activity, user=request.user).delete()[0]:
            live.reactions_updated(activity)
        return Response(status=status.HTTP_204_NO_CONTENT)


class ReactionListView(generics.ListAPIView):
    """GET /api/feed/<id>/reactions/: who reacted to a feed item."""

    serializer_class = ReactionSerializer
    pagination_class = None

    @extend_schema(
        summary="Who reacted",
        description="Everyone who reacted to this item, newest first, with their emoji.",
        tags=["feed"],
        responses={200: ReactionSerializer(many=True), 404: ITEM_NOT_FOUND},
    )
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    def get_queryset(self):
        activity = visible_item(self.request.user, self.kwargs["pk"])
        return activity.reactions.select_related("user")


# --- Nudges ---------------------------------------------------------------------------

NUDGE_DAYS = 7


class NudgeListCreateView(generics.GenericAPIView):
    """GET / POST /api/nudges/"""

    serializer_class = NudgeCreateSerializer
    throttle_scope = "nudge"

    def get_throttles(self):
        return [ScopedRateThrottle()] if self.request.method == "POST" else []

    @extend_schema(
        summary="Nudges I received",
        description=f"Newest first, from the last {NUDGE_DAYS} days.",
        tags=["nudges"],
        responses={200: NudgeSerializer(many=True)},
    )
    def get(self, request):
        since = timezone.now() - timedelta(days=NUDGE_DAYS)
        nudges = Nudge.objects.filter(receiver=request.user, created_at__gte=since).select_related(
            "sender", "receiver"
        )
        return Response(NudgeSerializer(nudges, many=True, context={"request": request}).data)

    @extend_schema(
        summary="Nudge someone",
        description=(
            "Send a friendly nudge to a **friend or squad mate**: `keep_going` (\"Keep "
            "going!\"), `you_got_this` (\"You've got this!\") or `dont_break_streak` "
            "(\"Don't break your streak!\").\n\n"
            "Only when they still have a **shared habit due today that isn't done** (their "
            "time zone; private habits don't count). Once per person per day; max 30 per hour."
        ),
        tags=["nudges"],
        examples=[
            OpenApiExample(
                "Nudge", value={"username": "aarav", "message": "keep_going"}, request_only=True
            )
        ],
        responses={
            201: NudgeSerializer,
            400: OpenApiResponse(
                description='e.g. {"username": ["You\'ve already nudged them today."]}'
            ),
        },
    )
    def post(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        me = request.user
        username = serializer.validated_data["username"].strip().lstrip("@")
        them = User.objects.filter(username__iexact=username, is_active=True).first()

        def refuse(message):
            raise ValidationError({"username": [message]})

        if them is None:
            refuse("We couldn't find anyone with that username.")
        if them.pk == me.pk:
            refuse("You can't nudge yourself.")
        if not services.may_nudge(me, them):
            refuse("You can only nudge friends and squad mates.")
        today = user_today(them)
        if Nudge.objects.filter(sender=me, receiver=them, day=today).exists():
            refuse("You've already nudged them today.")
        if not services.unfinished_today(them, services.shared_active_habits(them)):
            refuse(f"{them.get_short_name()} has done everything for today 🎉")

        try:
            with transaction.atomic():
                nudge = Nudge.objects.create(
                    sender=me,
                    receiver=them,
                    day=today,
                    message=serializer.validated_data["message"],
                )
        except IntegrityError:  # two taps at the same moment
            refuse("You've already nudged them today.")
        live.nudge_received(nudge, request)
        notifications.nudge(nudge, request)
        return Response(
            NudgeSerializer(nudge, context={"request": request}).data,
            status=status.HTTP_201_CREATED,
        )
