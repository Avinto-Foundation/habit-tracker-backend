from django.urls import path

from .views import AdminReportListView, AdminReportResolveView, ReportCreateView

# Mounted at /api/ in config/urls.py
urlpatterns = [
    path("reports/", ReportCreateView.as_view(), name="reports"),
    path("admin/reports/", AdminReportListView.as_view(), name="admin-reports"),
    path(
        "admin/reports/<int:pk>/resolve/",
        AdminReportResolveView.as_view(),
        name="admin-report-resolve",
    ),
]
