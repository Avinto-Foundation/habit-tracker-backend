"""Pledge rules: starting a payment, confirming it with eSewa, and settling it.

Settling (paid pledges only):
- the person completed the challenge, left it before the start, or it was cancelled
  (or its squad deleted) → "refund due" (an admin pays it back and marks it);
- they didn't complete it → "forfeited" to the challenge's cause.
"""

import logging
import uuid
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from payments import esewa
from .models import Pledge

logger = logging.getLogger(__name__)
STATUS = Pledge.Status

# Pending payments older than this are given up on by `check_pledges`.
GIVE_UP_AFTER = timedelta(days=2)


class PledgeError(Exception):
    """A rule was broken; the message is shown to the person."""


def paid_pledge(challenge, user) -> Pledge | None:
    """The pledge with money behind it, if any."""
    return Pledge.objects.filter(
        challenge=challenge, user=user, status__in=Pledge.WITH_MONEY
    ).first()


def return_urls(pledge: Pledge) -> tuple[str, str]:
    base = f"{settings.FRONTEND_URL}/pledges/{pledge.transaction_uuid}"
    # eSewa adds "?data=..." to the success address.
    return f"{base}/done", f"{base}/failed"


@transaction.atomic
def start(challenge, user, amount: int) -> tuple[Pledge, dict]:
    """A new payment for `user`'s pledge: returns the pledge (pending) and the form
    to send to eSewa. Earlier unfinished attempts are dropped."""
    if paid_pledge(challenge, user):
        raise PledgeError("You've already pledged on this challenge.")
    Pledge.objects.filter(
        challenge=challenge, user=user, status__in=[STATUS.PENDING, STATUS.FAILED]
    ).delete()
    pledge = Pledge.objects.create(
        challenge=challenge,
        challenge_name=challenge.name,
        user=user,
        amount=amount,
        transaction_uuid=f"HS-{uuid.uuid4().hex[:24]}",
    )
    success_url, failure_url = return_urls(pledge)
    form = esewa.payment_form(amount, pledge.transaction_uuid, success_url, failure_url)
    return pledge, form


def confirm(pledge: Pledge, data: str | None = None) -> Pledge:
    """Find out from eSewa whether `pledge` was paid, and save the answer.

    `data` is what eSewa put in the success address; if it's there it must be
    genuine and about this payment, but only eSewa's status check makes it paid.
    Raises EsewaError if eSewa can't be asked right now (the pledge stays pending).
    """
    if pledge.status != STATUS.PENDING:
        return pledge
    if data is not None:
        values = esewa.read_return_data(data)
        if values is None or values.get("transaction_uuid") != pledge.transaction_uuid:
            raise PledgeError("That payment answer isn't from eSewa or isn't for this pledge.")

    answer = esewa.check_status(pledge.transaction_uuid, pledge.amount)
    state = str(answer.get("status", "")).upper()
    right_amount = esewa.amount_of(answer.get("total_amount", 0)) == pledge.amount
    with transaction.atomic():
        pledge = Pledge.objects.select_for_update().get(pk=pledge.pk)
        if pledge.status != STATUS.PENDING:
            return pledge
        if state == "COMPLETE" and right_amount:
            pledge.status = STATUS.PAID
            pledge.paid_at = timezone.now()
            pledge.esewa_ref = str(answer.get("ref_id") or "")[:64]
            pledge.save(update_fields=["status", "paid_at", "esewa_ref"])
            settle_if_already_over(pledge)
        elif state in {"NOT_FOUND", "CANCELED", "FULL_REFUND", "PARTIAL_REFUND"} or (
            state == "COMPLETE" and not right_amount
        ):
            if state == "COMPLETE":
                logger.error("eSewa amount mismatch for pledge %s: %r", pledge.pk, answer)
            pledge.status = STATUS.FAILED
            pledge.save(update_fields=["status"])
        # PENDING / AMBIGUOUS: still waiting; asked again later (check_pledges).
    return pledge


def settle_if_already_over(pledge: Pledge) -> None:
    """A payment confirmed late (e.g. by check_pledges) for someone who is no longer
    in the challenge, or whose result is already decided."""
    from challenges.models import Participant

    entry = Participant.objects.filter(challenge=pledge.challenge_id, user=pledge.user_id).first()
    if pledge.challenge_id is None or entry is None:
        mark_refund_due(pledge)
    elif entry.completed is not None:
        settle(pledge, entry.completed)


def mark_refund_due(pledge: Pledge) -> None:
    if pledge.status == STATUS.PAID:
        pledge.status = STATUS.REFUND_DUE
        pledge.settled_at = timezone.now()
        pledge.save(update_fields=["status", "settled_at"])


def settle(pledge: Pledge, completed: bool) -> None:
    if pledge.status != STATUS.PAID:
        return
    if completed:
        mark_refund_due(pledge)
    else:
        pledge.status = STATUS.FORFEITED
        pledge.settled_at = timezone.now()
        pledge.save(update_fields=["status", "settled_at"])


def settle_result(participant) -> None:
    """The person's result was decided: pay back or forfeit their pledge."""
    pledge = paid_pledge(participant.challenge_id, participant.user_id)
    if pledge:
        settle(pledge, bool(participant.completed))


def refund_everyone(challenge_id) -> None:
    """The challenge is going (cancelled, or its squad deleted): pay everyone back."""
    for pledge in Pledge.objects.filter(challenge_id=challenge_id, status=STATUS.PAID):
        mark_refund_due(pledge)
    Pledge.objects.filter(challenge_id=challenge_id, status=STATUS.PENDING).update(
        status=STATUS.FAILED
    )


def refund_leaver(challenge_id, user_id) -> None:
    """Someone left (or was taken out of) a challenge before it started."""
    pledge = paid_pledge(challenge_id, user_id)
    if pledge:
        mark_refund_due(pledge)


def paid_back_before_start(challenge_id, user_id) -> bool:
    """They left before the start and an admin already returned their money: they
    can't join that challenge again (rule from issue #65)."""
    return Pledge.objects.filter(
        challenge_id=challenge_id, user_id=user_id, status=STATUS.REFUNDED
    ).exists()


def restore_on_rejoin(challenge_id, user_id) -> None:
    """They left before the start (money marked to go back) and joined again before
    the start: the money hasn't been returned yet, so it's back in play."""
    Pledge.objects.filter(
        challenge_id=challenge_id, user_id=user_id, status=STATUS.REFUND_DUE
    ).update(status=STATUS.PAID, settled_at=None)


def check_pending(now=None) -> int:
    """Ask eSewa about payments still waiting (e.g. the tab was closed after paying).
    Returns how many were sorted out."""
    now = now or timezone.now()
    sorted_out = 0
    for pledge in Pledge.objects.filter(status=STATUS.PENDING).order_by("created_at"):
        try:
            confirm(pledge)
        except esewa.EsewaError:
            logger.warning("Couldn't check pledge %s with eSewa", pledge.pk)
            continue
        pledge.refresh_from_db()
        if pledge.status == STATUS.PENDING and now - pledge.created_at > GIVE_UP_AFTER:
            pledge.status = STATUS.FAILED
            pledge.save(update_fields=["status"])
        if pledge.status != STATUS.PENDING:
            sorted_out += 1
    return sorted_out


def mark_refunded(queryset) -> int:
    """Admin: the money was paid back by hand."""
    return queryset.filter(status=STATUS.REFUND_DUE).update(
        status=STATUS.REFUNDED, refunded_at=timezone.now()
    )
