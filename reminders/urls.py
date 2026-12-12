from django.urls import path

from .views import MyReminderSettingsView, UnsubscribeView

urlpatterns = [
    path("auth/me/reminders/", MyReminderSettingsView.as_view(), name="me-reminders"),
    path(
        "reminders/unsubscribe/<str:token>/", UnsubscribeView.as_view(), name="reminders-unsubscribe"
    ),
]
