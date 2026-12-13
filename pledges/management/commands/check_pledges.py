from django.core.management.base import BaseCommand

from pledges.services import check_pending


class Command(BaseCommand):
    help = "Ask eSewa about pledge payments still waiting (run it every 15 minutes)."

    def handle(self, *args, **options):
        self.stdout.write(f"Sorted out {check_pending()} waiting pledge payment(s).")
