"""Reporting people and feed items, and what moderators do with reports.

Resolving a report can:

* **dismiss** it (nothing wrong),
* **remove_content**: delete the reported feed item (the check-in itself stays, it
  just leaves everyone's feed), or
* **deactivate_user**: switch the reported person's account off (staff.services).

Removing an item or deactivating someone also closes every other open report about
the same item or person, with the same action, so nobody handles it twice.
"""

from django.db import IntegrityError, transaction
from django.utils import timezone

from live import events as live
from staff import services as staff

from .models import Report

STATUS = Report.Status
ACTION = Report.Action


class AlreadyReported(Exception):
    """This person already has an open report about this."""


def item_text(activity) -> str:
    """What a feed item shows, e.g. "Check-in: Read (20 Nov)"."""
    day = activity.date
    return f"Check-in: {activity.habit.name} ({day.day} {day:%b})"[:200]


def create(reporter, reason: str, note: str = "", user=None, activity=None) -> Report:
    """Report `user`, or `activity` (a feed item; its poster is the reported user)."""
    if activity is not None:
        user = activity.actor
        if Report.objects.filter(reporter=reporter, activity=activity, status=STATUS.OPEN).exists():
            raise AlreadyReported
    elif Report.objects.filter(
        reporter=reporter, reported_user=user, about_item=False, status=STATUS.OPEN
    ).exists():
        raise AlreadyReported
    try:
        with transaction.atomic():
            return Report.objects.create(
                reporter=reporter,
                reported_user=user,
                activity=activity,
                about_item=activity is not None,
                item_text=item_text(activity) if activity is not None else "",
                reason=reason,
                note=note,
            )
    except IntegrityError as error:  # sent twice at the same moment
        raise AlreadyReported from error


def _close(reports, moderator, action: str, note: str) -> None:
    reports.update(
        status=STATUS.DISMISSED if action == ACTION.DISMISS else STATUS.RESOLVED,
        action=action,
        handled_by=moderator,
        handled_at=timezone.now(),
        resolution_note=note,
    )


@transaction.atomic
def resolve(report: Report, moderator, action: str, note: str = "") -> Report:
    """Handle an open report. Raises staff.NotAllowed when the action can't be done."""
    report = Report.objects.select_for_update().get(pk=report.pk)
    if report.status != STATUS.OPEN:
        raise staff.NotAllowed("This report has already been handled.")

    if action == ACTION.DISMISS:
        _close(Report.objects.filter(pk=report.pk), moderator, action, note)

    elif action == ACTION.REMOVE_CONTENT:
        activity = report.activity
        if activity is None:
            raise staff.NotAllowed("There's no feed item to remove (it's already gone).")
        _close(
            Report.objects.filter(activity=activity, status=STATUS.OPEN), moderator, action, note
        )
        live.feed_deleted(activity)
        activity.delete()  # reactions and their notifications go with it

    elif action == ACTION.DEACTIVATE_USER:
        target = report.reported_user
        staff.check_can_manage(moderator, target)
        _close(
            Report.objects.filter(reported_user=target, status=STATUS.OPEN),
            moderator,
            action,
            note,
        )
        staff.deactivate(target)

    else:
        raise staff.NotAllowed("Unknown action.")

    report.refresh_from_db()
    return report
