from django.urls import path

from .views import MyBadgesView

# Mounted at /api/ in config/urls.py
urlpatterns = [
    path("badges/", MyBadgesView.as_view(), name="my-badges"),
]
