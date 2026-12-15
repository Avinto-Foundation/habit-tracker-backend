from drf_spectacular.utils import extend_schema
from rest_framework.response import Response
from rest_framework.views import APIView

from . import catalog, services
from .serializers import MyBadgesSerializer, badge_data


def achievements_of(user) -> dict:
    """Points, level and the earned badges (oldest first), as profiles show them."""
    have = services.earned(user)
    badges = sorted(have.values(), key=lambda entry: (entry.earned_at, entry.pk))
    return {
        **services.progress_of(user),
        "badges": [{**badge_data(entry.info), "earned_at": entry.earned_at} for entry in badges],
    }


@extend_schema(tags=["badges"])
class MyBadgesView(APIView):
    """GET /api/badges/"""

    @extend_schema(
        summary="My points, level and badges",
        description=(
            "**Points:** 10 per check-in (by hand or from GitHub) and 50 per completed "
            "challenge, worked out from your history, so undoing a check-in takes its points "
            "away.\n\n"
            "**Levels:** 1 = 0 · 2 = 100 · 3 = 250 · 4 = 500 · 5 = 1,000 · 6 = 2,000 · "
            "7 = 3,500 · 8 = 5,000 · 9 = 7,500 · 10 = 10,000 points.\n\n"
            "**Badges:** every badge, earned or not, with how to earn it. A badge is earned "
            "once and kept, and earning one sends a `badge_earned` notification."
        ),
        responses=MyBadgesSerializer,
    )
    def get(self, request):
        have = services.earned(request.user)
        badges = []
        for badge in catalog.BADGES:
            entry = have.get(badge.key)
            badges.append(
                {
                    **badge_data(badge),
                    "earned": entry is not None,
                    "earned_at": entry.earned_at if entry else None,
                }
            )
        data = {**services.progress_of(request.user), "badges": badges}
        return Response(MyBadgesSerializer(data).data)
