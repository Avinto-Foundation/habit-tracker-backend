from django.urls import path

from .views import (
    GitHubConnectFinishView,
    GitHubConnectView,
    GitHubSyncView,
    GitHubView,
    HabitGitHubView,
)

# Mounted at /api/ in config/urls.py
urlpatterns = [
    path("github/", GitHubView.as_view(), name="github"),
    path("github/connect/", GitHubConnectView.as_view(), name="github-connect"),
    path(
        "github/connect/finish/", GitHubConnectFinishView.as_view(), name="github-connect-finish"
    ),
    path("github/sync/", GitHubSyncView.as_view(), name="github-sync"),
    path("habits/<int:habit_id>/github/", HabitGitHubView.as_view(), name="habit-github"),
]
