from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand

from badges.services import check_everything


class Command(BaseCommand):
    help = (
        "Give everyone the badges their history has already earned (e.g. after badges "
        "were added). Quiet: no notifications. Safe to run again."
    )

    def handle(self, *args, **options):
        given = 0
        for user in get_user_model().objects.filter(is_active=True).iterator():
            given += len(check_everything(user))
        self.stdout.write(f"Gave {given} badge(s).")
