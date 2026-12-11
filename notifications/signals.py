from django.db.models.signals import post_delete
from django.dispatch import receiver

from live import events as live

from .models import Notification, oldest_kept


@receiver(post_delete, sender=Notification)
def tell_the_app(sender, instance, **kwargs):
    """A notification went away (also through CASCADE, e.g. a removed reaction):
    the person's open app removes it too. Old ones are already hidden, so deleting
    them isn't announced."""
    if instance.created_at >= oldest_kept():
        live.notification_deleted(instance.pk, instance.recipient_id, instance.read)
