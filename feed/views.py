from django.shortcuts import get_object_or_404
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import generics, serializers
from rest_framework.pagination import CursorPagination

from squads.models import Squad

from . import services
from .serializers import FeedItemSerializer


class FeedPagination(CursorPagination):
    """20 at a time, newest first. A cursor (not page numbers), so items added
    meanwhile never shift what "load more" returns."""

    page_size = 20
    ordering = ("-created_at", "-id")


class SquadQuerySerializer(serializers.Serializer):
    squad = serializers.IntegerField(required=False, min_value=1)


class FeedView(generics.ListAPIView):
    """GET /api/feed/: recent check-ins from me, my friends and my squad mates."""

    serializer_class = FeedItemSerializer
    pagination_class = FeedPagination

    @extend_schema(
        summary="Activity feed",
        description=(
            "Newest first: check-ins from **you, your friends and your squad mates**, "
            "with the streak right after each one and a `milestone` when it reached "
            "7, 30, 100 or 365 days (4, 12 or 52 weeks for weekly habits).\n\n"
            "Same privacy rules as profiles: only habits with `visibility: friends` that "
            "aren't archived. Making a habit private later hides its past activity too. "
            "Check-in notes are never shown. Undoing a check-in removes it.\n\n"
            "20 at a time: follow `next` to load more.\n\n"
            "`?squad=<id>`: only that squad's members (404 if you're not a member)."
        ),
        tags=["feed"],
        parameters=[OpenApiParameter("squad", OpenApiTypes.INT, description="A squad's id.")],
        responses={
            200: FeedItemSerializer(many=True),
            404: OpenApiResponse(description="No such squad of yours."),
        },
    )
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    def get_queryset(self):
        query = SquadQuerySerializer(data=self.request.query_params)
        query.is_valid(raise_exception=True)
        squad = None
        if "squad" in query.validated_data:
            squad = get_object_or_404(
                Squad, pk=query.validated_data["squad"], memberships__user=self.request.user
            )
        return services.feed_for(self.request.user, squad)
