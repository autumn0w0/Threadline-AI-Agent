"""
Feedback on a recommendation (FR-07).

  POST /outfits/results/{result_id}/feedback   {outfit_id, action, slot?, item_id?}

Each call stores one event in feedback_events (what the ranking learns from) and
adds a short entry to recommendation_results.feedback. "wear" also bumps
times_worn / last_worn_at on the owned items of that outfit. A "swap" to one of the
user's own items is accepted whether or not we offered it; offered=true/false on the
event says which (null for results stored before swap options were saved). A second "wear" on the
same outfit of the same result within WEAR_DEDUPE_WINDOW (a double tap) is not counted
again: it returns the first event with 200 instead of 201. Only the user who got the
result can send feedback on it; anyone else gets a 404.
"""
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pymongo.database import Database

from ai_agent.api.deps import get_current_user_id, get_db
from ai_agent.api.routes.outfits import RESULTS
from data.schemas import FeedbackOut, FeedbackRequest
from helper.logger import get_logger

logger = get_logger(__name__)
router = APIRouter(prefix="/outfits/results", tags=["feedback"])

EVENTS = "feedback_events"
ITEMS = "closet_items"
WEAR_DEDUPE_WINDOW = timedelta(hours=12)


@router.post("/{result_id}/feedback", response_model=FeedbackOut, status_code=status.HTTP_201_CREATED)
def send_feedback(
    result_id: str,
    body: FeedbackRequest,
    response: Response,
    user_id: str = Depends(get_current_user_id),
    db: Database = Depends(get_db),
):
    result = db[RESULTS].find_one({"_id": result_id, "user_id": user_id})
    if not result:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Result not found")
    outfit = next((o for o in result.get("outfits") or [] if o.get("outfit_id") == body.outfit_id), None)
    if not outfit:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Outfit not found in this result")

    item_ids = list(outfit.get("item_ids") or [])
    slots = outfit.get("slots") or {}
    offered = None   # swap only: was the new piece one of the swaps we showed? None = result predates stored swaps
    if body.action == "swap":
        # the replacement must be the user's own closet item; the slot may be one the outfit was missing
        if not db[ITEMS].find_one({"_id": body.item_id, "user_id": user_id}, {"_id": 1}):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "item_id is not in your closet")
        if body.slot not in slots and body.slot not in (outfit.get("missing_slots") or []):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "slot is not part of this outfit")
        if "swaps" in outfit:
            # a piece the user picked themselves is accepted too; the ranking can weigh it differently
            offered = any(s.get("slot") == body.slot and s.get("item_id") == body.item_id
                          for s in outfit.get("swaps") or [])
    else:
        if body.item_id and body.item_id not in item_ids:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "item_id is not part of this outfit")
        if body.slot and body.slot not in slots:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "slot is not part of this outfit")
        if body.slot and body.item_id and slots.get(body.slot) != body.item_id:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "item_id is not in that slot")

    now = datetime.now(timezone.utc)
    if body.action == "wear":
        earlier = db[EVENTS].find_one(
            {"user_id": user_id, "result_id": result_id, "outfit_id": body.outfit_id, "action": "wear",
             "created_at": {"$gte": now - WEAR_DEDUPE_WINDOW}},
            sort=[("created_at", -1)],
        )
        if earlier:
            response.status_code = status.HTTP_200_OK
            return FeedbackOut(feedback_id=earlier["_id"], result_id=result_id, outfit_id=body.outfit_id,
                               action="wear", slot=earlier.get("slot"), item_id=earlier.get("item_id"),
                               created_at=earlier["created_at"])

    feedback_id = f"fbk_{uuid.uuid4().hex[:20]}"
    db[EVENTS].insert_one({
        "_id": feedback_id, "user_id": user_id, "thread_id": result["thread_id"],
        "request_id": result["request_id"], "result_id": result_id, "outfit_id": body.outfit_id,
        "action": body.action, "slot": body.slot, "item_id": body.item_id, "offered": offered, "item_ids": item_ids,
        "sub_scores": outfit.get("sub_scores") or {}, "score": outfit.get("score"),
        "found_item_id": result.get("found_item_id"), "created_at": now,
    })
    db[RESULTS].update_one({"_id": result_id}, {"$push": {"feedback": {
        "feedback_id": feedback_id, "outfit_id": body.outfit_id, "action": body.action,
        "slot": body.slot, "item_id": body.item_id, "created_at": now,
    }}})
    if body.action == "wear":
        # only owned items: a found item is not in the closet, so it is skipped by the user_id filter
        worn = db[ITEMS].update_many({"_id": {"$in": item_ids}, "user_id": user_id},
                                     {"$inc": {"times_worn": 1}, "$set": {"last_worn_at": now}})
        logger.info(f"wear on {result_id}/{body.outfit_id}: {worn.modified_count} items updated")
    return FeedbackOut(feedback_id=feedback_id, result_id=result_id, outfit_id=body.outfit_id,
                       action=body.action, slot=body.slot, item_id=body.item_id, created_at=now)
