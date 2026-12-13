"""Sending browser push notifications (Web Push with VAPID keys).

- Push is on only when VAPID keys are set in .env; otherwise nothing is sent and
  the rest of the app works as usual.
- Messages are sent **after** the change is saved, in a background thread, so a
  slow push service never makes the request itself slow.
- A subscription the push service no longer knows (404 / 410: the person turned
  notifications off or cleared the browser) is deleted.
- A failed push is logged and never breaks anything.
"""

import json
import logging
from concurrent.futures import ThreadPoolExecutor

from django.conf import settings
from django.db import close_old_connections, transaction
from pywebpush import WebPushException, webpush

from .models import PushSubscription

logger = logging.getLogger(__name__)

APP_NAME = "HabitSquad"
GONE = {404, 410}
# How long the push service keeps a message for a device that's offline.
TTL_SECONDS = 24 * 60 * 60

_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="push")


def is_enabled() -> bool:
    return bool(settings.VAPID_PUBLIC_KEY and settings.VAPID_PRIVATE_KEY)


def send_now(user_id: int, payload: dict) -> int:
    """Push `payload` to every device of the user, now. Returns how many got it."""
    if not is_enabled():
        return 0
    delivered = 0
    data = json.dumps(payload)
    for subscription in PushSubscription.objects.filter(user_id=user_id):
        try:
            webpush(
                subscription.as_subscription_info(),
                data=data,
                vapid_private_key=settings.VAPID_PRIVATE_KEY,
                vapid_claims={"sub": settings.VAPID_SUBJECT},
                ttl=TTL_SECONDS,
                timeout=10,
            )
            delivered += 1
        except WebPushException as error:
            status = getattr(error.response, "status_code", None)
            if status in GONE:
                subscription.delete()
            else:
                logger.warning("Push to subscription %s failed: %s", subscription.pk, error)
        except Exception:
            logger.exception("Push to subscription %s failed", subscription.pk)
    return delivered


def _send(user_id: int, payload: dict) -> None:
    try:
        send_now(user_id, payload)
    except Exception:
        logger.exception("Couldn't send push notifications")


def _send_on_worker(user_id: int, payload: dict) -> None:
    try:
        _send(user_id, payload)
    finally:
        close_old_connections()  # the worker thread has its own database connection


def _send_in_background(user_id: int, payload: dict) -> None:
    if settings.PUSH_IN_BACKGROUND:
        _pool.submit(_send_on_worker, user_id, payload)
    else:
        _send(user_id, payload)


def send_after_save(user_id: int, payload: dict) -> None:
    """Push once the current change is saved (nothing if push is off)."""
    if is_enabled():
        transaction.on_commit(lambda: _send_in_background(user_id, payload))


def message(body: str, url: str, tag: str) -> dict:
    """What the app's service worker shows: title, text, the page to open on
    click, and a tag (a newer message with the same tag replaces the older one)."""
    return {"title": APP_NAME, "body": body, "url": url, "tag": tag}
