"""Things only used when deployed: the jobs address for an outside scheduler, and
profile photos kept in the database (MEDIA_STORAGE=database)."""

from io import BytesIO

import pytest
from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import RequestFactory
from django.urls import reverse
from PIL import Image
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from config import jobs
from files.models import StoredFile
from files.storage import DatabaseStorage
from files.views import serve

User = get_user_model()
RUN = reverse("jobs-run")
SECRET = "a-long-random-secret"


# --- POST /api/jobs/run/ -------------------------------------------------------------


@pytest.fixture
def ran(monkeypatch, settings):
    """Record the jobs run instead of running them."""
    settings.JOBS_SECRET = SECRET
    calls = []

    def fake_call_command(name, stdout):
        calls.append(name)
        stdout.write(f"{name} ok\n")

    monkeypatch.setattr(jobs, "call_command", fake_call_command)
    return calls


def run(secret=SECRET):
    headers = {"HTTP_AUTHORIZATION": f"Bearer {secret}"} if secret else {}
    return APIClient().post(RUN, **headers)


def test_jobs_run_every_scheduled_job_in_order(db, ran):
    response = run()

    assert response.status_code == 200
    assert ran == jobs.JOBS
    assert ran == [
        "send_reminders",
        "check_pledges",
        "check_premium",
        "finish_challenges",
        "sync_github",
    ]
    assert response.data["jobs"]["sync_github"] == "sync_github ok"


def test_jobs_need_the_secret(db, ran):
    assert run(secret=None).status_code == 403
    assert run(secret="wrong").status_code == 403
    assert ran == []


def test_jobs_address_is_off_without_a_secret(db, settings, ran):
    settings.JOBS_SECRET = ""

    assert run(secret="").status_code == 404
    assert run(secret="anything").status_code == 404
    assert ran == []


def test_a_failing_job_doesnt_stop_the_others(db, monkeypatch, settings):
    settings.JOBS_SECRET = SECRET
    calls = []

    def flaky(name, stdout):
        calls.append(name)
        if name == "check_pledges":
            raise RuntimeError("eSewa is down")

    monkeypatch.setattr(jobs, "call_command", flaky)

    response = run()

    assert response.status_code == 500  # so the scheduler shows it failed
    assert calls == jobs.JOBS
    assert response.data["jobs"]["check_pledges"] == "failed"
    assert response.data["jobs"]["sync_github"] == "done"


def test_the_real_jobs_run(db, settings):
    settings.JOBS_SECRET = SECRET

    response = run()

    assert response.status_code == 200
    assert set(response.data["jobs"]) == set(jobs.JOBS)


# --- Files in the database ---------------------------------------------------------------


def test_database_storage_saves_reads_and_deletes(db):
    storage = DatabaseStorage()

    name = storage.save("avatars/1/a.webp", ContentFile(b"picture"))

    assert name == "avatars/1/a.webp"
    assert storage.exists(name)
    assert storage.size(name) == 7
    assert storage.open(name).read() == b"picture"
    assert storage.url(name) == "/media/avatars/1/a.webp"

    # A second file with the same name gets a new name, like on disk.
    other = storage.save("avatars/1/a.webp", ContentFile(b"another"))
    assert other != name
    assert StoredFile.objects.count() == 2

    storage.delete(name)
    assert not storage.exists(name)
    with pytest.raises(FileNotFoundError):
        storage.open(name)
    with pytest.raises(FileNotFoundError):
        storage.size(name)


def test_stored_files_are_served_with_their_type_and_kept_by_browsers(db):
    DatabaseStorage().save("avatars/1/a.webp", ContentFile(b"RIFF....WEBP"))
    request = RequestFactory().get("/media/avatars/1/a.webp")

    response = serve(request, "avatars/1/a.webp")

    assert response.status_code == 200
    assert response.content == b"RIFF....WEBP"
    assert response["Content-Type"] == "image/webp"
    assert "max-age=31536000" in response["Cache-Control"]


def test_a_missing_stored_file_is_404(db):
    from django.http import Http404

    with pytest.raises(Http404):
        serve(RequestFactory().get("/media/nope.webp"), "nope.webp")


@pytest.fixture
def in_database(settings):
    settings.STORAGES = {
        **settings.STORAGES,
        "default": {"BACKEND": "files.storage.DatabaseStorage"},
    }


def photo():
    buffer = BytesIO()
    Image.new("RGB", (100, 80), color=(200, 50, 50)).save(buffer, format="JPEG")
    return SimpleUploadedFile("photo.jpg", buffer.getvalue())


def test_profile_photos_go_to_the_database(db, in_database):
    user = User.objects.create_user(
        email="sam@example.com", username="sam", full_name="Sam", password="x-Strong-pass-1"
    )
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {AccessToken.for_user(user)}")

    response = client.put(reverse("me-avatar"), {"avatar": photo()}, format="multipart")

    assert response.status_code == 200
    user.refresh_from_db()
    stored = StoredFile.objects.get()
    assert stored.name == user.avatar.name
    assert response.data["avatar"] == f"http://testserver/media/{stored.name}"

    # A new photo replaces the old one; removing it deletes it.
    client.put(reverse("me-avatar"), {"avatar": photo()}, format="multipart")
    assert StoredFile.objects.count() == 1
    client.delete(reverse("me-avatar"))
    assert not StoredFile.objects.exists()
