"""Shared FastAPI dependencies."""
import re

from fastapi import Header, HTTPException, status
from pymongo.database import Database

from helper.database.connect_to_mongo import connect_to_mongodb
from helper.settings import settings

_mongo_client = None
_outfit_graph = None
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


CHECKPOINTS = "outfit_checkpoints"
CHECKPOINT_WRITES = "outfit_checkpoint_writes"


def get_outfit_graph():
    """The compiled outfit graph, with conversation state saved in MongoDB (built once)."""
    global _outfit_graph
    if _outfit_graph is None:
        from langgraph.checkpoint.mongodb import MongoDBSaver

        from ai_agent.agents.outfit_graph import build_outfit_graph

        client = get_db().client
        saver = MongoDBSaver(client, db_name=settings.mongodb_database,
                             checkpoint_collection_name=CHECKPOINTS, writes_collection_name=CHECKPOINT_WRITES)
        _outfit_graph = build_outfit_graph(checkpointer=saver)
    return _outfit_graph
