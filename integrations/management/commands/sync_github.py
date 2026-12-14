from django.core.management.base import BaseCommand

from integrations.services import sync_all


class Command(BaseCommand):
    help = "Check habits in from new GitHub pushes (run every 15 minutes)."

    def handle(self, *args, **options):
        accounts, checkins = sync_all()
        self.stdout.write(f"Synced {accounts} GitHub account(s), made {checkins} check-in(s).")
