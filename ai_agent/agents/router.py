"""
Router agent (Phase 3): one chat message -> which flow handles it.

    recommend     "what should I wear to a wedding?"           -> outfit graph, new thread
    refine        "swap the shoes" (with a thread_id)          -> outfit graph, same thread
    match         a confirmed found item is attached           -> outfit graph built around it (FR-08)
    closet_query  "how many black tops do I have?"            -> closet search, no LLM answer
    other         anything else                                -> a short "here's what I can do"

Rules first, LLM only when the rules can't tell (keeps most messages LLM-free and
repeatable; see docs/recommendation_engine.md "LLM on demand"). If the LLM call
fails, the rules' best guess is used. The router never reads the closet itself:
it only picks a flow and, for closet questions, the search filters.
"""
import re
from typing import Literal

from langchain_core.messages import HumanMessage
from langchain_core.runnables import RunnableConfig, RunnableLambda
from pydantic import BaseModel, field_validator

from ai_agent.agents.tools import ClosetFilters
from data.taxonomy import (
    CATEGORIES, CATEGORY_ALIASES, COLORS, COLOR_ALIASES, FORMALITY, FORMALITY_ALIASES, SEASONS, SEASON_ALIASES,
    normalize_category, normalize_color, normalize_formality, normalize_seasons,
)
from helper.llm.models import get_llm
from helper.llm.prompts import load_prompt
from helper.logger import get_logger

logger = get_logger(__name__)

ROUTE_PROMPT = "router/route.jinja"
Intent = Literal["recommend", "refine", "match", "closet_query", "other"]


class RouteDecision(BaseModel):
    """What the router decided. Flat so it works as a Gemini response schema."""
    intent: Intent
    category: str | None = None      # closet_query filters
    color: str | None = None
    season: str | None = None
    formality: str | None = None

    @field_validator("category", mode="before")
    @classmethod
    def _category(cls, v):
        return normalize_category(v) if isinstance(v, str) else None

    @field_validator("color", mode="before")
    @classmethod
    def _color(cls, v):
        return normalize_color(v) if isinstance(v, str) else None

    @field_validator("season", mode="before")
    @classmethod
    def _season(cls, v):
        s = normalize_seasons([v]) if isinstance(v, str) else []
        return s[0] if len(s) == 1 else None

    @field_validator("formality", mode="before")
    @classmethod
    def _formality(cls, v):
        return normalize_formality(v) if isinstance(v, str) else None

    def filters(self) -> ClosetFilters:
        return ClosetFilters(category=self.category, color=self.color, season=self.season, formality=self.formality)


# ---------------------------------------------------------------------------
# rules
# ---------------------------------------------------------------------------
CLOSET_QUESTION = re.compile(
    r"\b(how many|do i (have|own)|have i got|show( me)? (all )?my|list (all )?my|what .{0,30}\b(do i (have|own)|are in my (closet|wardrobe))|"
    r"count my)\b", re.I)
OUTFIT_WORDS = re.compile(
    r"\b(wear|outfit|outfits|(a|the|this|my) look\b(?! at)|dress (up|down|for)|style me|put together|go with|goes with|pair|match|"
    r"occasion|wedding|interview|dinner|party|date night|on a date|first date|office|(for|to|at) work|"
    r"work (party|event|dinner|meeting|trip)|meeting|trip|holiday|vacation|brunch|event|gala|"
    r"put (it |something |them |an outfit )?together)\b", re.I)
# Not about clothes even if an outfit word appears ("is this outfit app free?", "a restaurant for dinner")
OFF_TOPIC = re.compile(
    r"\b(app|account|password|subscription|price|pricing|free|offline|settings|restaurant|recipe|movie|"
    r"book|hotel|ticket|calories|poem|weather in)\b", re.I)
CLOSET_NOUNS = re.compile(r"\b(closet|wardrobe|clothes|clothing|items?|pieces?|pairs?|things|stuff|anything)\b", re.I)
NEW_REQUEST = re.compile(r"\b(forget (that|it)|new question|start over|instead\?|what (should|do|can) i wear|what to wear)\b", re.I)
# a named occasion while a thread is open may be a new request ("what about the party on Friday, but casual")
OCCASIONS = re.compile(r"\b(wedding|interview|dinner|party|date night|first date|meeting|trip|holiday|vacation|brunch|"
                       r"event|gala|funeral|graduation|concert|gym|hike|hiking|beach)\b", re.I)
REFINE_WORDS = re.compile(
    r"\b(swap|change|replace|instead|another|different|more|less|without|no |keep|but|other)\b", re.I)


def _words(text: str, vocab: list[str], aliases: dict[str, str]) -> list[str]:
    """Taxonomy words (or aliases) that appear in text, longest first so 'light blue' beats 'blue'."""
    hits = []
    for w in sorted([*vocab, *aliases], key=len, reverse=True):
        pattern = rf"\b{re.escape(w)}(?:e?s)?\b"   # plural too: "shirts", "dresses"
        if re.search(pattern, text):
            hits.append(w)
            text = re.sub(pattern, " ", text)
    return hits


def keyword_filters(message: str) -> dict:
    """Closet search filters read from the message without an LLM."""
    text = message.lower()
    cats = _words(text, CATEGORIES, CATEGORY_ALIASES)
    colors = _words(text, COLORS, COLOR_ALIASES)
    seasons = _words(text, SEASONS, SEASON_ALIASES)
    formality = _words(text.replace("-", " "), FORMALITY, FORMALITY_ALIASES)
    return {
        "category": normalize_category(cats[0]) if cats else None,
        "color": normalize_color(colors[0]) if colors else None,
        "season": seasons[0] if seasons else None,
        "formality": formality[0] if formality else None,
    }


def rule_route(message: str, *, has_thread: bool, has_found_item: bool) -> RouteDecision | None:
    """A decision when the message is clear enough, else None (ask the LLM)."""
    text = message.strip()
    if OFF_TOPIC.search(text):        # unclear by rules; the LLM tells "other" from a real request
        return None
    asks_outfit = bool(OUTFIT_WORDS.search(text))
    filters = keyword_filters(text)
    # a closet question must name clothes ("how many calories..." is not one)
    asks_closet = bool(CLOSET_QUESTION.search(text)) and (any(filters.values()) or bool(CLOSET_NOUNS.search(text)))
    if asks_closet and asks_outfit:   # "do I have anything to wear to a wedding?" -> let the LLM decide
        return None
    if asks_closet:
        return RouteDecision(intent="closet_query", **filters)
    if has_found_item and not has_thread:
        return RouteDecision(intent="match")
    if has_thread and (NEW_REQUEST.search(text) or OCCASIONS.search(text)):   # maybe a new request -> LLM decides
        return None
    if has_thread and REFINE_WORDS.search(text) and len(text.split()) <= 12:
        return RouteDecision(intent="refine")
    if not has_thread and OUTFIT_WORDS.search(text):
        return RouteDecision(intent="recommend")
    return None


def _fallback(message: str, *, has_thread: bool, has_found_item: bool) -> RouteDecision:
    """Best guess when neither the rules nor the LLM could decide."""
    if has_found_item and not has_thread:
        return RouteDecision(intent="match")
    if has_thread:
        return RouteDecision(intent="refine")
    return RouteDecision(intent="recommend" if OUTFIT_WORDS.search(message) else "other")


def _allowed(decision: RouteDecision, *, has_thread: bool, has_found_item: bool) -> RouteDecision:
    """Intents that need context the request doesn't have are turned into ones that can run."""
    if decision.intent == "refine" and not has_thread:
        return decision.model_copy(update={"intent": "recommend"})
    if decision.intent == "match" and not has_found_item:
        return decision.model_copy(update={"intent": "other"})
    if decision.intent == "match" and has_thread:  # a found item is already part of this thread
        return decision.model_copy(update={"intent": "refine"})
    return decision


# ---------------------------------------------------------------------------
# route
# ---------------------------------------------------------------------------
def route(message: str, *, has_thread: bool = False, has_found_item: bool = False,
          config: RunnableConfig | None = None) -> tuple[RouteDecision, str]:
    """(decision, source) where source is 'rules' or 'llm'."""
    ctx = {"has_thread": has_thread, "has_found_item": has_found_item}
    decision = rule_route(message, **ctx)
    if decision is not None:
        return _allowed(decision, **ctx), "rules"

    prompt = load_prompt(ROUTE_PROMPT, message=message, has_thread=has_thread, has_found_item=has_found_item,
                         categories=CATEGORIES, colors=COLORS, seasons=SEASONS, formality=FORMALITY)
    chain = RunnableLambda(lambda _: [HumanMessage(content=prompt.text)]).with_config(
        run_name="build_messages", metadata=prompt.link_metadata
    ) | get_llm(structured=RouteDecision, temperature=0)
    try:
        out = chain.invoke({}, config=config)
        decision = out if isinstance(out, RouteDecision) else RouteDecision.model_validate(out)
        return _allowed(decision, **ctx), "llm"
    except Exception as e:
        logger.warning(f"router LLM failed, using rules fallback: {e}")
        return _allowed(_fallback(message, **ctx), **ctx), "rules"


HELP_TEXT = ("I can put outfits together from your closet (\"what should I wear to a dinner?\"), "
             "change the last suggestion (\"swap the shoes\"), show how a piece you found works with your clothes "
             "(upload its photo), or answer questions about your closet (\"how many black tops do I have?\").")
