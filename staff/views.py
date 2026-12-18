from django.contrib.auth import get_user_model
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiExample, OpenApiParameter, extend_schema
from rest_framework import generics
from rest_framework.exceptions import ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response

from accounts.models import Role
from accounts.permissions import IsAdmin, IsModerator

from . import services
from .serializers import StaffUserSerializer, StaffUserUpdateSerializer, StatsSerializer

User = get_user_model()


class AdminPagination(PageNumberPagination):
    page_size = 20


def users_with_counts():
    return User.objects.annotate(
        habit_count=Count("habits", distinct=True),
        open_report_count=Count(
            "reports_about", filter=Q(reports_about__status="open"), distinct=True
        ),
    )


@extend_schema(tags=["admin"])
class StaffUserListView(generics.ListAPIView):
    """GET /api/admin/users/"""

    serializer_class = StaffUserSerializer
    permission_classes = [IsModerator]
    pagination_class = AdminPagination

    @extend_schema(
        summary="Users (moderators and admins)",
        description="Newest first, 20 a page, with their role, whether the account is on, "
        "habits and open reports about them. Filter with `?search=` (name, username or "
        "email), `?role=` and `?active=true|false`.",
        parameters=[
            OpenApiParameter("search", OpenApiTypes.STR),
            OpenApiParameter("role", OpenApiTypes.STR, enum=Role.values),
            OpenApiParameter("active", OpenApiTypes.BOOL),
        ],
    )
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    def get_queryset(self):
        params = self.request.query_params
        users = users_with_counts().order_by("-date_joined", "-id")
        search = params.get("search", "").strip()
        if search:
            users = users.filter(
                Q(username__icontains=search)
                | Q(full_name__icontains=search)
                | Q(email__icontains=search)
            )
        role = params.get("role")
        if role:
            if role not in Role.values:
                raise ValidationError({"role": ["Use member, moderator or admin."]})
            if role == Role.ADMIN:
                users = users.filter(Q(role=role) | Q(is_superuser=True))
            else:
                users = users.filter(role=role, is_superuser=False)
        active = params.get("active", "").lower()
        if active in ("true", "false"):
            users = users.filter(is_active=active == "true")
        return users


@extend_schema(tags=["admin"])
class StaffUserDetailView(generics.GenericAPIView):
    """PATCH /api/admin/users/<id>/"""

    serializer_class = StaffUserUpdateSerializer
    permission_classes = [IsModerator]

    @extend_schema(
        summary="Deactivate, reactivate or change someone's role",
        description=(
            "* `is_active`: `false` switches the account off (logged out everywhere, can't "
            "log in, hidden from search, feeds, friends and squads; nothing is deleted), "
            "`true` switches it back on. Moderators: members only. Admins: members and "
            "moderators. Never yourself or an admin.\n"
            "* `role`: `member`, `moderator` or `admin`, **admins only**, never your own. "
            "Admins also get `is_staff` (the Django admin).\n\n"
            "400 with `detail` when it isn't allowed."
        ),
        examples=[
            OpenApiExample("Deactivate", value={"is_active": False}, request_only=True),
            OpenApiExample("Make moderator", value={"role": "moderator"}, request_only=True),
        ],
        responses=StaffUserSerializer,
    )
    def patch(self, request, pk):
        target = get_object_or_404(User, pk=pk)
        data = StaffUserUpdateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        values = data.validated_data
        try:
            if "role" in values:
                services.check_can_set_role(request.user, target)
            if "is_active" in values:
                services.check_can_manage(request.user, target)
        except services.NotAllowed as problem:
            raise ValidationError({"detail": str(problem)}) from None

        if "role" in values:
            services.set_role(target, values["role"])
        if values.get("is_active") is False:
            services.deactivate(target)
        elif values.get("is_active") is True:
            services.reactivate(target)
        updated = users_with_counts().get(pk=target.pk)
        return Response(StaffUserSerializer(updated, context={"request": request}).data)


@extend_schema(tags=["admin"])
class StatsView(generics.GenericAPIView):
    """GET /api/admin/stats/"""

    serializer_class = StatsSerializer
    permission_classes = [IsAdmin]

    @extend_schema(
        summary="App numbers (admins)",
        description="Users, check-ins, squads, challenges, open reports and pledges (test "
        "mode) by status. Check-in times are counted back from now.",
    )
    def get(self, request):
        return Response(StatsSerializer(services.stats()).data)
