"""
One chat entry point (Phase 3). The router agent (ai_agent/agents/router.py)
decides which flow answers, so the app can send every message to one place.

  POST /chat  {message, thread_id?, found_item_id?}

  recommend     -> new outfit thread (same as POST /outfits/recommend)
  refine        -> continues thread_id (same as POST /outfits/{thread_id}/refine)
  match         -> outfits built around a confirmed found item (same as POST /match/{id}/outfits)
  closet_query  -> closet search; the answer text is built from the results, not by an LLM
  other         -> what the assistant can do

The specific endpoints stay; /chat only chooses between them.
"""
from fastapi import APIRouter, Depends, HTTPException, status
from pymongo.database import Database

from ai_agent.agents import tools
from ai_agent.agents.router import HELP_TEXT, RouteDecision, route
from ai_agent.api.deps import get_current_user_id, get_db, get_outfit_graph
from ai_agent.api.routes.match import FOUND, compact_found
from ai_agent.api.routes.outfits import item_out, check_thread_owner, new_thread_id, run_turn
from data.schemas import ChatRequest, ChatResponse, ClosetAnswer, RecommendationOut
from helper.logger import get_logger
from helper.observability import trace_config

logger = get_logger(__name__)
router = APIRouter(prefix="/chat", tags=["chat"])

CLOSET_ANSWER_ITEMS = 12


def _recommendation_text(rec: RecommendationOut) -> str:
    lines = [f"{o.rank}. {o.summary}" for o in rec.outfits if o.summary]
    if rec.note:
        lines.append(rec.note)
    return "\n".join(lines) or "I couldn't build an outfit for this request."


def _describe_filters(d: RouteDecision) -> str:
    words = [w for w in [d.formality, d.season, d.color] if w]
    noun = {"top": "tops", "bottom": "bottoms", "outerwear": "outerwear pieces", "footwear": "pairs of shoes",
            "dress": "dresses", "accessory": "accessories"}.get(d.category or "", "items")
    return " ".join([*words, noun])


def closet_answer(db: Database, user_id: str, decision: RouteDecision) -> ClosetAnswer:
    filters = decision.filters()
    items = tools.search_closet(db, user_id, filters)
    what = _describe_filters(decision)
    if not items:
        text = f"You don't have any {what} in your closet yet." if what != "items" else "Your closet is empty."
    else:
        text = f"You have {len(items)} {what}" + (" in your closet." if what == "items" else ".")
    urls: dict[str, str | None] = {}
    shown = [item_out(it, tools.slot_of(it) or it.get("category") or "", urls) for it in items[:CLOSET_ANSWER_ITEMS]]
    return ClosetAnswer(text=text, total=len(items), items=shown)


@router.post("", response_model=ChatResponse)
def chat(
    body: ChatRequest,
    user_id: str = Depends(get_current_user_id),
    db: Database = Depends(get_db),
    graph=Depends(get_outfit_graph),
):
    message = body.message.strip()
    if body.thread_id:
        check_thread_owner(db, user_id, body.thread_id)
    found_doc = None
    if body.found_item_id:
        found_doc = db[FOUND].find_one({"_id": body.found_item_id, "user_id": user_id, "status": "confirmed"})
        if not found_doc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Confirm the found item's details first (POST /match/{id}/outfits)")

    config = trace_config("chat_route", user_id=user_id, session_id=body.thread_id, tags=["router"])
    decision, source = route(message, has_thread=bool(body.thread_id), has_found_item=found_doc is not None,
                             config=config)
    logger.info(f"chat routed to {decision.intent} ({source})")
    raw = body.model_dump()

    if decision.intent == "closet_query":
        answer = closet_answer(db, user_id, decision)
        return ChatResponse(intent="closet_query", route_source=source, text=answer.text, closet=answer)
    if decision.intent == "other":
        return ChatResponse(intent="other", route_source=source, text=HELP_TEXT)

    if decision.intent == "refine":
        rec = run_turn(db, graph, user_id=user_id, thread_id=body.thread_id, message=message, limit=body.limit,
                       refine=True, raw_input=raw)
    else:  # recommend or match: a new thread
        found = compact_found(found_doc) if decision.intent == "match" else None
        rec = run_turn(db, graph, user_id=user_id, thread_id=new_thread_id(), message=message, limit=body.limit,
                       refine=False, raw_input=raw, found_item=found)
    return ChatResponse(intent=decision.intent, route_source=source, text=_recommendation_text(rec), recommendation=rec)
