"""Making notifications. Called from the friends, squads and feed views.

Every new notification is also pushed live to the person it's for (after saving),
and sent as a browser push notification to their devices that turned push on.
Never for things that would hurt or spam: declined requests or invites, being
removed from a squad, unfriending, someone leaving.
"""

from django.db.models import Q, QuerySet

from live import events as live
from push import services as push

from .models import Notification, oldest_kept

KIND = Notification.Kind


def notify(recipient, actor, kind, request=None, **about) -> Notification | None:
    """Make a notification for `recipient` and push it live. Never to yourself.
    `actor` is None when it comes from the app itself."""
    if actor is not None and recipient.pk == actor.pk:
        return None
    notification = Notification.objects.create(
        recipient=recipient, actor=actor, kind=kind, **about
    )
    live.notification_created(notification, request)
    _push(notification)
    return notification


def _push(notification: Notification) -> None:
    """Browser push for a new notification (nothing if push is off on the server)."""
    if not push.is_enabled():
        return
    from .serializers import link_for, text_for  # serializers import this module's models

    push.send_after_save(
        notification.recipient_id,
        push.message(
            text_for(notification), link_for(notification), tag=f"notification-{notification.pk}"
        ),
    )


def visible_to(user) -> QuerySet:
    """`user`'s notifications that the app shows: the last 30 days, from active people
    (or from the app itself)."""
    return Notification.objects.filter(
        Q(actor__isnull=True) | Q(actor__is_active=True),
        recipient=user,
        created_at__gte=oldest_kept(),
    )


# --- The kinds --------------------------------------------------------------------


def friend_request(friendship, request=None):
    """Someone asked to be friends."""
    return notify(
        friendship.to_user, friendship.from_user, KIND.FRIEND_REQUEST, request, friendship=friendship
    )


def friends_now(friendship, accepted_by, request=None):
    """`accepted_by` said yes: the request is answered (its notification goes away)
    and the other person hears "You and … are now friends"."""
    Notification.objects.filter(friendship=friendship, kind=KIND.FRIEND_REQUEST).delete()
    other = friendship.from_user if friendship.to_user_id == accepted_by.pk else friendship.to_user
    return notify(other, accepted_by, KIND.FRIEND_ACCEPTED, request, friendship=friendship)


def squad_invite(invite, request=None):
    """A squad owner invited a friend (goes away when answered or cancelled)."""
    return notify(invite.to_user, invite.from_user, KIND.SQUAD_INVITE, request, squad_invite=invite)


def reaction(reaction, request=None):
    """Someone reacted to my check-in (only the first time; changing the emoji just
    changes the text)."""
    return notify(reaction.activity.actor, reaction.user, KIND.REACTION, request, reaction=reaction)


def nudge(nudge, request=None):
    return notify(nudge.receiver, nudge.sender, KIND.NUDGE, request, nudge=nudge)


def challenge_created(challenge, member, request=None):
    """Someone started a challenge in my squad (goes away if it's cancelled)."""
    return notify(member, challenge.created_by, KIND.CHALLENGE_CREATED, request, challenge=challenge)


def challenge_ended(participant):
    """My result in a challenge I joined (from the app, not a person)."""
    return notify(participant.user, None, KIND.CHALLENGE_ENDED, participant=participant)


def premium_started(payment, request=None):
    """My premium payment went through (from the app, not a person)."""
    return notify(payment.user, None, KIND.PREMIUM_STARTED, request, premium_payment=payment)


def badge_earned(user_badge, request=None):
    """I earned a badge (from the app, not a person)."""
    return notify(user_badge.user, None, KIND.BADGE_EARNED, request, user_badge=user_badge)
