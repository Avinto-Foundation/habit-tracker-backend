from django.urls import path

from .views import EsewaVerifyView, PledgeView

# Mounted at /api/ in config/urls.py
urlpatterns = [
    path("challenges/<int:pk>/pledge/", PledgeView.as_view(), name="challenge-pledge"),
    path("pledges/esewa/verify/", EsewaVerifyView.as_view(), name="pledge-esewa-verify"),
]
