from django.urls import path

from .views import FeedView, NudgeListCreateView, ReactionListView, ReactionView

# Mounted at /api/ in config/urls.py
urlpatterns = [
    path("feed/", FeedView.as_view(), name="feed"),
    path("feed/<int:pk>/reaction/", ReactionView.as_view(), name="feed-reaction"),
    path("feed/<int:pk>/reactions/", ReactionListView.as_view(), name="feed-reactions"),
    path("nudges/", NudgeListCreateView.as_view(), name="nudges"),
]
