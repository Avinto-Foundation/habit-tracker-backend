"""What gets pushed to people's screens, and to whom.

Every logged-in socket is in its owner's group (`user_<id>`). Sending to someone
means sending to their group; if they aren't connected, nothing happens (the app
loads fresh data when it opens anyway).

Events are sent only **after** the change is saved (`transaction.on_commit`): if
saving fails, nobody hears about something that didn't happen. And a problem
with sending (e.g. Redis is down) never breaks the request itself: the change is
saved, people just see it on their next reload.

Who receives what follows the same privacy rules as the feed:
- a check-in on a shared (friends), not archived habit: the person, their
  friends and their squad mates (everyone who has it in their feed);
- reaction counts: the same people (everyone who can see the item);
- a nudge: only the person nudged;
- notifications: only the person they're for;
- challenge progress: the challenge's squad members (and the person, if they left).
"""

import logging

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.db import transaction

from feed.models import Activity
from feed.serializers import FeedItemSerializer, NudgeSerializer, reaction_counts
from feed.services import reactions_for, squad_mates_of
from friends.services import friends_of
from habits.models import Habit

logger = logging.getLogger(__name__)

FEED_CREATED = "feed.created"
FEED_DELETED = "feed.deleted"
REACTIONS_UPDATED = "reactions.updated"
NUDGE_RECEIVED = "nudge.received"
NOTIFICATION_CREATED = "notification.created"
NOTIFICATION_DELETED = "notification.deleted"
NOTIFICATIONS_READ = "notifications.read"
CHALLENGE_PROGRESS = "challenge.progress"


def group_name(user_id: int) -> str:
    return f"user_{user_id}"


def send_to(user_ids, event: str, data: dict) -> None:
    """Push `{"type": event, "data": data}` to each person's open sockets, now."""
    layer = get_channel_layer()
    if layer is None:
        return
    message = {"type": "live.event", "event": event, "data": data}
    try:
        for user_id in sorted(set(user_ids)):
            async_to_sync(layer.group_send)(group_name(user_id), message)
    except Exception:  # never let live updates break the request
        logger.exception("Couldn't send live update %s", event)


def _after_commit(make):
    """Run `make()` once the current change is saved; it returns (user_ids, event, data)."""

    def run():
        try:
            user_ids, event, data = make()
        except Exception:
            logger.exception("Couldn't prepare live update")
            return
        send_to(user_ids, event, data)

    transaction.on_commit(run)


def audience(actor) -> set[int]:
    """Everyone who has `actor`'s activity in their feed: them, friends, squad mates."""
    ids = {actor.pk}
    ids.update(friends_of(actor).values_list("pk", flat=True))
    ids.update(squad_mates_of(actor).values_list("pk", flat=True))
    return ids


def is_visible(activity: Activity) -> bool:
    habit = activity.habit
    return (
        habit.visibility == Habit.Visibility.FRIENDS
        and not habit.archived
        and activity.actor.is_active
    )


# --- The events -------------------------------------------------------------------


def feed_created(activity: Activity, request=None) -> None:
    """A new check-in: the item as the feed shows it (no reactions yet)."""
    if not is_visible(activity):
        return

    def make():
        data = FeedItemSerializer(activity, context={"request": request}).data
        return audience(activity.actor), FEED_CREATED, data

    _after_commit(make)


def feed_deleted(activity: Activity) -> None:
    """A check-in was undone: the app removes the item (only its id is sent)."""
    activity_id = activity.pk
    actor = activity.actor
    _after_commit(lambda: (audience(actor), FEED_DELETED, {"id": activity_id}))


def reactions_updated(activity: Activity) -> None:
    """New reaction counts for an item (worked out when sent, so they're up to date).

    `my_reaction` isn't included: it's different for everyone, and each app knows
    its own.
    """

    def make():
        counts, _ = reactions_for([activity.pk], activity.actor)
        data = {"id": activity.pk, "reactions": reaction_counts(counts.get(activity.pk, {}))}
        return audience(activity.actor), REACTIONS_UPDATED, data

    _after_commit(make)


def nudge_received(nudge, request=None) -> None:
    """A nudge, to the person nudged only."""

    def make():
        data = NudgeSerializer(nudge, context={"request": request}).data
        return [nudge.receiver_id], NUDGE_RECEIVED, data

    _after_commit(make)


def notification_created(notification, request=None) -> None:
    """A new notification, to the person it's for (as `GET /api/notifications/` shows it)."""
    from notifications.serializers import NotificationSerializer

    def make():
        data = NotificationSerializer(notification, context={"request": request}).data
        return [notification.recipient_id], NOTIFICATION_CREATED, data

    _after_commit(make)


def notification_deleted(notification_id: int, recipient_id: int, read: bool) -> None:
    """A notification went away (e.g. the request was cancelled or the reaction
    removed). `read` tells the app whether to lower its unread count."""
    _after_commit(
        lambda: ([recipient_id], NOTIFICATION_DELETED, {"id": notification_id, "read": read})
    )


def notifications_read(recipient_id: int, ids: list[int]) -> None:
    """Notifications were marked read (so the person's other tabs update too)."""
    if ids:
        _after_commit(lambda: ([recipient_id], NOTIFICATIONS_READ, {"ids": sorted(ids)}))


def challenge_progress(participant) -> None:
    """Someone's days done in a challenge changed (a check-in or an undo): the new
    number, worked out when sent, to the squad's members."""
    from challenges.services import days_done, squad_member_ids

    def make():
        data = {
            "challenge": participant.challenge_id,
            "username": participant.user.username,
            "progress": days_done(participant),
        }
        return squad_member_ids(participant.challenge) | {participant.user_id}, CHALLENGE_PROGRESS, data

    _after_commit(make)
