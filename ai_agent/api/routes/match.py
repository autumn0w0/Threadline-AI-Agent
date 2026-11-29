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
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pymongo.database import Database

from ai_agent.api.deps import get_current_user_id, get_db, get_outfit_graph
from ai_agent.api.routes.closet import ITEMS, _edited_fields, _new_item_id, _to_out as closet_item_out
from ai_agent.api.routes.outfits import new_thread_id, run_turn
from data.schemas import (
    ATTRIBUTE_FIELDS, TOP_LEVEL_FIELDS, AnalyzeRequest, ClosetItemOut, FoundItemOut, GarmentSuggestion,
    MatchRequest, RecommendationOut,
    UploadUrlRequest, UploadUrlResponse,
)
from helper.database import connect_to_s3 as s3
from helper.logger import get_logger
from helper.settings import settings
from pipelines.garment_analysis import analyze_garment

logger = get_logger(__name__)
router = APIRouter(prefix="/match", tags=["match"])

FOUND = "found_items"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _to_out(doc: dict) -> FoundItemOut:
    try:
        url = s3.get_view_url(doc["image_ref"])
    except Exception as e:  # the record is still useful without its picture
        logger.warning(f"No view URL for {doc['image_ref']}: {e}")
        url = None
    return FoundItemOut(
        found_item_id=doc["_id"], image_ref=doc["image_ref"], image_url=url, status=doc["status"],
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


def compact_found(doc: dict) -> dict:
    """The found item in the same shape as a closet candidate (see agents/tools.compact)."""
    return {
        "item_id": doc["_id"], "category": doc["category"], "type": doc["type"], "name": doc.get("name"),
        "image_ref": doc["image_ref"], "attributes": doc.get("attributes") or {}, "times_worn": 0,
    }


@router.post("/upload-url", response_model=UploadUrlResponse)
def create_upload_url(body: UploadUrlRequest, user_id: str = Depends(get_current_user_id)):
    found_item_id = f"fnd_{uuid.uuid4().hex[:20]}"
    try:
        key = s3.build_found_key(user_id, found_item_id, body.content_type)
    except ValueError as e:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, str(e))
    return UploadUrlResponse(
        item_id=found_item_id, image_ref=key, upload_url=s3.get_upload_url(key, body.content_type),
        expires_in=s3.UPLOAD_URL_EXPIRES, required_headers={"Content-Type": body.content_type},
    )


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
    if not s3.image_exists(body.image_ref):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Image not uploaded yet")
    if s3.image_size(body.image_ref) > settings.max_image_bytes:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "Image is too large")

    image = s3.download_image(body.image_ref)
    try:
        suggestion = analyze_garment(image, s3.content_type_for_key(body.image_ref), user_id=user_id)
    except Exception as e:
        logger.error(f"Found-item analysis failed for {found_item_id}: {e}", exc_info=True)
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Could not analyse the image, please try again")
    if not suggestion.is_garment:
        raise HTTPException(422, "This photo doesn't look like a clothing item")

    doc = {"_id": found_item_id, "user_id": user_id, "image_ref": body.image_ref, "status": "draft",
           "suggestion": suggestion.model_dump(), "created_at": _now()}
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
                 "attributes": body.attributes.model_dump(), "confirmed_at": _now()}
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

    item_id = _new_item_id()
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
        raise HTTPException(status.HTTP_409_CONFLICT, "The photo is no longer available; add the item from a new photo")

    fields = {"category": doc["category"], "type": doc["type"], "name": doc.get("name"), "description": None,
              "attributes": doc.get("attributes") or {}}
    suggestion = doc.get("suggestion")
    item = {
        "_id": item_id, "user_id": user_id, "image_ref": new_ref, **fields,
        "confidence": (suggestion or {}).get("confidence") or {},
        "user_edited": _edited_fields(suggestion, fields) if suggestion else TOP_LEVEL_FIELDS + ATTRIBUTE_FIELDS,
        "times_worn": 0, "last_worn_at": None, "source_found_item_id": found_item_id,
        "created_at": _now(), "updated_at": None,
    }
    try:
        db[ITEMS].insert_one(item)
    except Exception:
        db[FOUND].update_one({"_id": found_item_id}, {"$set": {"saved_item_id": None}})
        s3.delete_image(new_ref)
        raise
    logger.info(f"Saved found item {found_item_id} to the closet as {item_id} for {user_id}")
    return closet_item_out(item)


@router.get("/{found_item_id}", response_model=FoundItemOut)
def get_found_item(found_item_id: str, user_id: str = Depends(get_current_user_id), db: Database = Depends(get_db)):
    return _to_out(_get_owned(db, user_id, found_item_id))


@router.delete("/{found_item_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_found_item(found_item_id: str, user_id: str = Depends(get_current_user_id), db: Database = Depends(get_db)):
    """Deletes the found item and its found/ photo. A closet copy made by save-to-closet is not touched."""
    doc = _get_owned(db, user_id, found_item_id)
    db[FOUND].delete_one({"_id": found_item_id, "user_id": user_id})
    try:
        s3.delete_image(doc["image_ref"])
    except Exception as e:
        logger.warning(f"Could not delete image {doc['image_ref']}: {e}")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
