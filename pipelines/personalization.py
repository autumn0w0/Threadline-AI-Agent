"""
Personal ranking signal (FR-07): what the user liked, wore, saved, skipped or swapped,
plus their saved preferences, turned into one number per closet item.

    profile = build_profile(db, user_id)
    profile.apply_to_request(request)            # saved avoid colours become hard filters, etc.
    items = profile.annotate(candidates)          # each item gets "affinity" in [-1, 1]

pipelines/outfit_scoring.py then adds a "personal" sub-score (weight 0.25) when items carry
an affinity. The rule-based score still does most of the work, so a new user (no feedback,
no preferences) gets exactly the Phase 2 ranking: no affinity key, no personal sub-score.

Plain arithmetic, no model: every point of affinity can be traced to events (see `reasons`).
This is the cold-start ranker; a learned ranker replaces it once there is enough feedback
(docs/recommendation_engine.md, step 3).
"""
import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from pymongo.database import Database

from data.collections import EVENTS, USERS

MAX_EVENTS = 300            # most recent events read per request
HALF_LIFE_DAYS = 30         # an event counts half as much after this many days

# Points per event, given to every owned item of the outfit (swap: only the item picked)
ACTION_POINTS = {"wear": 1.0, "save": 0.7, "like": 0.5, "skip": -0.15, "dislike": -0.5, "swap": 0.8}
# Single-piece feedback (slot/item_id given) counts double for that piece and not for the rest
PIECE_MULTIPLIER = 2.0
PREFERRED_STYLE_POINTS = 0.3
AVOIDED_STYLE_POINTS = -0.6
PREFERRED_COLOR_POINTS = 0.2


def _age_days(ts: datetime | None, now: datetime) -> float:
    if ts is None:
        return 0.0
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return max(0.0, (now - ts).total_seconds() / 86400)


@dataclass
class Profile:
    preferences: dict[str, Any] = field(default_factory=dict)
    item_points: dict[str, float] = field(default_factory=dict)       # from feedback, decayed
    reasons: dict[str, list[str]] = field(default_factory=dict)       # item_id -> what moved it
    event_count: int = 0

    @property
    def has_signal(self) -> bool:
        p = self.preferences
        return bool(self.item_points or p.get("preferred_styles") or p.get("avoid_styles")
                    or p.get("preferred_colors"))

    def affinity(self, item: dict) -> float:
        """-1..1; 0 = nothing known."""
        a = item.get("attributes") or {}
        pts = self.item_points.get(item.get("item_id"), 0.0)
        styles = set(a.get("style") or [])
        pts += PREFERRED_STYLE_POINTS * len(styles & set(self.preferences.get("preferred_styles") or []))
        pts += AVOIDED_STYLE_POINTS * len(styles & set(self.preferences.get("avoid_styles") or []))
        main = (a.get("colors") or [None])[0]
        if main and main in (self.preferences.get("preferred_colors") or []):
            pts += PREFERRED_COLOR_POINTS
        return round(math.tanh(pts), 3)

    def annotate(self, items: list[dict]) -> list[dict]:
        """Copies of the items with an "affinity" key; unchanged items when there is no signal."""
        if not self.has_signal:
            return items
        return [{**it, "affinity": self.affinity(it)} for it in items]

    def apply_to_request(self, request: dict) -> dict:
        """
        Saved preferences fill what this request leaves open. The request always wins:
        a colour the user asks for now is never filtered out by an older "avoid".
        """
        p, out = self.preferences, dict(request)
        asked = set(out.get("preferred_colors") or [])
        out["avoid_colors"] = list(dict.fromkeys([*(out.get("avoid_colors") or []),
                                                  *[c for c in p.get("avoid_colors") or [] if c not in asked]]))
        if not out.get("preferred_colors") and p.get("preferred_colors"):
            out["preferred_colors"] = list(p["preferred_colors"])
        if not out.get("style_preferences") and p.get("preferred_styles"):
            out["style_preferences"] = list(p["preferred_styles"])
        return out


def profile_from_events(events: list[dict], preferences: dict | None = None,
                        now: datetime | None = None) -> Profile:
    now = now or datetime.now(timezone.utc)
    prof = Profile(preferences=dict(preferences or {}), event_count=len(events))
    for e in events:
        base = ACTION_POINTS.get(e.get("action"), 0.0)
        if not base:
            continue
        decay = 0.5 ** (_age_days(e.get("created_at"), now) / HALF_LIFE_DAYS)
        if e.get("action") == "swap" or e.get("item_id"):
            targets = [(e.get("item_id"), base * (PIECE_MULTIPLIER if e.get("action") != "swap" else 1.0))]
        else:
            targets = [(i, base) for i in e.get("item_ids") or []]
        for item_id, pts in targets:
            if not item_id or item_id.startswith("fnd_"):   # found items are not in the closet
                continue
            prof.item_points[item_id] = prof.item_points.get(item_id, 0.0) + pts * decay
            prof.reasons.setdefault(item_id, []).append(e["action"])
    return prof


def build_profile(db: Database, user_id: str, now: datetime | None = None) -> Profile:
    events = list(db[EVENTS].find({"user_id": user_id},
                                  {"action": 1, "item_id": 1, "item_ids": 1, "created_at": 1})
                  .sort("created_at", -1).limit(MAX_EVENTS))
    user = db[USERS].find_one({"_id": user_id}, {"preferences": 1}) or {}
    return profile_from_events(events, user.get("preferences") or {}, now)
