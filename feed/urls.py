from django.urls import path

from .views import FeedView

# Mounted at /api/ in config/urls.py
urlpatterns = [
    path("feed/", FeedView.as_view(), name="feed"),
]
