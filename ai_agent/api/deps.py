"""Shared FastAPI dependencies."""
import re

from fastapi import Header, HTTPException, status
from pymongo.database import Database

from helper.database.connect_to_mongo import connect_to_mongodb
from helper.settings import settings

_mongo_client = None
_USER_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def get_db() -> Database:
    """One MongoClient for the whole process (it pools connections itself)."""
    global _mongo_client
    if _mongo_client is None:
        _mongo_client = connect_to_mongodb()
        if _mongo_client is None:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Database unavailable")
    return _mongo_client[settings.mongodb_database]


def get_current_user_id(x_user_id: str = Header(..., description="Temporary until auth is added")) -> str:
    """
    TEMPORARY: the caller says who they are via the X-User-Id header.
    Replace with real auth (e.g. verify a JWT) before this is exposed publicly.
    """
    if not _USER_ID.match(x_user_id):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid X-User-Id")
    return x_user_id
