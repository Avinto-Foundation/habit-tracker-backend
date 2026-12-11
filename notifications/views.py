from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import generics, status
from rest_framework.pagination import CursorPagination
from rest_framework.response import Response

from live import events as live

from . import services
from .models import Notification
from .serializers import RELATED, NotificationSerializer, UnreadCountSerializer

NOT_FOUND = OpenApiResponse(description="No such notification of yours.")


class NotificationPagination(CursorPagination):
    """20 at a time, newest first (a cursor, so new ones never shift "load more")."""

    page_size = 20
    ordering = ("-created_at", "-id")


class NotificationListView(generics.ListAPIView):
    """GET /api/notifications/"""

    serializer_class = NotificationSerializer
    pagination_class = NotificationPagination

    @extend_schema(
        summary="My notifications",
        description=(
            "Things that happened to you in the last 30 days, newest first, 20 at a time: "
            "`friend_request`, `friend_accepted`, `squad_invite`, `reaction`, `nudge`. Each "
            "has ready-made `text` and a `link` (a page of the app). Requests and invites "
            "disappear once answered or cancelled; a removed reaction removes its "
            "notification. New ones also arrive live (`notification.created`)."
        ),
        tags=["notifications"],
    )
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    def get_queryset(self):
        return services.visible_to(self.request.user).select_related(*RELATED)


class UnreadCountView(generics.GenericAPIView):
    """GET /api/notifications/unread-count/"""

    serializer_class = UnreadCountSerializer

    @extend_schema(
        summary="How many are unread",
        description="For the number on the bell.",
        tags=["notifications"],
    )
    def get(self, request):
        count = services.visible_to(request.user).filter(read_at__isnull=True).count()
        return Response({"count": count})


class MarkReadView(generics.GenericAPIView):
    """POST /api/notifications/<id>/read/"""

    serializer_class = NotificationSerializer

    @extend_schema(
        summary="Mark one as read",
        description="Nothing changes if it was read already.",
        tags=["notifications"],
        request=None,
        responses={204: None, 404: NOT_FOUND},
    )
    def post(self, request, pk):
        notification = get_object_or_404(services.visible_to(request.user), pk=pk)
        if notification.read_at is None:
            notification.read_at = timezone.now()
            notification.save(update_fields=["read_at"])
            live.notifications_read(request.user.pk, [notification.pk])
        return Response(status=status.HTTP_204_NO_CONTENT)


class MarkAllReadView(generics.GenericAPIView):
    """POST /api/notifications/read-all/"""

    serializer_class = NotificationSerializer

    @extend_schema(
        summary="Mark all as read",
        tags=["notifications"],
        request=None,
        responses={204: None},
    )
    def post(self, request):
        unread = services.visible_to(request.user).filter(read_at__isnull=True)
        ids = list(unread.values_list("pk", flat=True))
        Notification.objects.filter(pk__in=ids).update(read_at=timezone.now())
        live.notifications_read(request.user.pk, ids)
        return Response(status=status.HTTP_204_NO_CONTENT)
