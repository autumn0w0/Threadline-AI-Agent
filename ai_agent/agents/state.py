"""
State of the outfit graph. Saved by the checkpointer after every node, per
thread_id, so a refine call ("swap the shoes") continues from the last answer.

Keep values plain (dicts, lists, str): they are stored in MongoDB.
"""
from typing import Annotated, Any, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages


class OutfitState(TypedDict, total=False):
    messages: Annotated[list[AnyMessage], add_messages]   # conversation, user + assistant turns
    user_id: str
    message: str                     # latest user text
    limit: int                       # outfits to return
    turn: int                        # 0 = first request, 1+ = refines

    found_item: dict[str, Any] | None  # FR-08: an item the user is considering (not owned); every outfit uses it

    request: dict[str, Any]          # parsed OutfitRequest
    new_exclude_item_ids: list[str]  # exclusions added this turn (older ones can be released)
    candidates: list[dict[str, Any]] # compact closet snapshot (owner's items only)
    outfits: list[dict[str, Any]]    # ranked outfits, each with outfit_id, items, scores, swaps
    explanations: list[dict[str, Any]]  # [{outfit_id, summary, reasons, item_ids}]
    reason_source: str               # "llm" | "template" | "none"
    explain: bool                    # True: stylist LLM writes the reasons; False: template reasons
    parsed_request: dict[str, Any] | None  # structured input from the app; skips the parser LLM
    parse_source: str                # "llm" | "keywords" (parser failed) | "structured"
    note: str | None                 # message for the user (empty closet, missing pieces)

    stylist_attempts: int
    grounding_errors: list[str]      # why the last stylist answer was rejected
    errors: list[str]                # non-fatal problems this turn (e.g. parser fell back)
