import logging

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.db.models import Case, IntegerField, Q, Value, When
from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiExample, OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import generics, status
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from badges import services as badges
from badges.views import achievements_of
from feed import services as feed_services
from habits.models import Habit
from habits.streaks import shared_habits
from notifications import services as notifications
from squads.services import are_squad_mates

from . import emails, invites, services
from .models import Friendship
from .serializers import (
    FriendshipSerializer,
    InviteByEmailSerializer,
    InviteLinkSerializer,
    InviteSerializer,
    ProfileSerializer,
    RequestListSerializer,
    SearchResultSerializer,
    SendRequestSerializer,
    SentSerializer,
)

User = get_user_model()
logger = logging.getLogger(__name__)

SEARCH_LIMIT = 20
NOT_FOUND = OpenApiResponse(description="No such request or friendship of yours.")


def _pending(**lookup) -> Friendship:
    """A pending request matching `lookup`, or 404."""
    return get_object_or_404(Friendship, status=Friendship.Status.PENDING, **lookup)


# --- Search -----------------------------------------------------------------------


class UserSearchView(generics.GenericAPIView):
    """GET /api/users/search/?q=: find people to add as friends."""

    serializer_class = SearchResultSerializer

    @extend_schema(
        summary="Find people",
        description=(
            "Searches **usernames and names** (not emails) for `q`, at least 2 characters; a "
            "leading `@` is ignored. Best matches first (exact username, then usernames "
            f"starting with `q`), at most {SEARCH_LIMIT}. You're never in the results.\n\n"
            "Each result has `friendship_status` (`none`, `request_sent`, `request_received`, "
            "`friends`) and `friendship_id` to accept / cancel / unfriend."
        ),
        tags=["friends"],
        parameters=[OpenApiParameter("q", OpenApiTypes.STR, required=True)],
        responses={200: SearchResultSerializer(many=True)},
    )
    def get(self, request):
        query = request.query_params.get("q", "").strip().lstrip("@").strip()
        if len(query) < 2:
            raise ValidationError({"q": ["Type at least 2 characters."]})

        users = list(
            User.objects.filter(is_active=True)
            .exclude(pk=request.user.pk)
            .filter(Q(username__icontains=query) | Q(full_name__icontains=query))
            .annotate(
                rank=Case(
                    When(username__iexact=query, then=Value(0)),
                    When(username__istartswith=query, then=Value(1)),
                    When(full_name__istartswith=query, then=Value(2)),
                    default=Value(3),
                    output_field=IntegerField(),
                )
            )
            .order_by("rank", "full_name", "username")[:SEARCH_LIMIT]
        )
        statuses = services.statuses_for(request.user, users)
        context = {**self.get_serializer_context(), "statuses": statuses}
        return Response(SearchResultSerializer(users, many=True, context=context).data)


# --- Profiles ---------------------------------------------------------------------


class UserProfileView(generics.GenericAPIView):
    """GET /api/users/<username>/: someone's profile, and their habits if you're friends."""

    serializer_class = ProfileSerializer

    @extend_schema(
        summary="Someone's profile",
        description=(
            "Anyone logged in sees the **card** (name, @username, photo, bio, joined date) and "
            "how you relate (`friendship_status`, `friendship_id`).\n\n"
            "**Friends and squad mates** also see `habits`: the person's active habits set to "
            "`visibility: friends`, with streaks and whether they're done today (in the "
            "owner's time zone). Check-in notes are never shown. For everyone else `habits` "
            "is `null`. Habits set to `private` are never shown to anyone else.\n\n"
            "Your own username gives `friendship_status: self` and shows your profile the "
            "way friends see it (private habits left out). Usernames aren't case-sensitive.\n\n"
            "`achievements` (points, level, earned badges) follows the same rule as `habits`: "
            "null unless you're friends or squad mates (or it's you).\n\n"
            "`nudged_today` / `can_nudge` are for the Nudge button (see `POST /api/nudges/`)."
        ),
        tags=["friends"],
        responses={200: ProfileSerializer, 404: OpenApiResponse(description="No such user.")},
    )
    def get(self, request, username):
        user = get_object_or_404(User, username__iexact=username, is_active=True)
        statuses = services.statuses_for(request.user, [user])
        relation = statuses[user.pk][0]

        habits = achievements = None
        nudge = {"nudged_today": False, "can_nudge": False}
        if relation in (services.FRIENDS, services.SELF) or are_squad_mates(request.user, user):
            visible = (
                Habit.objects.filter(
                    owner=user, archived=False, visibility=Habit.Visibility.FRIENDS
                )
                .prefetch_related("checkins")
                .order_by("created_at", "id")
            )
            habits = shared_habits(user, visible)
            achievements = achievements_of(user)
            if relation != services.SELF:
                already = user.pk in feed_services.nudged_today(request.user, [user])
                nudge = feed_services.nudge_info(request.user, user, visible, True, already)

        context = {
            **self.get_serializer_context(),
            "statuses": statuses,
            "habits": habits,
            "achievements": achievements,
            "nudge": nudge,
        }
        return Response(ProfileSerializer(user, context=context).data)


# --- Requests ---------------------------------------------------------------------


class FriendRequestListCreateView(generics.GenericAPIView):
    """GET / POST /api/friends/requests/"""

    serializer_class = SendRequestSerializer
    throttle_scope = "friend_request"

    def get_throttles(self):
        # Only sending is limited (20 an hour), not looking at your requests.
        return [ScopedRateThrottle()] if self.request.method == "POST" else []

    @extend_schema(
        summary="My pending friend requests",
        description="`incoming`: waiting for your answer. `outgoing`: waiting for theirs. "
        "Newest first.",
        tags=["friends"],
        responses={200: RequestListSerializer},
    )
    def get(self, request):
        pending = Friendship.objects.filter(status=Friendship.Status.PENDING).select_related(
            "from_user", "to_user"
        )
        context = self.get_serializer_context()
        return Response(
            {
                "incoming": FriendshipSerializer(
                    pending.filter(to_user=request.user), many=True, context=context
                ).data,
                "outgoing": FriendshipSerializer(
                    pending.filter(from_user=request.user), many=True, context=context
                ).data,
            }
        )

    @extend_schema(
        summary="Send a friend request",
        description=(
            "Ask someone (by `username`) to be friends. **201** with the new request.\n\n"
            "If **they already asked you**, this accepts their request instead and you're "
            "friends straight away: **200** with `status: accepted`.\n\n"
            "Refused: unknown username, yourself, already friends, already asked. "
            "Limited to 20 per hour."
        ),
        tags=["friends"],
        examples=[OpenApiExample("Send", value={"username": "aarav"}, request_only=True)],
        responses={
            201: FriendshipSerializer,
            200: FriendshipSerializer,
            400: OpenApiResponse(description="e.g. {\"username\": [\"You're already friends.\"]}"),
        },
    )
    def post(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        me, them = request.user, serializer.validated_data["username"]
        context = self.get_serializer_context()

        existing = services.between(me, them)
        if existing is not None:
            if existing.status == Friendship.Status.ACCEPTED:
                raise ValidationError({"username": ["You're already friends."]})
            if existing.from_user_id == me.pk:
                raise ValidationError({"username": ["You've already sent them a request."]})
            # They asked me first: sending one back means yes.
            existing.status = Friendship.Status.ACCEPTED
            existing.accepted_at = timezone.now()
            existing.save(update_fields=["status", "accepted_at"])
            notifications.friends_now(existing, me, request)
            badges.made_friends(existing, request)
            return Response(FriendshipSerializer(existing, context=context).data)

        try:
            with transaction.atomic():
                friendship = Friendship.objects.create(from_user=me, to_user=them)
        except IntegrityError:
            # Two taps at the same moment: the first one already made it.
            raise ValidationError({"username": ["You've already sent them a request."]}) from None
        notifications.friend_request(friendship, request)
        return Response(
            FriendshipSerializer(friendship, context=context).data, status=status.HTTP_201_CREATED
        )


class FriendRequestCancelView(generics.GenericAPIView):
    """DELETE /api/friends/requests/<id>/: take back a request you sent."""

    serializer_class = FriendshipSerializer

    @extend_schema(
        summary="Cancel a request you sent",
        description="Deletes it. The other person isn't told.",
        tags=["friends"],
        responses={204: None, 404: NOT_FOUND},
    )
    def delete(self, request, pk):
        _pending(pk=pk, from_user=request.user).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class FriendRequestAcceptView(generics.GenericAPIView):
    """POST /api/friends/requests/<id>/accept/"""

    serializer_class = FriendshipSerializer

    @extend_schema(
        summary="Accept a friend request",
        description="Only for requests sent **to you**. You're now friends.",
        tags=["friends"],
        request=None,
        responses={200: FriendshipSerializer, 404: NOT_FOUND},
    )
    def post(self, request, pk):
        friendship = _pending(pk=pk, to_user=request.user)
        friendship.status = Friendship.Status.ACCEPTED
        friendship.accepted_at = timezone.now()
        friendship.save(update_fields=["status", "accepted_at"])
        notifications.friends_now(friendship, request.user, request)
        badges.made_friends(friendship, request)
        return Response(self.get_serializer(friendship).data)


class FriendRequestDeclineView(generics.GenericAPIView):
    """POST /api/friends/requests/<id>/decline/"""

    serializer_class = FriendshipSerializer

    @extend_schema(
        summary="Decline a friend request",
        description="Only for requests sent **to you**. Deletes it; the sender isn't told and "
        "may ask again later.",
        tags=["friends"],
        request=None,
        responses={204: None, 404: NOT_FOUND},
    )
    def post(self, request, pk):
        _pending(pk=pk, to_user=request.user).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


# --- Friends ----------------------------------------------------------------------


class FriendListView(generics.GenericAPIView):
    """GET /api/friends/"""

    serializer_class = FriendshipSerializer

    @extend_schema(
        summary="My friends",
        description="Everyone you're friends with, sorted by name. `user` is the friend; "
        "`accepted_at` is when you became friends; `id` is used to unfriend.",
        tags=["friends"],
        responses={200: FriendshipSerializer(many=True)},
    )
    def get(self, request):
        me = request.user
        # Deactivated accounts are left out (the friendship is kept if they come back).
        friendships = Friendship.objects.filter(
            Q(from_user=me, to_user__is_active=True) | Q(to_user=me, from_user__is_active=True),
            status=Friendship.Status.ACCEPTED,
        ).select_related("from_user", "to_user")
        ordered = sorted(friendships, key=lambda f: f.other(me).full_name.casefold())
        return Response(self.get_serializer(ordered, many=True).data)


class UnfriendView(generics.GenericAPIView):
    """DELETE /api/friends/<id>/"""

    serializer_class = FriendshipSerializer

    @extend_schema(
        summary="Unfriend",
        description="Ends the friendship (either of you can). The other person isn't told.",
        tags=["friends"],
        responses={204: None, 404: NOT_FOUND},
    )
    def delete(self, request, pk):
        me = request.user
        friendship = get_object_or_404(
            Friendship.objects.filter(Q(from_user=me) | Q(to_user=me)),
            pk=pk,
            status=Friendship.Status.ACCEPTED,
        )
        friendship.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)



# --- Invite links -----------------------------------------------------------------

INVITE_NOT_FOUND = OpenApiResponse(
    description="Unknown code, or an old one (its owner made a new link)."
)
OWN_LINK = "This is your own invite link. Share it with friends instead."


def _inviter(code):
    inviter = invites.inviter_for(code)
    if inviter is None:
        raise NotFound("This invite link doesn't work any more. Ask your friend for a new one.")
    return inviter


def _check_not_mine(inviter, user):
    if inviter.pk == user.pk:
        raise ValidationError({"detail": OWN_LINK})


class InviteLinkView(generics.GenericAPIView):
    """GET /api/invite-link/: my personal invite link."""

    serializer_class = InviteLinkSerializer

    @extend_schema(
        summary="My invite link",
        description=(
            "Your personal link to share with people who aren't on HabitSquad yet. Whoever "
            "signs up through it gets a **friend request from you**, which they can accept or "
            "decline. Made the first time you ask; the same link until you make a new one."
        ),
        tags=["invites"],
        responses={200: InviteLinkSerializer},
    )
    def get(self, request):
        return Response(self.get_serializer(invites.link_for(request.user)).data)


class InviteByEmailView(generics.GenericAPIView):
    """POST /api/invite-link/email/: email my invite link to someone."""

    serializer_class = InviteByEmailSerializer
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "invite_email"

    @extend_schema(
        summary="Invite someone by email",
        description=(
            "Emails your personal invite link, with your name. The answer is the same whether "
            "or not the address already has an account (so it can't be used to find out who "
            "is on HabitSquad); people who have one can accept from the link too. Not your "
            "own email. Max 10 per hour."
        ),
        tags=["invites"],
        examples=[OpenApiExample("Invite", value={"email": "nisha@example.com"}, request_only=True)],
        responses={
            200: SentSerializer,
            400: OpenApiResponse(description='e.g. {"email": ["That\'s your own email."]}'),
            503: OpenApiResponse(description="The email couldn't be sent; try again later."),
        },
    )
    def post(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email = serializer.validated_data["email"]
        try:
            emails.send_invite(request.user, email)
        except Exception:
            logger.exception("Couldn't send an invite email")
            return Response(
                {"detail": "We couldn't send the email. Please try again later."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        return Response({"detail": f"Invite sent to {email}."})


class InviteLinkResetView(generics.GenericAPIView):
    """POST /api/invite-link/reset/: make a new link; the old one stops working."""

    serializer_class = InviteLinkSerializer

    @extend_schema(
        summary="Make a new invite link",
        description="Gives you a new code. The **old link stops working at once** (useful if "
        "it was shared somewhere you didn't want). Requests already sent stay.",
        tags=["invites"],
        request=None,
        responses={200: InviteLinkSerializer},
    )
    def post(self, request):
        return Response(self.get_serializer(invites.reset_link(request.user)).data)


class InviteDetailView(generics.GenericAPIView):
    """GET /api/invites/<code>/: whose link this is (no login needed)."""

    serializer_class = InviteSerializer
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "invite_lookup"

    @extend_schema(
        summary="Open an invite link",
        description=(
            "**No login needed**, so the sign-up page can say \"Aarav invited you\". Shows "
            "only the inviter's card (name, @username, photo, bio).\n\n"
            "If you're logged in, `friendship_status` says how you relate to them (`self` for "
            "your own link, `none`, `request_sent`, `request_received`, `friends`); otherwise "
            "it's null. Limited to 60 per hour."
        ),
        tags=["invites"],
        responses={200: InviteSerializer, 404: INVITE_NOT_FOUND},
    )
    def get(self, request, code):
        inviter = _inviter(code)
        relation, row = None, None
        if request.user.is_authenticated:
            relation, row = services.statuses_for(request.user, [inviter])[inviter.pk]
        data = {
            "inviter": inviter,
            "friendship_status": relation,
            "friendship_id": row.pk if row else None,
        }
        return Response(self.get_serializer(data).data)


class InviteAcceptView(generics.GenericAPIView):
    """POST /api/invites/<code>/accept/"""

    serializer_class = FriendshipSerializer

    @extend_schema(
        summary="Accept an invite",
        description=(
            "Say yes to the person whose link this is: you're **friends** now. Any pending "
            "request between you (either way) becomes the friendship. Already friends → "
            "nothing changes. Your own link → 400."
        ),
        tags=["invites"],
        request=None,
        responses={
            200: FriendshipSerializer,
            400: OpenApiResponse(description=f'{{"detail": "{OWN_LINK}"}}'),
            404: INVITE_NOT_FOUND,
        },
    )
    def post(self, request, code):
        inviter = _inviter(code)
        _check_not_mine(inviter, request.user)
        were_friends = services.are_friends(inviter, request.user)
        friendship = invites.accept(inviter, request.user)
        if not were_friends:
            notifications.friends_now(friendship, request.user, request)
            badges.made_friends(friendship, request)
        return Response(self.get_serializer(friendship).data)


class InviteDeclineView(generics.GenericAPIView):
    """POST /api/invites/<code>/decline/"""

    serializer_class = FriendshipSerializer

    @extend_schema(
        summary="Decline an invite",
        description=(
            "Say no: deletes the inviter's pending friend request to you, if there is one. "
            "**Silent** (they aren't told). Never unfriends anyone. Your own link → 400."
        ),
        tags=["invites"],
        request=None,
        responses={
            204: None,
            400: OpenApiResponse(description=f'{{"detail": "{OWN_LINK}"}}'),
            404: INVITE_NOT_FOUND,
        },
    )
    def post(self, request, code):
        inviter = _inviter(code)
        _check_not_mine(inviter, request.user)
        invites.decline(inviter, request.user)
        return Response(status=status.HTTP_204_NO_CONTENT)
