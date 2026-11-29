"""
Outfit recommendation graph (FR-05, FR-06).

    parse_request -> fetch_closet -> score -> stylist -> grounding_check -> END
                          |             |        ^              |
                          +-> END       +-> END  +--- retry ----+   (once; then template reasons)

- parse_request   LLM: free text (+ previous turn) -> OutfitRequest
- fetch_closet    the user's own items from Mongo (+ the found item on a match, FR-08)
- score           pipelines/outfit_scoring.py, no LLM: top N + swaps
- stylist         LLM: a short reason per outfit, citing item IDs only
- grounding_check every ID must be a real item the user owns and belong to that
                  outfit; no body-related language. One retry, then template reasons.

The scoring decides the outfits; the LLM only reads the request and explains.

LLM on demand (docs/recommendation_engine.md, step 1):
- parse_request skips the LLM when the app sends a structured request (chips, no free text).
- explain=False (the API default) goes score -> grounding_check with template reasons: no stylist
  call. The stylist runs when the user asks "why?" (explain=True, or explain_outfits() later).

    graph = build_outfit_graph(checkpointer)
    state = run_outfit_graph(graph, db=db, user_id="u1", thread_id="thr_..", message="dinner, smart casual")
"""
import json
import re
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.runnables import RunnableConfig, RunnableLambda
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field

from ai_agent.agents import tools
from ai_agent.agents.state import OutfitState
from data.schemas import OutfitRequest
from pipelines.outfit_scoring import SLOT_NOUNS
from pipelines.personalization import build_profile
from data.taxonomy import COLORS, FORMALITY, FORMALITY_ALIASES, SEASONS, SEASON_ALIASES
from helper.llm.models import get_llm
from helper.llm.prompts import load_prompt
from helper.logger import get_logger
from helper.observability import trace_config

logger = get_logger(__name__)

PARSE_PROMPT = "outfits/parse_request.jinja"
STYLIST_PROMPT = "outfits/stylist.jinja"
MAX_STYLIST_ATTEMPTS = 2   # first try + one retry

ITEM_ID_PATTERN = re.compile(r"\b(?:itm|fnd)_[A-Za-z0-9_-]+", re.IGNORECASE)   # closet items and found items
# Garment-only language (PRD 11): no comments on the wearer's body
# Matched as whole words and never inside hyphenated garment terms ("hip-length", "mid-weight").
BODY_TERMS = re.compile(
    r"(?<![\w-])(flatter\w*|slimming|(look|looks|looking|appear|seem)( a bit| much)? (slimmer|thinner|taller)|figure|body[- ]?(type|shape)|curves?|curvy|"
    r"weight|tummy|belly|hips?|thighs?|plus[- ]size|petite|hourglass|elongat\w*|lengthen\w*|hides?|hiding|"
    r"conceal\w*|(your|the wearer'?s?) (legs?|arms?|waist\w*|torso|frame|shape|silhouette|build|height|proportions))(?![\w-])",
    re.IGNORECASE,
)


# ---------------------------------------------------------------------------
# LLM output schemas (flat, so they work as Gemini response schemas)
# ---------------------------------------------------------------------------
class StylistOutfit(BaseModel):
    outfit_id: str
    summary: str
    reasons: list[str] = Field(default_factory=list)
    item_ids: list[str] = Field(default_factory=list)


class StylistOutput(BaseModel):
    outfits: list[StylistOutfit] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def _db(config: RunnableConfig):
    return config["configurable"]["db"]


def _items_by_id(state: OutfitState) -> dict[str, dict]:
    return {it["item_id"]: it for it in state.get("candidates") or []}


def _found_id(state: OutfitState) -> str | None:
    return (state.get("found_item") or {}).get("item_id")


def _outfit_view(outfit: dict, by_id: dict[str, dict]) -> dict:
    """Outfit as the prompts see it: IDs plus readable labels."""
    return {
        "outfit_id": outfit["outfit_id"],
        "sub_scores": outfit.get("sub_scores") or {},
        "missing_slots": outfit.get("missing_slots") or [],
        "items": [
            {"slot": slot, "item_id": iid, "label": _describe(by_id.get(iid, {"item_id": iid}))}
            for slot, iid in outfit["items"].items()
        ],
    }


def _describe(item: dict) -> str:
    a = item.get("attributes") or {}
    bits = [tools.label(item)]
    details = [x for x in [", ".join(a.get("colors") or []), a.get("pattern"), a.get("formality"),
                           "/".join(a.get("style") or [])] if x and x != "solid"]
    return f"{bits[0]} ({'; '.join(details)})" if details else bits[0]


def _chain(prompt, llm):
    """prompt -> llm, with the Langfuse prompt version linked to the generation."""
    return RunnableLambda(lambda _: [HumanMessage(content=prompt.text)]).with_config(
        run_name="build_messages", metadata=prompt.link_metadata
    ) | llm


OUTERWEAR_WORDS = re.compile(r"\b(cold|chilly|freezing|rain\w*|wind\w*|snow\w*|winter|jacket|coat)\b", re.I)


def keyword_request(message: str) -> OutfitRequest:
    """Rough parse without the LLM (used when the parser call fails): dress code, season, outerwear."""
    text = " ".join(message.lower().replace("-", " ").split())
    formality = None
    for word in sorted([*FORMALITY, *FORMALITY_ALIASES], key=len, reverse=True):  # "smart casual" before "casual"
        if re.search(rf"\b{re.escape(word.replace('-', ' '))}\b", text):
            formality = word
            break
    season = next((w for w in [*SEASONS, *SEASON_ALIASES] if re.search(rf"\b{w}\b", text)), None)
    return OutfitRequest(formality=formality, season=season, needs_outerwear=bool(OUTERWEAR_WORDS.search(text)))


# ---------------------------------------------------------------------------
# nodes
# ---------------------------------------------------------------------------
def parse_request(state: OutfitState, config: RunnableConfig) -> dict:
    turn = state.get("turn") or 0
    previous = state.get("request") if turn > 0 else None
    if state.get("parsed_request") and not previous:
        # the app sent chips (dress code, season, weather...) and no free text: nothing for the LLM to read
        return _parsed_update(OutfitRequest(**state["parsed_request"]), None, [], source="structured")
    by_id = _items_by_id(state)
    prompt = load_prompt(
        PARSE_PROMPT,
        message=state["message"],
        previous_request=json.dumps(previous) if previous else None,
        previous_outfits=[_outfit_view(o, by_id) for o in state.get("outfits") or []] if previous else [],
        formality=FORMALITY, seasons=SEASONS, colors=COLORS,
    )
    errors: list[str] = []
    try:
        parsed: OutfitRequest = _chain(prompt, get_llm(structured=OutfitRequest, temperature=0)).invoke({}, config=config)
        if not isinstance(parsed, OutfitRequest):
            parsed = OutfitRequest.model_validate(parsed)
    except Exception as e:
        logger.warning(f"parse_request fell back: {e}")
        errors.append(f"parse_request failed: {type(e).__name__}")
        parsed = OutfitRequest(**previous) if previous else keyword_request(state["message"])
    return _parsed_update(parsed, previous, errors, source="llm" if not errors else "keywords")


def _parsed_update(parsed: OutfitRequest, previous: dict | None, errors: list[str], source: str) -> dict:
    # exclusions added this turn; older ones may be released if a slot runs out (see score)
    before = set((previous or {}).get("exclude_item_ids") or [])
    new_excludes = [i for i in parsed.exclude_item_ids if i not in before]
    # reset per-turn fields (the checkpointer keeps the previous turn's values)
    return {
        "request": parsed.model_dump(), "new_exclude_item_ids": new_excludes,
        "errors": errors, "grounding_errors": [], "stylist_attempts": 0,
        "explanations": [], "note": None, "reason_source": "none", "parse_source": source,
    }


def fetch_closet(state: OutfitState, config: RunnableConfig) -> dict:
    items = tools.search_closet(_db(config), state["user_id"])
    owned = {it["item_id"] for it in items}
    request = dict(state["request"])
    # IDs from the parser must be the user's own items; anything else is dropped
    request["keep_item_ids"] = [i for i in request.get("keep_item_ids") or [] if i in owned]
    request["exclude_item_ids"] = [i for i in request.get("exclude_item_ids") or [] if i in owned]
    found = state.get("found_item")
    if not items:
        note = ("Your closet is empty. Add a few items and I can show what goes with this piece."
                if found else "Your closet is empty. Add a few items and I can put outfits together.")
        return {"candidates": [], "request": request, "outfits": [], "note": note,
                "messages": [AIMessage(content=note)]}
    # FR-07: feedback + saved preferences. The request always wins over saved preferences.
    profile = build_profile(_db(config), state["user_id"])
    request = profile.apply_to_request(request)
    items = profile.annotate(items)
    if found:  # FR-08: the found item joins the candidates and every outfit is built around it
        items = [*profile.annotate([found]), *items]
        request["keep_item_ids"] = [found["item_id"], *request["keep_item_ids"]]
    return {"candidates": items, "request": request}


def _emptied_slots(result, candidates: list[dict], request: dict) -> set[str]:
    """Core slots every outfit is missing only because the user excluded all the items for it."""
    if not result.outfits:
        return set()
    missing = set.intersection(*(set(o.missing_slots) for o in result.outfits))
    excluded = set(request.get("exclude_item_ids") or [])
    return {s for s in missing if any(tools.slot_of(it) == s and it["item_id"] in excluded for it in candidates)}


def score(state: OutfitState, config: RunnableConfig) -> dict:
    """
    Score the closet. Exclusions pile up over refines ("swap the shoes" twice), so if
    they empty a slot, exclusions from earlier turns are released for that slot and the
    user is told. This turn's exclusions are always respected; if they alone empty the
    slot, the scoring note says the user ruled out the rest.
    """
    candidates, request = state["candidates"], dict(state["request"])
    limit = state.get("limit") or 3
    result = tools.score_outfits(candidates, request, limit=limit)
    released_note = None
    emptied = _emptied_slots(result, candidates, request)
    new = set(state.get("new_exclude_item_ids") or [])
    old_in_slot = {it["item_id"] for it in candidates if tools.slot_of(it) in emptied} - new
    released = [i for i in request.get("exclude_item_ids") or [] if i in old_in_slot]
    if released:
        request["exclude_item_ids"] = [i for i in request["exclude_item_ids"] if i not in old_in_slot]
        result = tools.score_outfits(candidates, request, limit=limit)
        nouns = " or ".join(SLOT_NOUNS.get(s, s) for s in sorted(emptied))
        released_note = f"You've now seen all your {nouns} for this request, so earlier picks are back in."
    outfits = [{"outfit_id": f"o{n}", "rank": n, **o.to_dict()} for n, o in enumerate(result.outfits, start=1)]
    note = " ".join(n for n in [released_note, result.note] if n) or None
    update: dict[str, Any] = {"outfits": outfits, "note": note, "request": request}
    if not outfits:
        update["messages"] = [AIMessage(content=result.note or "I couldn't build an outfit for this request.")]
    logger.info(f"Scored {len(outfits)} outfits from {result.eligible_count} eligible items")
    return update


def call_stylist(request: dict, outfits: list[dict], by_id: dict[str, dict], grounding_errors: list[str],
                 found_item_id: str | None, config: RunnableConfig | None) -> tuple[list[dict], str | None]:
    """One stylist LLM call -> (explanations, error or None). Not grounding-checked yet."""
    prompt = load_prompt(
        STYLIST_PROMPT,
        request=json.dumps({k: v for k, v in request.items() if v}),
        outfits=[_outfit_view(o, by_id) for o in outfits],
        grounding_errors=grounding_errors,
        found_item_id=found_item_id,
    )
    try:
        out = _chain(prompt, get_llm(structured=StylistOutput, temperature=0.4)).invoke({}, config=config)
        if not isinstance(out, StylistOutput):
            out = StylistOutput.model_validate(out)
        return [e.model_dump() for e in out.outfits], None
    except Exception as e:
        logger.warning(f"stylist call failed: {e}")
        return [], f"stylist failed: {type(e).__name__}"


def stylist(state: OutfitState, config: RunnableConfig) -> dict:
    attempts = (state.get("stylist_attempts") or 0) + 1
    explanations, error = call_stylist(state["request"], state["outfits"], _items_by_id(state),
                                       state.get("grounding_errors") or [], _found_id(state), config)
    errors = (state.get("errors") or []) + ([error] if error else [])
    return {"explanations": explanations, "stylist_attempts": attempts, "errors": errors}


def explain_outfits(request: dict, outfits: list[dict], by_id: dict[str, dict], found_item_id: str | None = None,
                    config: RunnableConfig | None = None) -> tuple[list[dict], str, list[str]]:
    """
    "Why this outfit?" outside the graph (POST /outfits/results/{id}/explain): stylist + grounding
    check with one retry, template reasons if it still fails. -> (explanations, source, problems)
    """
    problems: list[str] = []
    for _ in range(MAX_STYLIST_ATTEMPTS):
        explanations, error = call_stylist(request, outfits, by_id, problems, found_item_id, config)
        problems = check_grounding(explanations, outfits) if not error else [error]
        if not problems:
            return explanations, "llm", []
    return template_explanations(outfits, by_id, request), "template", problems


def check_grounding(explanations: list[dict], outfits: list[dict]) -> list[str]:
    """Problems with the stylist's answer; empty list means it is grounded."""
    problems: list[str] = []
    if not explanations:
        return ["no explanations were returned"]
    by_outfit = {o["outfit_id"]: {i.lower() for i in o["items"].values()} for o in outfits}
    seen: set[str] = set()
    for e in explanations:
        oid = e.get("outfit_id")
        if oid not in by_outfit:
            problems.append(f"unknown outfit_id {oid!r}")
            continue
        if oid in seen:
            problems.append(f"{oid} is explained twice")
        seen.add(oid)
        text = " ".join([e.get("summary") or "", *(e.get("reasons") or [])])
        if not (e.get("summary") or "").strip() or not e.get("reasons"):
            problems.append(f"{oid} needs a summary and at least one reason")
        cited = {i.lower() for i in [*(e.get("item_ids") or []), *ITEM_ID_PATTERN.findall(text)]}
        foreign = sorted(cited - by_outfit[oid])
        if foreign:
            problems.append(f"{oid} mentions item IDs that are not in it: {', '.join(foreign)}")
        body = sorted({m.group(0).lower() for m in BODY_TERMS.finditer(text)})
        if body:
            problems.append(f"{oid} comments on the body ({', '.join(body)}); talk about the clothes only")
    missing = sorted(set(by_outfit) - seen)
    if missing:
        problems.append(f"missing explanations for {', '.join(missing)}")
    return problems


SUB_SCORE_REASONS = {
    "color": "The colours sit well together",
    "formality": "The pieces match the dress code",
    "pattern": "Patterns are balanced, so nothing competes",
    "style": "The pieces share the same style",
    "personal": "It leans on pieces you've liked or worn before",
}


def template_explanations(outfits: list[dict], by_id: dict[str, dict], request: dict) -> list[dict]:
    """Plain, always-safe reasons built from the sub-scores (used when the LLM can't be grounded)."""
    out = []
    for o in outfits:
        names = [tools.label(by_id[i]).lower() for i in o["items"].values() if i in by_id]
        top = sorted(o.get("sub_scores", {}).items(), key=lambda kv: -kv[1])[:2]
        reasons = [SUB_SCORE_REASONS[k] + "." for k, v in top if v >= 0.6] or ["A simple, balanced combination."]
        if o.get("missing_slots"):
            reasons.append(f"Adding {', '.join(o['missing_slots'])} would complete the look.")
        pieces = names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"
        occasion = request.get("occasion")
        summary = pieces[:1].upper() + pieces[1:] + (f" for {occasion}" if occasion and len(occasion) <= 40 else "")
        out.append({"outfit_id": o["outfit_id"], "summary": summary, "reasons": reasons,
                    "item_ids": list(o["items"].values())})
    return out


def _final_message(outfits: list[dict], explanations: list[dict], note: str | None) -> AIMessage:
    by_outfit = {e["outfit_id"]: e for e in explanations}
    lines = [f"{o['rank']}. {by_outfit.get(o['outfit_id'], {}).get('summary', o['outfit_id'])}" for o in outfits]
    if note:
        lines.append(note)
    return AIMessage(content="\n".join(lines))


def grounding_check(state: OutfitState, config: RunnableConfig) -> dict:
    outfits = state["outfits"]
    # Re-check ownership in the database: items may have been deleted since fetch
    all_ids = [i for o in outfits for i in o["items"].values()]
    owned = {it["item_id"] for it in tools.get_items(_db(config), state["user_id"], all_ids)}
    if _found_id(state):  # the found item is not in the closet but is allowed in this thread
        owned.add(_found_id(state))
    kept = [dict(o) for o in outfits if set(o["items"].values()) <= owned]
    if len(kept) < len(outfits):
        logger.warning(f"Dropped {len(outfits) - len(kept)} outfit(s) with items the user no longer owns")
    for n, o in enumerate(kept, start=1):
        o["rank"] = n
    explanations = [e for e in state.get("explanations") or [] if e.get("outfit_id") in {o["outfit_id"] for o in kept}]

    if not state.get("explain", True):
        # default path (no "why?" asked): template reasons, no LLM call
        reasons = template_explanations(kept, _items_by_id(state), state["request"])
        return {"outfits": kept, "explanations": reasons, "reason_source": "template" if kept else "none",
                "grounding_errors": [], "messages": [_final_message(kept, reasons, state.get("note"))]}

    problems = check_grounding(explanations, kept) if kept else []
    if not problems:
        source = "llm" if kept else "none"
        return {"outfits": kept, "explanations": explanations, "reason_source": source, "grounding_errors": [],
                "messages": [_final_message(kept, explanations, state.get("note"))]}

    attempts = state.get("stylist_attempts") or 0
    logger.warning(f"Grounding failed (attempt {attempts}): {problems}")
    if attempts < MAX_STYLIST_ATTEMPTS:
        return {"outfits": kept, "grounding_errors": problems}

    fallback = template_explanations(kept, _items_by_id(state), state["request"])
    return {"outfits": kept, "explanations": fallback, "reason_source": "template", "grounding_errors": problems,
            "messages": [_final_message(kept, fallback, state.get("note"))]}


# ---------------------------------------------------------------------------
# graph
# ---------------------------------------------------------------------------
def _after_fetch(state: OutfitState) -> str:
    return "score" if state.get("candidates") else END


def _after_score(state: OutfitState) -> str:
    if not state.get("outfits"):
        return END
    return "stylist" if state.get("explain", True) else "grounding_check"


def _after_check(state: OutfitState) -> str:
    retry = state.get("grounding_errors") and state.get("reason_source") not in ("llm", "template")
    return "stylist" if retry else END


def build_outfit_graph(checkpointer=None):
    g = StateGraph(OutfitState)
    g.add_node("parse_request", parse_request)
    g.add_node("fetch_closet", fetch_closet)
    g.add_node("score", score)
    g.add_node("stylist", stylist)
    g.add_node("grounding_check", grounding_check)

    g.add_edge(START, "parse_request")
    g.add_edge("parse_request", "fetch_closet")
    g.add_conditional_edges("fetch_closet", _after_fetch, ["score", END])
    g.add_conditional_edges("score", _after_score, ["stylist", "grounding_check", END])
    g.add_edge("stylist", "grounding_check")
    g.add_conditional_edges("grounding_check", _after_check, ["stylist", END])
    return g.compile(checkpointer=checkpointer)


def thread_config(thread_id: str, db, user_id: str, *, refine: bool) -> RunnableConfig:
    """One traced run: user, conversation (thread) and flow show up in Langfuse."""
    flow = "outfit_refine" if refine else "outfit_recommend"
    config = trace_config(flow, user_id=user_id, session_id=thread_id, tags=["outfits"])
    config["configurable"] = {"thread_id": thread_id, "db": db}
    return config


def run_outfit_graph(graph, *, db, user_id: str, thread_id: str, message: str,
                     limit: int | None = None, refine: bool = False,
                     found_item: dict | None = None, explain: bool = True,
                     parsed_request: dict | None = None) -> OutfitState:
    """
    Run one turn. On refine, the previous state for thread_id is loaded by the checkpointer
    (including any found item). found_item (compact item dict, ID fnd_...) starts a match thread.
    explain=False: template reasons, no stylist call. parsed_request (first turn only): the request
    is already structured (app chips), so the parser LLM is skipped.
    """
    config = thread_config(thread_id, db, user_id, refine=refine)
    previous = graph.get_state(config).values if refine else {}
    turn = (previous.get("turn", 0) + 1) if previous else 0
    inputs: dict[str, Any] = {
        "messages": [HumanMessage(content=message)], "message": message, "user_id": user_id, "turn": turn,
        "limit": limit or previous.get("limit") or 3,
        "explain": explain, "parsed_request": parsed_request,   # set every turn: the checkpointer keeps old values
    }
    if found_item is not None:
        inputs["found_item"] = found_item
    elif not refine:
        inputs["found_item"] = None   # a new thread never inherits a found item
    return graph.invoke(inputs, config=config)
