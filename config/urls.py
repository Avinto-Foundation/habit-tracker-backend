from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path, re_path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

from files.views import serve as serve_stored_file

from .jobs import run_jobs
from .views import health

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/health/", health, name="health"),
    path("api/jobs/run/", run_jobs, name="jobs-run"),
    path("api/auth/", include("accounts.urls")),
    path("api/", include("habits.urls")),
    path("api/", include("friends.urls")),
    path("api/", include("squads.urls")),
    path("api/", include("feed.urls")),
    path("api/", include("live.urls")),
    path("api/", include("notifications.urls")),
    path("api/", include("reminders.urls")),
    path("api/", include("push.urls")),
    path("api/", include("challenges.urls")),
    path("api/", include("pledges.urls")),
    path("api/", include("integrations.urls")),
    path("api/", include("badges.urls")),
    path("api/", include("reports.urls")),
    path("api/", include("staff.urls")),
    path("api/", include("payments.urls")),
    path("api/", include("premium.urls")),
    # API docs
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="swagger-ui"),
]

# Uploaded files (profile photos): from the database when MEDIA_STORAGE=database
# (deployed), otherwise from the media/ folder (only while DEBUG is on: `static()`
# does nothing without it).
if settings.MEDIA_STORAGE == "database":
    urlpatterns += [
        re_path(r"^media/(?P<name>.+)$", serve_stored_file, name="stored-file"),
    ]
else:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
