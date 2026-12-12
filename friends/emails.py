"""Inviting someone to HabitSquad by email (with my personal invite link)."""

from django.conf import settings
from django.core.mail import send_mail

from . import invites

APP_NAME = "HabitSquad"


def send_invite(inviter, email: str) -> None:
    link = invites.link_for(inviter).url
    name = inviter.full_name
    send_mail(
        subject=f"{name} invited you to {APP_NAME}",
        message=(
            f"Hi,\n\n"
            f"{name} (@{inviter.username}) would like you to build habits together on "
            f"{APP_NAME}: track your habits, keep your streaks going and cheer each other on.\n\n"
            f"Join through this link (you'll be friends once you say yes):\n"
            f"{link}\n\n"
            f"If you don't know {name}, you can ignore this email.\n\n"
            f"The {APP_NAME} team"
        ),
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[email],
    )
