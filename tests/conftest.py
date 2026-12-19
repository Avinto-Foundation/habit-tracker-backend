import pytest
from django.core.cache import cache

IN_MEMORY_CACHE = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
IN_MEMORY_LAYER = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}


@pytest.fixture(autouse=True)
def in_memory_services(settings):
    """Tests never need Redis, even if .env sets REDIS_URL: the cache and the live
    updates layer stay in memory (and start empty for every test)."""
    settings.CACHES = IN_MEMORY_CACHE
    settings.CHANNEL_LAYERS = IN_MEMORY_LAYER
    # Never send real pushes from tests (even if .env has VAPID keys); tests that
    # need push set their own keys and mock the sending.
    settings.VAPID_PUBLIC_KEY = ""
    settings.VAPID_PRIVATE_KEY = ""
    settings.PUSH_IN_BACKGROUND = False
    # Payments start in eSewa sandbox mode (even if .env says ESEWA_MODE=local for
    # trying things by hand); tests for the local test page switch to it themselves.
    settings.ESEWA_MODE = "sandbox"


@pytest.fixture(autouse=True)
def clear_cache(in_memory_services):
    """Reset rate limits (stored in the cache) between tests, so one test's
    requests never count against the next test."""
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def no_badges(monkeypatch):
    """Earn no badges (so no `badge_earned` notifications). For tests about other
    notifications, where a badge notification would be an extra one in the way.
    Badges themselves are tested in test_badges_api.py."""
    from badges import services

    monkeypatch.setattr(services, "award", lambda *args, **kwargs: None)
