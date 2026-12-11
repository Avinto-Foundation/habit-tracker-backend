from django.core.management.base import BaseCommand

from notifications.models import KEEP_DAYS, Notification, oldest_kept


class Command(BaseCommand):
    help = f"Delete notifications older than {KEEP_DAYS} days (run once a day, e.g. by cron)."

    def handle(self, *args, **options):
        deleted, _ = Notification.objects.filter(created_at__lt=oldest_kept()).delete()
        self.stdout.write(f"Deleted {deleted} old notification(s).")
