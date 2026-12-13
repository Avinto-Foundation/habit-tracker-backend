"""Squad rules in one place, used by the views (and later the feed and notifications)."""

from django.db import transaction

from .models import MAX_MEMBERS, Membership, Squad


def places_taken(squad: Squad) -> int:
    """Members plus pending invites: an invite holds a place, so accepting it can
    never make the squad bigger than MAX_MEMBERS."""
    return squad.memberships.count() + squad.invites.count()


def is_full(squad: Squad) -> bool:
    return places_taken(squad) >= MAX_MEMBERS


def is_member(squad: Squad, user) -> bool:
    return squad.memberships.filter(user=user).exists()


def are_squad_mates(user_a, user_b) -> bool:
    """Are these two people in at least one squad together?"""
    return Membership.objects.filter(
        user=user_a, squad__memberships__user=user_b
    ).exists()


@transaction.atomic
def leave(squad: Squad, user) -> Squad | None:
    """`user` leaves `squad`.

    If they were the owner, the member who joined earliest becomes the owner.
    If nobody is left, the squad (and its pending invites) is deleted.
    Returns the squad, or None when it was deleted.
    """
    from challenges.services import drop_upcoming

    squad = Squad.objects.select_for_update().get(pk=squad.pk)  # one change at a time
    squad.memberships.filter(user=user).delete()
    drop_upcoming(squad, user)

    next_in_line = squad.memberships.select_related("user").order_by("joined_at", "id").first()
    if next_in_line is None:
        squad.delete()
        return None
    if squad.owner_id == user.pk:
        squad.owner = next_in_line.user
        squad.save(update_fields=["owner", "updated_at"])
    return squad
