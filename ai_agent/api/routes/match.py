"""
Match an item the user found (PRD 6.3, FR-08).

  1. POST /match/upload-url               -> found_item_id (fnd_...) + presigned S3 PUT URL
  2. app PUTs the photo straight to S3
  3. POST /match/{id}/analyze             -> AI-suggested attributes for the user to confirm
  4. POST /match/{id}/outfits             -> confirmed details + optional message -> outfits from
                                             the user's closet, each built around the found item
  5. POST /outfits/{thread_id}/refine     -> "something more formal", "swap the shoes" on that thread
  POST /match/{id}/save-to-closet         -> the user bought it: copy the photo and create a closet item
  GET / DELETE /match/{id}                -> view or delete the found item and its photo

The found item is not part of the closet. It lives in found_items (30-day TTL)
and in the thread's saved state, so refines keep using it. Its photo is stored
under found/{user}/{id} and expires through an S3 lifecycle rule (setup/s3/), so
photos that were uploaded but never analysed are cleaned up too. Saving to the
closet copies the photo to closet/{user}/{itm_...}, so deleting either one never
touches the other. Product links are not supported yet: they need an approved
product source (FR-09, Phase 5).
"""
from fastapi import APIRouter, Depends, HTTPException, Response, status
from pymongo.database import Database

from ai_agent.agents.tools import compact_found
from ai_agent.api.common import (
    analyze_uploaded_photo, delete_photo_quietly, new_id, now, safe_view_url, upload_url_response,
)
from ai_agent.api.deps import get_current_user_id, get_db, get_outfit_graph
from ai_agent.api.routes.closet import edited_fields, item_to_out, new_item_id
from ai_agent.api.routes.outfits import new_thread_id, run_turn
from data.collections import FOUND, ITEMS
from data.schemas import (
    ATTRIBUTE_FIELDS, TOP_LEVEL_FIELDS, AnalyzeRequest, ClosetItemOut, FoundItemOut, GarmentSuggestion,
    MatchRequest, RecommendationOut, UploadUrlRequest, UploadUrlResponse,
)
from helper.database import connect_to_s3 as s3
from helper.logger import get_logger
from pipelines.garment_analysis import analyze_garment

logger = get_logger(__name__)
router = APIRouter(prefix="/match", tags=["match"])


def _to_out(doc: dict) -> FoundItemOut:
    return FoundItemOut(
        found_item_id=doc["_id"], image_ref=doc["image_ref"], image_url=safe_view_url(doc["image_ref"]),
        status=doc["status"],
        suggestion=GarmentSuggestion(**doc["suggestion"]) if doc.get("suggestion") else None,
        category=doc.get("category"), type=doc.get("type"), name=doc.get("name"),
        attributes=doc.get("attributes") or {}, saved_item_id=doc.get("saved_item_id"),
        created_at=doc["created_at"],
    )


def _get_owned(db: Database, user_id: str, found_item_id: str) -> dict:
    doc = db[FOUND].find_one({"_id": found_item_id, "user_id": user_id})
    if not doc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Found item not found")
    return doc


@router.post("/upload-url", response_model=UploadUrlResponse)
def create_upload_url(body: UploadUrlRequest, user_id: str = Depends(get_current_user_id)):
    return upload_url_response(new_id("fnd"), s3.build_found_key, user_id, body.content_type)


@router.post("/{found_item_id}/analyze", response_model=FoundItemOut)
def analyze_found_item(
    found_item_id: str,
    body: AnalyzeRequest,
    user_id: str = Depends(get_current_user_id),
    db: Database = Depends(get_db),
):
    if not found_item_id.startswith("fnd_") or not s3.found_ref_belongs_to(body.image_ref, user_id, found_item_id):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "image_ref does not match this user and item")
    existing = db[FOUND].find_one({"_id": found_item_id}, {"user_id": 1, "status": 1})
    if existing and existing["user_id"] != user_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Found item not found")
    if existing and existing["status"] == "confirmed":
        raise HTTPException(status.HTTP_409_CONFLICT, "Already confirmed; upload a new photo to match another item")
    suggestion = analyze_uploaded_photo(body.image_ref, user_id, analyze_garment,
                                        f"Found-item analysis for {found_item_id}")

    doc = {"_id": found_item_id, "user_id": user_id, "image_ref": body.image_ref, "status": "draft",
           "suggestion": suggestion.model_dump(), "created_at": now()}
    db[FOUND].replace_one({"_id": found_item_id}, doc, upsert=True)
    return _to_out(doc)


@router.post("/{found_item_id}/outfits", response_model=RecommendationOut)
def match_outfits(
    found_item_id: str,
    body: MatchRequest,
    user_id: str = Depends(get_current_user_id),
    db: Database = Depends(get_db),
    graph=Depends(get_outfit_graph),
):
    """Confirm the found item's details and get outfits from the closet built around it."""
    doc = _get_owned(db, user_id, found_item_id)
    confirmed = {"status": "confirmed", "category": body.category, "type": body.type, "name": body.name,
                 "attributes": body.attributes.model_dump(), "confirmed_at": now()}
    db[FOUND].update_one({"_id": found_item_id, "user_id": user_id}, {"$set": confirmed})
    found = compact_found({**doc, **confirmed})
    label = body.name or body.type
    message = (body.message or "").strip() or f"What can I wear with this {label}?"
    return run_turn(db, graph, user_id=user_id, thread_id=new_thread_id(), message=message, limit=body.limit,
                    refine=False, raw_input=body.model_dump(), found_item=found, explain=body.explain)


@router.post("/{found_item_id}/save-to-closet", response_model=ClosetItemOut, status_code=status.HTTP_201_CREATED)
def save_found_to_closet(found_item_id: str, user_id: str = Depends(get_current_user_id),
                         db: Database = Depends(get_db)):
    """The user bought the found item: create a closet item from its confirmed details and a copy of its photo."""
    doc = _get_owned(db, user_id, found_item_id)
    if doc["status"] != "confirmed":
        raise HTTPException(status.HTTP_409_CONFLICT, "Confirm the item's details first (POST /match/{id}/outfits)")
    if doc.get("saved_item_id"):
        raise HTTPException(status.HTTP_409_CONFLICT, f"Already saved to your closet as {doc['saved_item_id']}")

    item_id = new_item_id()
    # claim the save first, so two quick taps can't create two closet items
    claimed = db[FOUND].update_one(
        {"_id": found_item_id, "user_id": user_id, "saved_item_id": {"$in": [None]}},
        {"$set": {"saved_item_id": item_id}},
    )
    if not claimed.modified_count:
        raise HTTPException(status.HTTP_409_CONFLICT, "Already saved to your closet")
    try:
        content_type = s3.content_type_for_key(doc["image_ref"])
        new_ref = s3.copy_image(doc["image_ref"], s3.build_image_key(user_id, item_id, content_type))
    except Exception as e:  # the found photo may have expired or been deleted
        db[FOUND].update_one({"_id": found_item_id}, {"$set": {"saved_item_id": None}})
        logger.error(f"Could not copy photo for {found_item_id}: {e}", exc_info=True)
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "The photo is no longer available; add the item from a new photo") from e

    fields = {"category": doc["category"], "type": doc["type"], "name": doc.get("name"), "description": None,
              "attributes": doc.get("attributes") or {}}
    suggestion = doc.get("suggestion")
    item = {
        "_id": item_id, "user_id": user_id, "image_ref": new_ref, **fields,
        "confidence": (suggestion or {}).get("confidence") or {},
        "user_edited": edited_fields(suggestion, fields) if suggestion else TOP_LEVEL_FIELDS + ATTRIBUTE_FIELDS,
        "times_worn": 0, "last_worn_at": None, "source_found_item_id": found_item_id,
        "created_at": now(), "updated_at": None,
    }
    try:
        db[ITEMS].insert_one(item)
    except Exception:
        db[FOUND].update_one({"_id": found_item_id}, {"$set": {"saved_item_id": None}})
        s3.delete_image(new_ref)
        raise
    logger.info(f"Saved found item {found_item_id} to the closet as {item_id} for {user_id}")
    return item_to_out(item)


@router.get("/{found_item_id}", response_model=FoundItemOut)
def get_found_item(found_item_id: str, user_id: str = Depends(get_current_user_id), db: Database = Depends(get_db)):
    return _to_out(_get_owned(db, user_id, found_item_id))


@router.delete("/{found_item_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_found_item(found_item_id: str, user_id: str = Depends(get_current_user_id), db: Database = Depends(get_db)):
    """Deletes the found item and its found/ photo. A closet copy made by save-to-closet is not touched."""
    doc = _get_owned(db, user_id, found_item_id)
    db[FOUND].delete_one({"_id": found_item_id, "user_id": user_id})
    delete_photo_quietly(doc["image_ref"])
    return Response(status_code=status.HTTP_204_NO_CONTENT)
