"""A Django storage that keeps uploaded files in the database (`StoredFile`).

Why: free hosts like Render wipe their disk on every deploy and restart, so photos
saved as files would disappear. Profile photos are small (a 512 px WebP, usually
under 50 KB), so the database holds them easily. They're served by `files.views`
at the usual /media/<name> address.

Everything else (ImageField, `avatar.url`, deleting the old photo) works the same
as with files on disk.
"""

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.storage import Storage
from django.utils.deconstruct import deconstructible


@deconstructible
class DatabaseStorage(Storage):
    def _open(self, name, mode="rb"):
        from .models import StoredFile

        try:
            stored = StoredFile.objects.get(name=name)
        except StoredFile.DoesNotExist:
            raise FileNotFoundError(name) from None
        return ContentFile(bytes(stored.content), name=name)

    def _save(self, name, content):
        from .models import StoredFile

        content.seek(0)
        data = content.read()
        StoredFile.objects.create(name=name, content=data, size=len(data))
        return name

    def delete(self, name):
        from .models import StoredFile

        StoredFile.objects.filter(name=name).delete()

    def exists(self, name):
        from .models import StoredFile

        return StoredFile.objects.filter(name=name).exists()

    def size(self, name):
        from .models import StoredFile

        try:
            return StoredFile.objects.values_list("size", flat=True).get(name=name)
        except StoredFile.DoesNotExist:
            raise FileNotFoundError(name) from None

    def url(self, name):
        return f"{settings.MEDIA_URL}{name}"
