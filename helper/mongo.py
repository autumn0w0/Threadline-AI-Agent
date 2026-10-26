from functools import lru_cache

from pymongo import MongoClient
from pymongo.database import Database

from helper.settings import settings


@lru_cache
def get_mongo_client() -> MongoClient:
    """Create one lazy Mongo client for reuse across the application."""
    return MongoClient(settings.mongodb_uri)


def get_database() -> Database:
    return get_mongo_client()[settings.mongodb_database]

