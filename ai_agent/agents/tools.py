"""
Closet tools the agents use. Every function takes the user_id and only ever
reads that user's items, so an agent cannot see someone else's closet.

Graph nodes call the plain functions. build_tools() wraps them as LangChain
tools with the user already bound, for agents that pick tools themselves
(Phase 3 router); the LLM never gets to choose whose closet it reads.
"""
from typing import Any

from langchain_core.tools import BaseTool, StructuredTool
from pydantic import BaseModel, Field
from pymongo.database import Database

from data.collections import ITEMS
from data.schemas import OutfitRequest
from data.taxonomy import Category, normalize_color, normalize_formality, normalize_seasons
from pipelines import outfit_scoring
from pipelines.outfit_scoring import ScoringResult, slot_of

MAX_CLOSET_ITEMS = 500
COMPACT_PROJECTION = {"_id": 1, "category": 1, "type": 1, "name": 1, "attributes": 1, "times_worn": 1, "image_ref": 1}


class ClosetFilters(BaseModel):
    category: Category | None = None
    color: str | None = None
    season: str | None = None
    style: str | None = None
    formality: str | None = None


def compact(doc: dict) -> dict[str, Any]:
    """The fields recommendation needs; small enough to keep in graph state."""
    return {
        "item_id": doc["_id"],
        "category": doc.get("category"),
        "type": doc.get("type"),
        "name": doc.get("name"),
        "image_ref": doc.get("image_ref"),
        "attributes": doc.get("attributes") or {},
        "times_worn": doc.get("times_worn") or 0,
    }


def compact_found(doc: dict) -> dict[str, Any]:
    """A found item (FR-08, found_items) in the same shape as a closet candidate; never worn."""
    return {
        "item_id": doc["_id"], "category": doc["category"], "type": doc["type"], "name": doc.get("name"),
        "image_ref": doc["image_ref"], "attributes": doc.get("attributes") or {}, "times_worn": 0,
    }


def label(item: dict) -> str:
    """Short human label, e.g. 'White oxford shirt'."""
    if item.get("name"):
        return item["name"]
    colors = (item.get("attributes") or {}).get("colors") or []
    return " ".join(([colors[0]] if colors else []) + [item.get("type") or item.get("category") or "item"]).capitalize()


def _closet_query(user_id: str, filters: ClosetFilters | dict | None) -> dict[str, Any]:
    f = ClosetFilters(**filters) if isinstance(filters, dict) else filters or ClosetFilters()
    query: dict[str, Any] = {"user_id": user_id}
    if f.category:
        query["category"] = f.category
    if f.color:
        query["attributes.colors"] = normalize_color(f.color) or f.color.strip().lower()
    if f.season:
        seasons = normalize_seasons([f.season])
        if seasons:
            query["attributes.seasons"] = {"$in": seasons}
    if f.style:
        query["attributes.style"] = f.style.strip().lower()
    if f.formality:
        query["attributes.formality"] = normalize_formality(f.formality) or f.formality.strip().lower()
    return query


def search_closet(db: Database, user_id: str, filters: ClosetFilters | dict | None = None,
                  limit: int = MAX_CLOSET_ITEMS) -> list[dict]:
    docs = db[ITEMS].find(_closet_query(user_id, filters), COMPACT_PROJECTION).sort("created_at", -1).limit(limit)
    return [compact(d) for d in docs]


def count_closet(db: Database, user_id: str, filters: ClosetFilters | dict | None = None) -> int:
    return db[ITEMS].count_documents(_closet_query(user_id, filters))


def get_items(db: Database, user_id: str, item_ids: list[str]) -> list[dict]:
    """Items by ID, owner-checked. IDs that don't exist or belong to someone else are left out."""
    ids = list(dict.fromkeys(item_ids))
    found = {d["_id"]: compact(d) for d in db[ITEMS].find({"_id": {"$in": ids}, "user_id": user_id}, COMPACT_PROJECTION)}
    return [found[i] for i in ids if i in found]


def score_outfits(items: list[dict], context: OutfitRequest | dict, limit: int = 3) -> ScoringResult:
    ctx = context if isinstance(context, OutfitRequest) else OutfitRequest(**context)
    return outfit_scoring.score_outfits(items, ctx, limit=limit)


def build_tools(db: Database, user_id: str) -> list[BaseTool]:
    """LangChain tools bound to one user (for tool-calling agents)."""

    def _search(category: str | None = None, color: str | None = None, season: str | None = None,
                style: str | None = None, formality: str | None = None) -> list[dict]:
        return search_closet(db, user_id, ClosetFilters(category=category, color=color, season=season,
                                                        style=style, formality=formality))

    class _ScoreArgs(BaseModel):
        item_ids: list[str] = Field(description="Closet item IDs to build outfits from")
        context: OutfitRequest = Field(default_factory=OutfitRequest)
        limit: int = Field(default=3, ge=1, le=5)

    def _score(item_ids: list[str], context: OutfitRequest | dict | None = None, limit: int = 3) -> list[dict]:
        items = get_items(db, user_id, item_ids)
        return [o.to_dict() for o in score_outfits(items, context or OutfitRequest(), limit).outfits]

    def _get(item_ids: list[str]) -> list[dict]:
        return get_items(db, user_id, item_ids)

    return [
        StructuredTool.from_function(_search, name="search_closet",
                                     description="Find items in the user's closet by category, colour, season, style or formality."),
        StructuredTool.from_function(_score, name="score_outfits", args_schema=_ScoreArgs,
                                     description="Build and rank outfits from the given closet item IDs."),
        StructuredTool.from_function(_get, name="get_items",
                                     description="Get closet items by ID. Unknown IDs are left out."),
    ]


__all__ = ["ClosetFilters", "build_tools", "compact", "compact_found", "count_closet", "get_items", "label", "score_outfits", "search_closet", "slot_of"]
