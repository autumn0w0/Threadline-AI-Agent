"""
Digital closet endpoints (PRD 6.1, FR-01..FR-04).

Add-a-garment flow:
  1. POST /closet/items/upload-url      -> item_id + presigned S3 PUT URL
  2. app PUTs the photo straight to S3
  3. POST /closet/items/{id}/analyze    -> AI-suggested attributes (saved as a draft); a photo that is
                                           not a real garment (drawing, document...) is deleted -> 422
  4. user reviews / edits in the app
  5. POST /closet/items                 -> confirmed item saved to closet_items
"""
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pymongo.database import Database
from pymongo.errors import DuplicateKeyError

from ai_agent.api.common import analyze_uploaded_photo, delete_photo_quietly, new_id, now, upload_url_response
from ai_agent.api.deps import get_current_user_id, get_db
from data.collections import DRAFTS, ITEMS
from data.schemas import (
    ATTRIBUTE_FIELDS, TOP_LEVEL_FIELDS, AnalyzeRequest, AnalyzeResponse, ClosetItemCreate,
    ClosetItemList, ClosetItemOut, ClosetItemUpdate, GarmentSuggestion, UploadUrlRequest,
    UploadUrlResponse,
)
from data.taxonomy import Category, normalize_color, normalize_formality, normalize_seasons
from helper.database import connect_to_s3 as s3
from helper.logger import get_logger
from pipelines.garment_analysis import analyze_garment

logger = get_logger(__name__)
router = APIRouter(prefix="/closet", tags=["closet"])



def new_item_id() -> str:
    return new_id("itm")


def _check_image_ref(image_ref: str, user_id: str, item_id: str) -> None:
    if not s3.image_ref_belongs_to(image_ref, user_id, item_id):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "image_ref does not match this user and item")


def item_to_out(doc: dict) -> ClosetItemOut:
    return ClosetItemOut(**{**doc, "item_id": doc["_id"], "image_url": s3.get_view_url(doc["image_ref"])})


def _get_owned_item(db: Database, user_id: str, item_id: str) -> dict:
    doc = db[ITEMS].find_one({"_id": item_id, "user_id": user_id})
    if not doc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Item not found")
    return doc


def edited_fields(before: dict, after: dict) -> list[str]:
    """Field names whose value differs between two item-shaped dicts."""
    changed = [f for f in TOP_LEVEL_FIELDS if before.get(f) != after.get(f)]
    b_attr, a_attr = before.get("attributes") or {}, after.get("attributes") or {}
    changed += [f for f in ATTRIBUTE_FIELDS if b_attr.get(f) != a_attr.get(f)]
    return changed


# ---------------------------------------------------------------------------
# 1. Upload URL
# ---------------------------------------------------------------------------
@router.post("/items/upload-url", response_model=UploadUrlResponse)
def create_upload_url(body: UploadUrlRequest, user_id: str = Depends(get_current_user_id)):
    return upload_url_response(new_item_id(), s3.build_image_key, user_id, body.content_type)


# ---------------------------------------------------------------------------
# 3. Analyze the uploaded photo
# ---------------------------------------------------------------------------
@router.post("/items/{item_id}/analyze", response_model=AnalyzeResponse)
def analyze_item(
    item_id: str,
    body: AnalyzeRequest,
    user_id: str = Depends(get_current_user_id),
    db: Database = Depends(get_db),
):
    _check_image_ref(body.image_ref, user_id, item_id)
    if db[ITEMS].find_one({"_id": item_id}, {"_id": 1}):
        raise HTTPException(status.HTTP_409_CONFLICT, "Item already saved; edit it instead")
    def remember_rejection(rejected: GarmentSuggestion) -> None:
        # kept as a draft so this item_id can't be saved by hand afterwards (create_item -> 409)
        db[DRAFTS].replace_one(
            {"_id": item_id},
            {"_id": item_id, "user_id": user_id, "image_ref": body.image_ref,
             "suggestion": rejected.model_dump(), "created_at": now()},
            upsert=True,
        )

    suggestion = analyze_uploaded_photo(body.image_ref, user_id, analyze_garment, f"Garment analysis for {item_id}",
                                        on_reject=remember_rejection)
    db[DRAFTS].replace_one(
        {"_id": item_id},
        {"_id": item_id, "user_id": user_id, "image_ref": body.image_ref,
         "suggestion": suggestion.model_dump(), "created_at": now()},
        upsert=True,
    )
    return AnalyzeResponse(item_id=item_id, image_ref=body.image_ref, suggestion=suggestion)


# ---------------------------------------------------------------------------
# 5. Save the confirmed item
# ---------------------------------------------------------------------------
@router.post("/items", response_model=ClosetItemOut, status_code=status.HTTP_201_CREATED)
def create_item(
    body: ClosetItemCreate,
    user_id: str = Depends(get_current_user_id),
    db: Database = Depends(get_db),
):
    _check_image_ref(body.image_ref, user_id, body.item_id)
    draft = db[DRAFTS].find_one({"_id": body.item_id, "user_id": user_id})
    if draft and not draft["suggestion"].get("is_garment", True):
        raise HTTPException(status.HTTP_409_CONFLICT, "This photo was rejected as not clothing; upload a new photo")
    if not s3.image_exists(body.image_ref):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Image not uploaded yet")

    fields = body.model_dump(exclude={"item_id", "image_ref"})
    if draft:
        suggestion = GarmentSuggestion(**draft["suggestion"])
        confidence = suggestion.confidence
        user_edited = edited_fields(suggestion.model_dump(), fields)
    else:
        # Saved without running analysis: everything was entered by hand
        confidence = {}
        user_edited = TOP_LEVEL_FIELDS + ATTRIBUTE_FIELDS

    doc = {
        "_id": body.item_id,
        "user_id": user_id,
        "image_ref": body.image_ref,
        **fields,
        "confidence": confidence,
        "user_edited": user_edited,
        "times_worn": 0,
        "last_worn_at": None,
        "created_at": now(),
        "updated_at": None,
    }
    try:
        db[ITEMS].insert_one(doc)
    except DuplicateKeyError as e:
        raise HTTPException(status.HTTP_409_CONFLICT, "Item already saved") from e
    db[DRAFTS].delete_one({"_id": body.item_id})
    logger.info(f"Saved closet item {body.item_id} for {user_id}")
    return item_to_out(doc)


# ---------------------------------------------------------------------------
# Browse / filter (FR-04)
# ---------------------------------------------------------------------------
@router.get("/items", response_model=ClosetItemList)
def list_items(
    category: Category | None = None,
    type: str | None = None,
    color: str | None = None,
    season: str | None = None,
    style: str | None = None,
    formality: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    skip: int = Query(default=0, ge=0),
    user_id: str = Depends(get_current_user_id),
    db: Database = Depends(get_db),
):
    query: dict = {"user_id": user_id}
    if category:
        query["category"] = category
    if type:
        query["type"] = type.strip().lower()
    if color:
        query["attributes.colors"] = normalize_color(color) or color.strip().lower()
    if season:
        seasons = normalize_seasons([season])
        query["attributes.seasons"] = {"$in": seasons} if seasons else season.strip().lower()
    if style:
        query["attributes.style"] = style.strip().lower()
    if formality:
        query["attributes.formality"] = normalize_formality(formality) or formality.strip().lower()

    total = db[ITEMS].count_documents(query)
    docs = db[ITEMS].find(query).sort("created_at", -1).skip(skip).limit(limit)
    return ClosetItemList(items=[item_to_out(d) for d in docs], total=total)


@router.get("/items/{item_id}", response_model=ClosetItemOut)
def get_item(item_id: str, user_id: str = Depends(get_current_user_id), db: Database = Depends(get_db)):
    return item_to_out(_get_owned_item(db, user_id, item_id))


# ---------------------------------------------------------------------------
# Edit / delete (FR-03)
# ---------------------------------------------------------------------------
@router.patch("/items/{item_id}", response_model=ClosetItemOut)
def update_item(
    item_id: str,
    body: ClosetItemUpdate,
    user_id: str = Depends(get_current_user_id),
    db: Database = Depends(get_db),
):
    doc = _get_owned_item(db, user_id, item_id)
    changes = body.model_dump(exclude_unset=True)
    for required in ("category", "type", "attributes"):
        if required in changes and changes[required] is None:
            raise HTTPException(422, f"{required} cannot be empty")
    if "attributes" in changes:
        # Only the attribute keys the client actually sent are replaced
        sent = body.attributes.model_dump(exclude_unset=True)
        changes["attributes"] = {**(doc.get("attributes") or {}), **{k: getattr(body.attributes, k) for k in sent}}
    if not changes:
        return item_to_out(doc)

    updated = {**doc, **changes}
    newly_edited = edited_fields(doc, updated)
    if not newly_edited:
        return item_to_out(doc)
    user_edited = list(dict.fromkeys((doc.get("user_edited") or []) + newly_edited))

    db[ITEMS].update_one(
        {"_id": item_id, "user_id": user_id},
        {"$set": {**changes, "user_edited": user_edited, "updated_at": now()}},
    )
    return item_to_out(_get_owned_item(db, user_id, item_id))


@router.delete("/items/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_item(item_id: str, user_id: str = Depends(get_current_user_id), db: Database = Depends(get_db)):
    doc = _get_owned_item(db, user_id, item_id)
    delete_photo_quietly(doc["image_ref"])
    db[ITEMS].delete_one({"_id": item_id, "user_id": user_id})
    return Response(status_code=status.HTTP_204_NO_CONTENT)
