"""Premium: the free limits, buying a plan, and confirming the payment with eSewa.

Like pledges, a payment counts only after eSewa's own status check says it's
complete for the right amount (never because the browser says so).
"""

import logging
import uuid
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import APIException

from payments import esewa

from .models import PremiumPayment
from .plans import FREE_HABITS, FREE_SQUADS, PLANS

logger = logging.getLogger(__name__)
STATUS = PremiumPayment.Status

# Pending payments older than this are given up on by `check_premium`.
GIVE_UP_AFTER = timedelta(days=2)


class PremiumError(Exception):
    """A rule was broken; the message is shown to the person."""


class PremiumRequired(APIException):
    """A free-plan limit was reached: 403 with `code: "premium_required"`, so the app
    can offer Premium."""

    status_code = status.HTTP_403_FORBIDDEN
    default_code = "premium_required"

    def __init__(self, message: str):
        super().__init__({"detail": message, "code": "premium_required"})


# --- Limits ---------------------------------------------------------------------------


def active_habits(user) -> int:
    from habits.models import Habit

    return Habit.objects.filter(owner=user, archived=False).count()


def squads_owned(user) -> int:
    from squads.models import Squad

    return Squad.objects.filter(owner=user).count()


def usage(user) -> dict:
    """What I use and my limits (`limit` is null with Premium)."""
    premium = user.is_premium
    return {
        "habits": {"used": active_habits(user), "limit": None if premium else FREE_HABITS},
        "squads": {"used": squads_owned(user), "limit": None if premium else FREE_SQUADS},
    }


def check_can_add_habit(user) -> None:
    """Before creating a habit or bringing one back from the archive."""
    if not user.is_premium and active_habits(user) >= FREE_HABITS:
        raise PremiumRequired(
            f"The free plan has up to {FREE_HABITS} active habits. Archive one, or go "
            "Premium for unlimited habits."
        )


def check_can_create_squad(user) -> None:
    if not user.is_premium and squads_owned(user) >= FREE_SQUADS:
        raise PremiumRequired(
            f"The free plan lets you create up to {FREE_SQUADS} squads. Go Premium to "
            "create more."
        )


# --- Buying ---------------------------------------------------------------------------


def return_urls(payment: PremiumPayment) -> tuple[str, str]:
    base = f"{settings.FRONTEND_URL}/premium/{payment.transaction_uuid}"
    # eSewa adds "?data=..." to the success address.
    return f"{base}/done", f"{base}/failed"


@transaction.atomic
def start(user, plan_key: str) -> tuple[PremiumPayment, dict]:
    """A new payment for a plan: returns it (pending) and the form for eSewa. Earlier
    unfinished attempts are dropped."""
    plan = PLANS[plan_key]
    PremiumPayment.objects.filter(user=user, status__in=[STATUS.PENDING, STATUS.FAILED]).delete()
    payment = PremiumPayment.objects.create(
        user=user,
        plan=plan.key,
        amount=plan.amount,
        days=plan.days,
        transaction_uuid=f"HSP-{uuid.uuid4().hex[:24]}",
    )
    success_url, failure_url = return_urls(payment)
    form = esewa.payment_form(plan.amount, payment.transaction_uuid, success_url, failure_url)
    return payment, form


def confirm(payment: PremiumPayment, data: str | None = None, request=None) -> PremiumPayment:
    """Find out from eSewa whether `payment` was paid, and save the answer.

    `data` is what eSewa put in the success address; if it's there it must be genuine
    and about this payment, but only eSewa's status check makes it paid. Raises
    EsewaError if eSewa can't be asked right now (the payment stays pending).
    """
    if payment.status != STATUS.PENDING:
        return payment
    if data is not None:
        values = esewa.read_return_data(data)
        if values is None or values.get("transaction_uuid") != payment.transaction_uuid:
            raise PremiumError("That payment answer isn't from eSewa or isn't for this payment.")

    answer = esewa.check_status(payment.transaction_uuid, payment.amount)
    state = str(answer.get("status", "")).upper()
    right_amount = esewa.amount_of(answer.get("total_amount", 0)) == payment.amount
    with transaction.atomic():
        payment = PremiumPayment.objects.select_for_update().get(pk=payment.pk)
        if payment.status != STATUS.PENDING:
            return payment
        if state == "COMPLETE" and right_amount:
            payment.status = STATUS.PAID
            payment.paid_at = timezone.now()
            payment.esewa_ref = str(answer.get("ref_id") or "")[:64]
            if payment.user_id:
                payment.premium_until = extend(payment.user_id, payment.days)
            payment.save(update_fields=["status", "paid_at", "esewa_ref", "premium_until"])
            if payment.user_id:
                from notifications import services as notifications

                notifications.premium_started(payment, request)
        elif state in {"NOT_FOUND", "CANCELED", "FULL_REFUND", "PARTIAL_REFUND"} or (
            state == "COMPLETE" and not right_amount
        ):
            if state == "COMPLETE":
                logger.error("eSewa amount mismatch for premium payment %s: %r", payment.pk, answer)
            payment.status = STATUS.FAILED
            payment.save(update_fields=["status"])
        # PENDING / AMBIGUOUS: still waiting; asked again later (check_premium).
    return payment


def extend(user_id, days: int):
    """Add `days` of Premium: from now, or from the current end if still premium."""
    user = get_user_model().objects.select_for_update().get(pk=user_id)
    now = timezone.now()
    start_from = user.premium_until if user.premium_until and user.premium_until > now else now
    user.premium_until = start_from + timedelta(days=days)
    user.save(update_fields=["premium_until"])
    return user.premium_until


def check_pending(now=None) -> int:
    """Ask eSewa about premium payments still waiting (e.g. the tab was closed after
    paying). Returns how many were sorted out."""
    now = now or timezone.now()
    sorted_out = 0
    for payment in PremiumPayment.objects.filter(status=STATUS.PENDING).order_by("created_at"):
        try:
            confirm(payment)
        except esewa.EsewaError:
            logger.warning("Couldn't check premium payment %s with eSewa", payment.pk)
            continue
        payment.refresh_from_db()
        if payment.status == STATUS.PENDING and now - payment.created_at > GIVE_UP_AFTER:
            payment.status = STATUS.FAILED
            payment.save(update_fields=["status"])
        if payment.status != STATUS.PENDING:
            sorted_out += 1
    return sorted_out
