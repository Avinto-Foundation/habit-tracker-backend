from django.urls import path

from .views import (
    ChallengeDetailView,
    ChallengeJoinView,
    ChallengeLeaveView,
    MyChallengesView,
    SquadChallengesView,
)

# Mounted at /api/ in config/urls.py
urlpatterns = [
    path("squads/<int:pk>/challenges/", SquadChallengesView.as_view(), name="squad-challenges"),
    path("challenges/mine/", MyChallengesView.as_view(), name="my-challenges"),
    path("challenges/<int:pk>/", ChallengeDetailView.as_view(), name="challenge-detail"),
    path("challenges/<int:pk>/join/", ChallengeJoinView.as_view(), name="challenge-join"),
    path("challenges/<int:pk>/leave/", ChallengeLeaveView.as_view(), name="challenge-leave"),
]
