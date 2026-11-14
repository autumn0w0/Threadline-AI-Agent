"""
Create the Threadline MongoDB collections (empty) with validation rules and indexes.

Collections:
  - users         : one document per user (profile + preferences)
  - closet_items  : one document per garment, shared by all users, keyed by user_id
  - closet_drafts : AI suggestions awaiting user confirmation (TTL)

Safe to run multiple times: existing collections are kept, their validators
are updated, and indexes are only created if missing.

Usage:
    python pipelines/db_creation.py
"""
import os
import sys

from dotenv import load_dotenv

sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from helper.database.connect_to_mongo import connect_to_mongodb

load_dotenv()

DB_NAME = os.getenv("MONGODB_DATABASE", "threadline_dev")

# Allowed top-level categories (keep in sync with data/taxonomy.py once it exists)
CATEGORIES = ["top", "bottom", "outerwear", "footwear", "dress", "accessory"]


# ---------------------------------------------------------------------------
# Validators ($jsonSchema). "moderate" level = only new/updated docs are checked.
# ---------------------------------------------------------------------------
USERS_VALIDATOR = {
    "$jsonSchema": {
        "bsonType": "object",
        "required": ["_id", "name", "created_at"],
        "properties": {
            "_id": {"bsonType": "string", "description": "user_id"},
            "name": {"bsonType": "string"},
            "email": {"bsonType": ["string", "null"]},
            "preferences": {
                "bsonType": "object",
                "properties": {
                    "favorite_colors": {"bsonType": "array", "items": {"bsonType": "string"}},
                    "disliked_colors": {"bsonType": "array", "items": {"bsonType": "string"}},
                    "styles": {"bsonType": "array", "items": {"bsonType": "string"}},
                    "fit": {"bsonType": ["string", "null"]},
                    "sizes": {"bsonType": "object"},
                    "trend_appetite": {"enum": ["classic", "balanced", "trend_forward", None]},
                    "locale": {"bsonType": ["string", "null"]},
                },
            },
            "created_at": {"bsonType": "date"},
            "updated_at": {"bsonType": ["date", "null"]},
        },
    }
}

CLOSET_ITEMS_VALIDATOR = {
    "$jsonSchema": {
        "bsonType": "object",
        "required": ["_id", "user_id", "category", "type", "image_ref", "created_at"],
        "properties": {
            "_id": {"bsonType": "string", "description": "item_id"},
            "user_id": {"bsonType": "string"},
            "category": {"enum": CATEGORIES},
            "type": {"bsonType": "string"},
            "name": {"bsonType": ["string", "null"]},
            "description": {"bsonType": ["string", "null"]},
            "image_ref": {"bsonType": "string", "description": "path in object storage, not a full URL"},
            "attributes": {
                "bsonType": "object",
                "properties": {
                    "colors": {"bsonType": "array", "items": {"bsonType": "string"}},
                    "material": {"bsonType": ["string", "null"]},
                    "pattern": {"bsonType": ["string", "null"]},
                    "style": {"bsonType": "array", "items": {"bsonType": "string"}},
                    "formality": {"bsonType": ["string", "null"]},
                    "seasons": {"bsonType": "array", "items": {"bsonType": "string"}},
                },
            },
            "confidence": {"bsonType": "object", "description": "field name -> 0..1"},
            "user_edited": {"bsonType": "array", "items": {"bsonType": "string"}},
            "times_worn": {"bsonType": "int", "minimum": 0},
            "last_worn_at": {"bsonType": ["date", "null"]},
            "created_at": {"bsonType": "date"},
            "updated_at": {"bsonType": ["date", "null"]},
        },
    }
}


# ---------------------------------------------------------------------------
# Indexes: (keys, options)
# ---------------------------------------------------------------------------
USERS_INDEXES = [
    (
        [("email", 1)],
        {
            "name": "email_unique",
            "unique": True,
            # only enforce uniqueness when email is actually set
            "partialFilterExpression": {"email": {"$type": "string"}},
        },
    ),
]

CLOSET_ITEMS_INDEXES = [
    ([("user_id", 1), ("category", 1), ("type", 1)], {"name": "user_category_type"}),
    ([("user_id", 1), ("created_at", -1)], {"name": "user_recent"}),
]

# AI suggestions waiting for the user to confirm. Auto-deleted after a day.
CLOSET_DRAFTS_VALIDATOR = {
    "$jsonSchema": {
        "bsonType": "object",
        "required": ["_id", "user_id", "image_ref", "suggestion", "created_at"],
        "properties": {
            "_id": {"bsonType": "string", "description": "item_id"},
            "user_id": {"bsonType": "string"},
            "image_ref": {"bsonType": "string"},
            "suggestion": {"bsonType": "object"},
            "created_at": {"bsonType": "date"},
        },
    }
}

CLOSET_DRAFTS_INDEXES = [
    ([("created_at", 1)], {"name": "draft_ttl", "expireAfterSeconds": int(os.getenv("DRAFT_TTL_SECONDS", 86400))}),
]

COLLECTIONS = {
    "users": (USERS_VALIDATOR, USERS_INDEXES),
    "closet_items": (CLOSET_ITEMS_VALIDATOR, CLOSET_ITEMS_INDEXES),
    "closet_drafts": (CLOSET_DRAFTS_VALIDATOR, CLOSET_DRAFTS_INDEXES),
}


def create_collection(db, name, validator, indexes):
    if name in db.list_collection_names():
        db.command("collMod", name, validator=validator, validationLevel="moderate")
        print(f"• '{name}' already exists - validator updated")
    else:
        db.create_collection(name, validator=validator, validationLevel="moderate")
        print(f"✓ Created collection '{name}'")

    collection = db[name]
    for keys, options in indexes:
        collection.create_index(keys, **options)  # no-op if identical index exists
        print(f"    index '{options['name']}' ready")


def main():
    client = connect_to_mongodb()
    if client is None:
        print("Could not connect to MongoDB.")
        sys.exit(1)

    try:
        client.admin.command("ping")
        db = client[DB_NAME]
        print(f"Database: {DB_NAME}\n")

        for name, (validator, indexes) in COLLECTIONS.items():
            create_collection(db, name, validator, indexes)

        print("\nCollections now in DB:", db.list_collection_names())
    finally:
        client.close()


if __name__ == "__main__":
    main()
