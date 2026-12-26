"""POST /api/jobs/run/: run the regular jobs, for an outside scheduler.

Free hosts (e.g. Render) don't run a scheduler, so a free service such as
cron-job.org calls this address every 10 minutes. It runs the same jobs as the
Docker `scheduler` service; each one is safe to run often (it only does what's due).
The calls also keep a free server from going to sleep.

Only callers that know JOBS_SECRET can run it: they send
`Authorization: Bearer <JOBS_SECRET>`. Without JOBS_SECRET the address is off (404).
"""

import hmac
import io
import logging

from django.conf import settings
from django.core.management import call_command
from drf_spectacular.utils import extend_schema
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response

logger = logging.getLogger(__name__)

# The same jobs, in the same order, as the scheduler in docker-compose.yml.
JOBS = ["send_reminders", "check_pledges", "check_premium", "finish_challenges", "sync_github"]


def _allowed(request: Request) -> bool:
    secret = settings.JOBS_SECRET
    given = request.headers.get("Authorization", "")
    return bool(secret) and hmac.compare_digest(given.encode(), f"Bearer {secret}".encode())


@extend_schema(exclude=True)  # for the scheduler only, not for the app
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def run_jobs(request: Request) -> Response:
    if not settings.JOBS_SECRET:
        return Response({"detail": "Not found."}, status=404)
    if not _allowed(request):
        return Response({"detail": "Wrong or missing secret."}, status=403)

    results = {}
    for job in JOBS:
        output = io.StringIO()
        try:
            call_command(job, stdout=output)
        except Exception:  # one failing job mustn't stop the others
            logger.exception("Job %s failed", job)
            results[job] = "failed"
        else:
            results[job] = output.getvalue().strip() or "done"
    failed = any(result == "failed" for result in results.values())
    return Response({"jobs": results}, status=500 if failed else 200)
