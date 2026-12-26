from django.db import models


class StoredFile(models.Model):
    """One uploaded file, e.g. "avatars/4/3f2b9c.webp" and its bytes."""

    name = models.CharField(max_length=255, unique=True, help_text="Its path, as in /media/<name>.")
    content = models.BinaryField()
    size = models.PositiveIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return self.name
