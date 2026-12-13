"""Pay people back when the thing their pledge was on goes away.

Signals (not the views) so every way it can happen is covered: leaving a
challenge, being dropped when leaving a squad, cancelling, deleting a squad (its
challenges go too), and deleting an account.
"""

from django.db.models.signals import pre_delete
from django.dispatch import receiver

from challenges.models import Challenge, Participant

from . import services


@receiver(pre_delete, sender=Challenge)
def challenge_going(sender, instance, **kwargs):
    services.refund_everyone(instance.pk)


@receiver(pre_delete, sender=Participant)
def participant_going(sender, instance, **kwargs):
    # A decided result keeps its outcome; otherwise pay back.
    if instance.completed is None:
        services.refund_leaver(instance.challenge_id, instance.user_id)
