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


@pytest.fixture(autouse=True)
def clear_cache(in_memory_services):
    """Reset rate limits (stored in the cache) between tests, so one test's
    requests never count against the next test."""
    cache.clear()
    yield
    cache.clear()
