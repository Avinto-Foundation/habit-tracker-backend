"""Daily reminder emails: who gets one, what it says, and one-click unsubscribe."""

import logging
from datetime import datetime, timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core import signing
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string
from django.utils import timezone

from habits.dates import user_today, user_tz
from habits.models import Habit
from habits.streaks import today_overview
from push import services as push

from .models import ReminderSettings, settings_for

logger = logging.getLogger(__name__)
User = get_user_model()

APP_NAME = "HabitSquad"
# The job runs every 15 minutes; a reminder may go out up to an hour after its
# time, so a missed run (e.g. a restart) doesn't skip the day.
WINDOW = timedelta(hours=1)
UNSUBSCRIBE_SALT = "reminders.unsubscribe"


# --- Unsubscribe links -----------------------------------------------------------


def unsubscribe_token(user) -> str:
    """A token that turns off this user's reminders. Signed with SECRET_KEY, so it
    can't be guessed or changed, and needs no database row."""
    return signing.dumps(user.pk, salt=UNSUBSCRIBE_SALT)


def user_from_token(token: str):
    """The active user a token belongs to, or None if it's broken."""
    try:
        user_id = signing.loads(token, salt=UNSUBSCRIBE_SALT)
    except signing.BadSignature:
        return None
    return User.objects.filter(pk=user_id, is_active=True).first()


def unsubscribe_url(user) -> str:
    return f"{settings.FRONTEND_URL}/unsubscribe/{unsubscribe_token(user)}"


def turn_off(user) -> None:
    ReminderSettings.objects.update_or_create(user=user, defaults={"enabled": False})


# --- Who gets a reminder ---------------------------------------------------------


def is_time(user, reminder: ReminderSettings, now: datetime) -> bool:
    """Is it reminder time for `user` (their clock), and not looked at yet today?"""
    if not reminder.enabled:
        return False
    local_now = now.astimezone(user_tz(user))
    if reminder.last_checked_on == local_now.date():
        return False
    start = datetime.combine(local_now.date(), reminder.time, tzinfo=local_now.tzinfo)
    return start <= local_now < start + WINDOW


def habits_left(user) -> list[Habit]:
    """Habits due today that aren't done yet (private ones too: it's their own email)."""
    habits = Habit.objects.filter(owner=user, archived=False).prefetch_related("checkins")
    overview = today_overview(user, habits)
    return [entry["habit"] for entry in overview["due"] if not entry["done_today"]]


# --- The email and the push --------------------------------------------------------


def subject_for(habits) -> str:
    count = len(habits)
    return f"You still have {count} habit{'s' if count != 1 else ''} to do today"


def send_reminder(user, habits) -> None:
    context = {
        "app_name": APP_NAME,
        "name": user.get_short_name(),
        "habits": habits,
        "app_url": f"{settings.FRONTEND_URL}/",
        "unsubscribe_url": unsubscribe_url(user),
        "settings_url": f"{settings.FRONTEND_URL}/profile",
    }
    email = EmailMultiAlternatives(
        subject=subject_for(habits),
        body=render_to_string("reminders/reminder_email.txt", context),
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[user.email],
        # Lets email apps show their own "Unsubscribe" button.
        headers={"List-Unsubscribe": f"<{context['unsubscribe_url']}>"},
    )
    email.attach_alternative(render_to_string("reminders/reminder_email.html", context), "text/html")
    email.send()


def send_reminder_push(user, habits) -> None:
    """The same reminder as a push notification, to devices with push on. Sent only
    after the email went out (so a retry never pushes twice); never raises."""
    names = ", ".join(habit.name for habit in habits[:3])
    more = f" and {len(habits) - 3} more" if len(habits) > 3 else ""
    try:
        push.send_now(
            user.pk, push.message(f"{subject_for(habits)}: {names}{more}", "/", tag="reminder")
        )
    except Exception:
        logger.exception("Couldn't push the reminder to user %s", user.pk)


def send_due_reminders(now: datetime | None = None) -> int:
    """Send every reminder that's due now. Returns how many were sent.

    A failure for one person (e.g. the mail server refused) is logged and doesn't
    stop the others; that person is tried again on the next run.
    """
    now = now or timezone.now()
    sent = 0
    users = User.objects.filter(is_active=True).select_related("reminder_settings")
    for user in users.iterator():
        reminder = settings_for(user)
        if not is_time(user, reminder, now):
            continue
        habits = habits_left(user)
        try:
            if habits:
                send_reminder(user, habits)
                sent += 1
        except Exception:
            logger.exception("Couldn't send the reminder to user %s", user.pk)
            continue
        if habits:
            send_reminder_push(user, habits)
        reminder.last_checked_on = user_today(user)
        reminder.save()
    return sent
