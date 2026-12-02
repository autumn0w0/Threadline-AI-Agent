"""MongoDB client built from the MONGODB_* variables in .env."""
import os

from dotenv import load_dotenv
from pymongo import MongoClient

from helper.logger import get_logger

logger = get_logger(__name__)
load_dotenv()

MONGO_CONNECTION_STRING = (
    f"mongodb://{os.getenv('MONGODB_USERNAME')}:{os.getenv('MONGODB_PASSWORD')}"
    f"@{os.getenv('MONGODB_HOST')}:{os.getenv('MONGODB_PORT')}/?authMechanism={os.getenv('MONGODB_AUTHMECHANISM')}"
)


def connect_to_mongodb() -> MongoClient | None:
    """A MongoClient (it pools connections itself), or None if it could not be created."""
    try:
        client = MongoClient(MONGO_CONNECTION_STRING)
        logger.debug("Connected successfully to MongoDB!")
        return client
    except Exception as e:
        logger.error(f"Failed to connect to MongoDB: {e}")
        return None
