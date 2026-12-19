from django.core.management.base import BaseCommand

from premium.services import check_pending


class Command(BaseCommand):
    help = "Ask eSewa about premium payments still waiting (run it every 15 minutes)."

    def handle(self, *args, **options):
        self.stdout.write(f"Sorted out {check_pending()} waiting premium payment(s).")
