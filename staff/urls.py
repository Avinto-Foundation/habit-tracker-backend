from django.urls import path

from .views import StaffUserDetailView, StaffUserListView, StatsView

# Mounted at /api/ in config/urls.py
urlpatterns = [
    path("admin/users/", StaffUserListView.as_view(), name="admin-users"),
    path("admin/users/<int:pk>/", StaffUserDetailView.as_view(), name="admin-user"),
    path("admin/stats/", StatsView.as_view(), name="admin-stats"),
]
