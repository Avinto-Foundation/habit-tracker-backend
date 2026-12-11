"""Making notifications. Called from the friends, squads and feed views.

Every new notification is also pushed live to the person it's for (after saving).
Never for things that would hurt or spam: declined requests or invites, being
removed from a squad, unfriending, someone leaving.
"""

from django.db.models import QuerySet

from live import events as live

from .models import Notification, oldest_kept

KIND = Notification.Kind


def notify(recipient, actor, kind, request=None, **about) -> Notification | None:
    """Make a notification for `recipient` and push it live. Never to yourself."""
    if recipient.pk == actor.pk:
        return None
    notification = Notification.objects.create(
        recipient=recipient, actor=actor, kind=kind, **about
    )
    live.notification_created(notification, request)
    return notification


def visible_to(user) -> QuerySet:
    """`user`'s notifications that the app shows: the last 30 days, from active people."""
    return Notification.objects.filter(
        recipient=user, created_at__gte=oldest_kept(), actor__is_active=True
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
