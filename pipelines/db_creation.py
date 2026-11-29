"""
Create the Threadline MongoDB collections (empty) with validation rules and indexes.

Collections:
  - users         : one document per user (profile + preferences)
  - closet_items  : one document per garment, shared by all users, keyed by user_id
  - closet_drafts : AI suggestions awaiting user confirmation (TTL)
  - recommendation_requests / recommendation_results : outfit requests and the outfits returned
  - found_items   : items the user is considering, matched against the closet (FR-08, TTL)
  - feedback_events : one document per feedback action on an outfit (FR-07)

LangGraph conversation state (outfit_checkpoints, outfit_checkpoint_writes) is
created by the MongoDB checkpointer itself.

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
                "description": "PRD 10 user preferences; every field optional (GET/PUT /me/preferences)",
                "properties": {
                    "preferred_colors": {"bsonType": "array", "items": {"bsonType": "string"}},
                    "avoid_colors": {"bsonType": "array", "items": {"bsonType": "string"}},
                    "preferred_styles": {"bsonType": "array", "items": {"bsonType": "string"}},
                    "avoid_styles": {"bsonType": "array", "items": {"bsonType": "string"}},
                    "comfort": {"enum": ["low", "medium", "high", None]},
                    "modesty": {"enum": ["low", "medium", "high", None]},
                    "trend_appetite": {"enum": ["classic", "balanced", "trend_forward", None]},
                    "locale": {"bsonType": ["string", "null"]},
                },
            },
            "preferences_updated_at": {"bsonType": ["date", "null"]},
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
            "source_found_item_id": {"bsonType": ["string", "null"], "description": "set when saved from /match"},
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

# One document per recommend / refine call (PRD 10 "Recommendation request")
RECOMMENDATION_REQUESTS_VALIDATOR = {
    "$jsonSchema": {
        "bsonType": "object",
        "required": ["_id", "user_id", "thread_id", "turn", "kind", "message", "parsed", "created_at"],
        "properties": {
            "_id": {"bsonType": "string", "description": "request_id"},
            "user_id": {"bsonType": "string"},
            "thread_id": {"bsonType": "string", "description": "LangGraph thread / conversation"},
            "turn": {"bsonType": "int", "minimum": 0},
            "kind": {"enum": ["recommend", "refine", "match"]},
            "message": {"bsonType": "string"},
            "input": {"bsonType": "object"},
            "parsed": {"bsonType": "object", "description": "OutfitRequest after parse_request"},
            "created_at": {"bsonType": "date"},
        },
    }
}

RECOMMENDATION_REQUESTS_INDEXES = [
    ([("thread_id", 1), ("turn", 1)], {"name": "thread_turn"}),
    ([("user_id", 1), ("created_at", -1)], {"name": "user_recent"}),
]

# The outfits returned for a request; feedback is added in Phase 4 (PRD 10 "Recommendation result")
RECOMMENDATION_RESULTS_VALIDATOR = {
    "$jsonSchema": {
        "bsonType": "object",
        "required": ["_id", "request_id", "user_id", "thread_id", "outfits", "reason_source", "created_at"],
        "properties": {
            "_id": {"bsonType": "string", "description": "result_id"},
            "request_id": {"bsonType": "string"},
            "user_id": {"bsonType": "string"},
            "thread_id": {"bsonType": "string"},
            "outfits": {
                "bsonType": "array",
                "items": {
                    "bsonType": "object",
                    "required": ["outfit_id", "rank", "item_ids", "score"],
                    "properties": {
                        "outfit_id": {"bsonType": "string"},
                        "rank": {"bsonType": "int"},
                        "item_ids": {"bsonType": "array", "items": {"bsonType": "string"}},
                        "slots": {"bsonType": "object"},
                        "score": {"bsonType": "double"},
                        "sub_scores": {"bsonType": "object"},
                        "summary": {"bsonType": "string"},
                        "reasons": {"bsonType": "array", "items": {"bsonType": "string"}},
                        "missing_slots": {"bsonType": "array", "items": {"bsonType": "string"}},
                    },
                },
            },
            "reason_source": {"enum": ["llm", "template", "none"]},
            "parse_source": {"enum": ["llm", "keywords", "structured", None]},
            "explain": {"bsonType": "bool"},
            "note": {"bsonType": ["string", "null"]},
            "feedback": {"bsonType": "array"},
            "created_at": {"bsonType": "date"},
        },
    }
}

RECOMMENDATION_RESULTS_INDEXES = [
    ([("request_id", 1)], {"name": "request_unique", "unique": True}),
    ([("thread_id", 1), ("created_at", -1)], {"name": "thread_recent"}),
    ([("user_id", 1), ("created_at", -1)], {"name": "user_recent"}),
]

# Items the user found and wants to match against their closet (FR-08). Not part of the
# closet; auto-deleted after 30 days (privacy: we don't keep photos the user didn't save).
FOUND_ITEMS_VALIDATOR = {
    "$jsonSchema": {
        "bsonType": "object",
        "required": ["_id", "user_id", "image_ref", "status", "created_at"],
        "properties": {
            "_id": {"bsonType": "string", "description": "found_item_id (fnd_...)"},
            "user_id": {"bsonType": "string"},
            "image_ref": {"bsonType": "string"},
            "status": {"enum": ["draft", "confirmed"]},
            "suggestion": {"bsonType": ["object", "null"]},
            "category": {"enum": [*CATEGORIES, None]},
            "attributes": {"bsonType": ["object", "null"]},
            "saved_item_id": {"bsonType": ["string", "null"], "description": "closet item made by save-to-closet"},
            "created_at": {"bsonType": "date"},
        },
    }
}

FOUND_ITEMS_INDEXES = [
    ([("user_id", 1), ("created_at", -1)], {"name": "user_recent"}),
    ([("created_at", 1)], {"name": "found_ttl", "expireAfterSeconds": int(os.getenv("FOUND_ITEM_TTL_SECONDS", 30 * 86400))}),
]

# One document per feedback action on an outfit (FR-07). The ranking learns from these.
FEEDBACK_EVENTS_VALIDATOR = {
    "$jsonSchema": {
        "bsonType": "object",
        "required": ["_id", "user_id", "thread_id", "request_id", "result_id", "outfit_id", "action",
                     "item_ids", "created_at"],
        "properties": {
            "_id": {"bsonType": "string", "description": "feedback_id (fbk_...)"},
            "user_id": {"bsonType": "string"},
            "thread_id": {"bsonType": "string"},
            "request_id": {"bsonType": "string"},
            "result_id": {"bsonType": "string"},
            "outfit_id": {"bsonType": "string"},
            "action": {"enum": ["like", "dislike", "save", "wear", "skip", "swap"]},
            "slot": {"bsonType": ["string", "null"]},
            "item_id": {"bsonType": ["string", "null"]},
            "offered": {"bsonType": ["bool", "null"], "description": "swap: was item_id one of the offered swaps"},
            "item_ids": {"bsonType": "array", "items": {"bsonType": "string"}},
            "sub_scores": {"bsonType": "object"},
            "score": {"bsonType": ["double", "null"]},
            "found_item_id": {"bsonType": ["string", "null"]},
            "created_at": {"bsonType": "date"},
        },
    }
}

FEEDBACK_EVENTS_INDEXES = [
    ([("user_id", 1), ("created_at", -1)], {"name": "user_recent"}),
    ([("result_id", 1)], {"name": "by_result"}),
]

COLLECTIONS = {
    "users": (USERS_VALIDATOR, USERS_INDEXES),
    "closet_items": (CLOSET_ITEMS_VALIDATOR, CLOSET_ITEMS_INDEXES),
    "closet_drafts": (CLOSET_DRAFTS_VALIDATOR, CLOSET_DRAFTS_INDEXES),
    "recommendation_requests": (RECOMMENDATION_REQUESTS_VALIDATOR, RECOMMENDATION_REQUESTS_INDEXES),
    "recommendation_results": (RECOMMENDATION_RESULTS_VALIDATOR, RECOMMENDATION_RESULTS_INDEXES),
    "found_items": (FOUND_ITEMS_VALIDATOR, FOUND_ITEMS_INDEXES),
    "feedback_events": (FEEDBACK_EVENTS_VALIDATOR, FEEDBACK_EVENTS_INDEXES),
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
