from django.contrib.auth import get_user_model
from django.shortcuts import get_object_or_404
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiExample, OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import generics, status
from rest_framework.exceptions import ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from accounts.permissions import IsModerator
from feed.services import feed_for
from staff import services as staff

from . import services
from .models import Report
from .serializers import (
    AdminReportSerializer,
    MyReportSerializer,
    ReportCreateSerializer,
    ResolveSerializer,
)

User = get_user_model()
ALREADY = "You've already reported this. A moderator will look at it."


@extend_schema(tags=["reports"])
class ReportCreateView(generics.GenericAPIView):
    """POST /api/reports/"""

    serializer_class = ReportCreateSerializer
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "report"

    @extend_schema(
        summary="Report a person or a feed item",
        description=(
            "Send `username` to report a person, or `feed_item` (an id from the feed) to "
            "report a check-in, with a `reason` and an optional `note`. Moderators see it; "
            "the person reported isn't told who reported them.\n\n"
            "You can't report yourself, and only feed items you can see. One open report "
            "per person or item (400 for a second one). Max 10 per hour."
        ),
        examples=[
            OpenApiExample(
                "A person", value={"username": "aarav", "reason": "spam"}, request_only=True
            ),
            OpenApiExample(
                "A feed item",
                value={"feed_item": 42, "reason": "inappropriate", "note": "Rude habit name"},
                request_only=True,
            ),
        ],
        responses={201: MyReportSerializer},
    )
    def post(self, request):
        data = ReportCreateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        values = data.validated_data
        me = request.user
        user = activity = None
        if "feed_item" in values:
            activity = feed_for(me).filter(pk=values["feed_item"]).select_related("habit").first()
            if activity is None:
                raise ValidationError({"feed_item": ["That feed item doesn't exist."]})
            if activity.actor_id == me.pk:
                raise ValidationError({"feed_item": ["You can't report your own check-in."]})
        else:
            user = User.objects.filter(username__iexact=values["username"], is_active=True).first()
            if user is None:
                raise ValidationError({"username": ["No one has that username."]})
            if user.pk == me.pk:
                raise ValidationError({"username": ["You can't report yourself."]})
        try:
            report = services.create(
                me, values["reason"], values["note"], user=user, activity=activity
            )
        except services.AlreadyReported:
            raise ValidationError({"detail": ALREADY}) from None
        return Response(MyReportSerializer(report).data, status=status.HTTP_201_CREATED)


class AdminPagination(PageNumberPagination):
    page_size = 20


@extend_schema(tags=["admin"])
class AdminReportListView(generics.ListAPIView):
    """GET /api/admin/reports/"""

    serializer_class = AdminReportSerializer
    permission_classes = [IsModerator]
    pagination_class = AdminPagination

    @extend_schema(
        summary="Reports (moderators and admins)",
        description="Newest first, 20 a page. `?status=open` (the default), `resolved`, "
        "`dismissed` or `all`.",
        parameters=[
            OpenApiParameter(
                "status",
                OpenApiTypes.STR,
                enum=["open", "resolved", "dismissed", "all"],
                description="Default: open.",
            )
        ],
    )
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    def get_queryset(self):
        reports = Report.objects.select_related("reporter", "reported_user", "handled_by")
        wanted = self.request.query_params.get("status", Report.Status.OPEN)
        if wanted == "all":
            return reports
        if wanted not in Report.Status.values:
            raise ValidationError({"status": ["Use open, resolved, dismissed or all."]})
        return reports.filter(status=wanted)


@extend_schema(tags=["admin"])
class AdminReportResolveView(generics.GenericAPIView):
    """POST /api/admin/reports/<id>/resolve/"""

    serializer_class = ResolveSerializer
    permission_classes = [IsModerator]

    @extend_schema(
        summary="Handle a report (moderators and admins)",
        description=(
            "* `dismiss`: nothing wrong.\n"
            "* `remove_content`: delete the reported feed item (the check-in stays, it "
            "leaves everyone's feed).\n"
            "* `deactivate_user`: switch the reported person's account off (logged out "
            "everywhere, hidden everywhere, nothing deleted). Moderators can only "
            "deactivate members; admins can't be deactivated here.\n\n"
            "Removing an item or deactivating someone also closes the other open reports "
            "about the same item or person. 400 if the report was already handled or the "
            "action isn't allowed."
        ),
        responses={200: AdminReportSerializer, 400: OpenApiResponse(description="Not allowed.")},
    )
    def post(self, request, pk):
        report = get_object_or_404(Report, pk=pk)
        data = ResolveSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        try:
            report = services.resolve(
                report, request.user, data.validated_data["action"], data.validated_data["note"]
            )
        except staff.NotAllowed as problem:
            raise ValidationError({"detail": str(problem)}) from None
        return Response(AdminReportSerializer(report, context={"request": request}).data)
