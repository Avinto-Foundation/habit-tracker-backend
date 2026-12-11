"""Personal invite links: bring friends who aren't on HabitSquad yet.

Nobody becomes friends without saying yes:
- signing up through a link creates a **friend request from the inviter**, which
  the new user accepts or declines like any other request;
- someone who already has an account opens the link and chooses Accept / Decline.
"""

from django.db import IntegrityError, transaction
from django.utils import timezone

from . import services
from .models import Friendship, InviteLink, new_invite_code


def link_for(user) -> InviteLink:
    """The user's invite link, made the first time they ask for it."""
    link, _ = InviteLink.objects.get_or_create(user=user)
    return link


def reset_link(user) -> InviteLink:
    """Give the user a new code; the old link stops working at once."""
    link = link_for(user)
    link.code = new_invite_code()
    link.save(update_fields=["code"])
    return link


def inviter_for(code: str):
    """Whose link `code` is (an active user), or None for an unknown or old code."""
    link = (
        InviteLink.objects.select_related("user")
        .filter(code=code, user__is_active=True)
        .first()
    )
    return link.user if link else None


def request_from_link(code: str | None, new_user) -> Friendship | None:
    """After sign-up: a pending friend request from the inviter to `new_user`.

    A missing, wrong or old code is simply ignored, so it never blocks sign-up.
    """
    if not code:
        return None
    inviter = inviter_for(code)
    if inviter is None or inviter.pk == new_user.pk:
        return None
    try:
        with transaction.atomic():
            friendship = Friendship.objects.create(from_user=inviter, to_user=new_user)
    except IntegrityError:  # they're already connected somehow: nothing to add
        return None
    from notifications import services as notifications  # (avoids an import loop)

    notifications.friend_request(friendship)
    return friendship


def accept(inviter, me) -> Friendship:
    """`me` says yes to `inviter`'s link: we're friends (whatever was there before)."""
    with transaction.atomic():
        existing = services.between(inviter, me)
        if existing is None:
            try:
                with transaction.atomic():
                    return Friendship.objects.create(
                        from_user=inviter,
                        to_user=me,
                        status=Friendship.Status.ACCEPTED,
                        accepted_at=timezone.now(),
                    )
            except IntegrityError:  # two taps at the same moment
                existing = services.between(inviter, me)
        if existing.status != Friendship.Status.ACCEPTED:
            # A request either way (e.g. the one made at sign-up) becomes a friendship.
            existing.status = Friendship.Status.ACCEPTED
            existing.accepted_at = timezone.now()
            existing.save(update_fields=["status", "accepted_at"])
        return existing


def decline(inviter, me) -> None:
    """`me` says no: drop the inviter's pending request to me, if there is one (silent).

    Never unfriends anyone and never touches a request *I* sent them.
    """
    Friendship.objects.filter(
        from_user=inviter, to_user=me, status=Friendship.Status.PENDING
    ).delete()
