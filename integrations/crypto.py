"""Keeps GitHub access tokens encrypted in the database.

If someone ever got a copy of the database (a backup, a leaked dump), the tokens in
it would be useless without the server's SECRET_KEY. The key is made from
SECRET_KEY, so nothing new needs setting up. If SECRET_KEY changes, old tokens
can't be read any more: those people simply connect GitHub again.
"""

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings


def _fernet() -> Fernet:
    digest = hashlib.sha256(f"github-token:{settings.SECRET_KEY}".encode()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt(text: str) -> str:
    return _fernet().encrypt(text.encode()).decode()


def decrypt(value: str) -> str | None:
    """The original text, or None if it can't be read (e.g. SECRET_KEY changed)."""
    try:
        return _fernet().decrypt(value.encode()).decode()
    except (InvalidToken, ValueError):
        return None
