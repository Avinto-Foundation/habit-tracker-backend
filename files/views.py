import mimetypes

from django.http import Http404, HttpResponse

from .models import StoredFile

# Names are random (see accounts.models.avatar_upload_path) and a file never
# changes, so browsers may keep it for a year.
CACHE = "public, max-age=31536000, immutable"


def serve(request, name: str) -> HttpResponse:
    """GET /media/<name>: a file kept in the database (MEDIA_STORAGE=database)."""
    stored = StoredFile.objects.filter(name=name).only("content").first()
    if stored is None:
        raise Http404("No such file.")
    content_type = mimetypes.guess_type(name)[0] or "application/octet-stream"
    response = HttpResponse(bytes(stored.content), content_type=content_type)
    response["Cache-Control"] = CACHE
    response["X-Content-Type-Options"] = "nosniff"
    return response
