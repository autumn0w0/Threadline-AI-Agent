import os
import sys
import redis

sys.path.append("..")
from helper.logger import get_logger

logger = get_logger()

# Global Redis client instance
_redis_client = None


def connect_to_redis():
    """
    Create and return a Redis connection
    """
    global _redis_client
    
    try:
        _redis_client = redis.Redis(
            host=os.getenv("REDIS_HOST"),
            port=int(os.getenv("REDIS_PORT")),
            password=os.getenv("REDIS_PASSWORD"),
            db=int(os.getenv("REDIS_DB", 0)),
            decode_responses=True,
            socket_connect_timeout=5,
        )

        # Verify connection
        _redis_client.ping()
        logger.info("Redis connection established")

        return _redis_client

    except Exception as e:
        logger.error(f"Failed to connect to Redis: {e}")
        raise


def get_redis_client():
    """
    Get the global Redis client instance
    """
    if _redis_client is None:
        raise Exception("Redis client not initialized. Call connect_to_redis() first.")
    return _redis_client


def close_redis_connection():
    """
    Close Redis connection
    """
    global _redis_client
    
    if _redis_client:
        _redis_client.close()
        _redis_client = None
        logger.info("Redis connection closed")