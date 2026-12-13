from django.core.management.base import BaseCommand

from challenges.services import decide_results


class Command(BaseCommand):
    help = "Decide the results of challenges that are over (run it every 15 minutes)."

    def handle(self, *args, **options):
        decided = decide_results()
        self.stdout.write(f"Decided {decided} challenge result(s).")
