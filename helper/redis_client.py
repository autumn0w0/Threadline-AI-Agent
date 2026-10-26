from functools import lru_cache

from redis import Redis

from helper.settings import settings


@lru_cache
def get_redis_client() -> Redis:
    """Create one Redis client for reuse across the application."""
    return Redis.from_url(settings.redis_url, decode_responses=True)

