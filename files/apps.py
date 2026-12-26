from django.apps import AppConfig


class FilesConfig(AppConfig):
    """Uploaded files (profile photos) kept in the database, for hosts whose disk is
    wiped on every deploy. Used when MEDIA_STORAGE=database (see config/settings.py)."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "files"
