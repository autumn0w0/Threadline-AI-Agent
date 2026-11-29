"""
Outfit recommendation endpoints (PRD 6.2, FR-05, FR-06).

  POST /outfits/recommend            new conversation -> thread_id + ranked outfits
  POST /outfits/{thread_id}/refine   "swap the shoes", "more formal" on the same thread
                                     (also continues a match thread from /match, FR-08)

Each call runs the LangGraph flow in ai_agent/agents/outfit_graph.py (one
Langfuse trace per call, session = thread_id) and stores the request and the
result in Mongo for feedback and evals (Phase 4).
"""
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from pymongo.database import Database

from ai_agent.agents.outfit_graph import run_outfit_graph
from ai_agent.api.deps import get_current_user_id, get_db, get_outfit_graph
from data.schemas import (
    OutfitItemOut, OutfitOut, OutfitRequest, RecommendationOut, RecommendRequest, RefineRequest, SwapOption,
)
from helper.database import connect_to_s3 as s3
from helper.logger import get_logger

logger = get_logger(__name__)
router = APIRouter(prefix="/outfits", tags=["outfits"])

REQUESTS = "recommendation_requests"
RESULTS = "recommendation_results"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:20]}"


def new_thread_id() -> str:
    return _new_id("thr")


def check_thread_owner(db: Database, user_id: str, thread_id: str) -> None:
    """Only the user who started a thread can continue it."""
    if not db[REQUESTS].find_one({"thread_id": thread_id, "user_id": user_id}, {"_id": 1}):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversation not found")


def item_out(item: dict, slot: str, urls: dict[str, str | None], owned: bool = True) -> OutfitItemOut:
    ref = item.get("image_ref")
    if ref and ref not in urls:
        try:
            urls[ref] = s3.get_view_url(ref)
        except Exception as e:  # a missing image should not hide the outfit
            logger.warning(f"No view URL for {ref}: {e}")
            urls[ref] = None
    return OutfitItemOut(
        item_id=item["item_id"], slot=slot, category=item.get("category") or "", type=item.get("type") or "",
        name=item.get("name"), colors=(item.get("attributes") or {}).get("colors") or [],
        image_url=urls.get(ref) if ref else None, owned=owned,
    )


def _build_outfits(state: dict) -> list[OutfitOut]:
    by_id = {it["item_id"]: it for it in state.get("candidates") or []}
    explained = {e["outfit_id"]: e for e in state.get("explanations") or []}
    found_id = (state.get("found_item") or {}).get("item_id")
    urls: dict[str, str | None] = {}
    out = []
    for o in state.get("outfits") or []:
        e = explained.get(o["outfit_id"], {})
        lost = [i for i in o["items"].values() if i not in by_id]
        if lost:  # should not happen: the scorer only uses candidates; stored item_ids would drift from it
            logger.warning(f"Outfit {o['outfit_id']} on thread {state.get('thread_id')} has items missing from candidates: {lost}")
        out.append(OutfitOut(
            outfit_id=o["outfit_id"], rank=o["rank"], score=o["score"], sub_scores=o["sub_scores"],
            items=[item_out(by_id[i], slot, urls, owned=i != found_id) for slot, i in o["items"].items() if i in by_id],
            summary=e.get("summary") or "", reasons=e.get("reasons") or [],
            swaps=[SwapOption(slot=s["slot"], item=item_out(by_id[s["item_id"]], s["slot"], urls), score=s["score"])
                   for s in o.get("swaps") or [] if s["item_id"] in by_id],
            missing_slots=o.get("missing_slots") or [],
        ))
    return out


def run_turn(db: Database, graph, *, user_id: str, thread_id: str, message: str, limit: int | None,
             refine: bool, raw_input: dict, found_item: dict | None = None) -> RecommendationOut:
    """One recommend / refine / match turn: run the graph, store request + result, build the response."""
    request_id, result_id = _new_id("req"), _new_id("res")
    try:
        state = run_outfit_graph(graph, db=db, user_id=user_id, thread_id=thread_id, message=message,
                                 limit=limit, refine=refine, found_item=found_item)
    except Exception as e:
        logger.error(f"Outfit graph failed for thread {thread_id}: {e}", exc_info=True)
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Could not build outfits right now, please try again")

    outfits = _build_outfits(state)
    parsed = OutfitRequest(**state.get("request") or {})
    found_id = (state.get("found_item") or {}).get("item_id")
    kind = "refine" if refine else ("match" if found_item else "recommend")
    now = _now()
    db[REQUESTS].insert_one({
        "_id": request_id, "user_id": user_id, "thread_id": thread_id, "turn": state.get("turn", 0),
        "kind": kind, "message": message, "input": raw_input, "found_item_id": found_id,
        "parsed": parsed.model_dump(), "created_at": now,
    })
    db[RESULTS].insert_one({
        "_id": result_id, "request_id": request_id, "user_id": user_id, "thread_id": thread_id,
        "found_item_id": found_id,
        "outfits": [{
            "outfit_id": o.outfit_id, "rank": o.rank, "item_ids": [i.item_id for i in o.items],
            "slots": {i.slot: i.item_id for i in o.items}, "score": o.score, "sub_scores": o.sub_scores,
            "summary": o.summary, "reasons": o.reasons, "missing_slots": o.missing_slots,
            "swaps": [{"slot": s.slot, "item_id": s.item.item_id} for s in o.swaps],
        } for o in outfits],
        "reason_source": state.get("reason_source") or "none", "note": state.get("note"),
        "errors": state.get("errors") or [], "grounding_errors": state.get("grounding_errors") or [],
        "stylist_attempts": state.get("stylist_attempts") or 0, "feedback": [], "created_at": now,
    })
    logger.info(f"{kind}: {len(outfits)} outfits on {thread_id} "
                f"(reasons: {state.get('reason_source')})")
    return RecommendationOut(
        thread_id=thread_id, request_id=request_id, result_id=result_id, request=parsed, outfits=outfits,
        reason_source=state.get("reason_source") or "none", note=state.get("note"), found_item_id=found_id,
    )


@router.post("/recommend", response_model=RecommendationOut)
def recommend(
    body: RecommendRequest,
    user_id: str = Depends(get_current_user_id),
    db: Database = Depends(get_db),
    graph=Depends(get_outfit_graph),
):
    return run_turn(db, graph, user_id=user_id, thread_id=new_thread_id(), message=body.as_text(),
                     limit=body.limit, refine=False, raw_input=body.model_dump())


@router.post("/{thread_id}/refine", response_model=RecommendationOut)
def refine(
    thread_id: str,
    body: RefineRequest,
    user_id: str = Depends(get_current_user_id),
    db: Database = Depends(get_db),
    graph=Depends(get_outfit_graph),
):
    check_thread_owner(db, user_id, thread_id)
    return run_turn(db, graph, user_id=user_id, thread_id=thread_id, message=body.message.strip(),
                     limit=body.limit, refine=True, raw_input=body.model_dump())
