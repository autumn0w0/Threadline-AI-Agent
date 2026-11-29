"""
Outfit scoring engine (FR-05). Plain Python, no LLM: the same closet and the
same request always give the same outfits, and every score can be explained.

    from pipelines.outfit_scoring import score_outfits
    result = score_outfits(closet_items, OutfitRequest(formality="smart casual"), limit=3)
    result.outfits[0].items        # {"top": "itm_..", "bottom": "itm_..", "shoes": "itm_.."}
    result.outfits[0].sub_scores   # {"color": 0.9, "formality": 1.0, "pattern": 0.85, "style": 0.7}

Steps:
  1. Eligibility: drop excluded items, avoided colours, wrong season, formality
     more than one level away from the request.
  2. Slots: top + bottom + shoes, or one_piece + shoes. Outerwear is added when the
     request needs it (or when it raises the score); an accessory only when it raises the score.
  3. Weighted score per outfit from colour harmony, formality match, pattern balance
     and style fit. Weights shift with the context (formal events weigh formality more).
     With feedback or saved preferences, a "personal" sub-score takes 25% (FR-07).
  4. Pick the top N with little overlap, plus the next-best items per slot as swaps.

A small closet still gets partial outfits; missing core slots are reported
(PRD risk "cold-start closet") and lower the score.
"""
from dataclasses import dataclass, field
from itertools import product
from typing import Any

from data.schemas import OutfitRequest
from data.taxonomy import FORMALITY

# --- slots -------------------------------------------------------------------
CATEGORY_TO_SLOT = {
    "top": "top", "bottom": "bottom", "dress": "one_piece",
    "footwear": "shoes", "outerwear": "outerwear", "accessory": "accessory",
}
TEMPLATES: list[tuple[str, ...]] = [("top", "bottom", "shoes"), ("one_piece", "shoes")]
OPTIONAL_SLOTS = ("outerwear", "accessory")
SLOT_ORDER = ["outerwear", "top", "one_piece", "bottom", "shoes", "accessory"]

MISSING_SLOT_PENALTY = 0.85      # score multiplier per missing core slot
CANDIDATES_PER_SLOT = 6          # keeps enumeration small (6*6*6 combos)
SWAPS_PER_SLOT = 2

# --- colour ------------------------------------------------------------------
NEUTRALS = {"black", "white", "grey", "beige", "cream", "brown", "tan", "khaki", "navy", "silver"}
# Accent pairs that usually sit well together (order-free)
GOOD_PAIRS = {
    frozenset(p) for p in [
        ("blue", "light blue"), ("blue", "orange"), ("blue", "yellow"), ("light blue", "pink"),
        ("green", "olive"), ("olive", "burgundy"), ("burgundy", "pink"), ("teal", "orange"),
        ("red", "blue"), ("light blue", "yellow"), ("green", "pink"), ("purple", "yellow"),
        ("blue", "teal"), ("gold", "burgundy"), ("gold", "green"), ("olive", "orange"),
    ]
}
CLASH_PAIRS = {
    frozenset(p) for p in [
        ("red", "pink"), ("red", "orange"), ("orange", "pink"), ("purple", "orange"),
        ("red", "green"), ("purple", "green"), ("yellow", "pink"), ("burgundy", "orange"),
    ]
}

# --- weights -----------------------------------------------------------------
BASE_WEIGHTS = {"color": 0.30, "formality": 0.30, "pattern": 0.15, "style": 0.25}
DRESSY_WEIGHTS = {"color": 0.25, "formality": 0.40, "pattern": 0.15, "style": 0.20}


@dataclass
class ScoredOutfit:
    items: dict[str, str]                       # slot -> item_id
    score: float
    sub_scores: dict[str, float]
    missing_slots: list[str] = field(default_factory=list)
    swaps: list[dict[str, Any]] = field(default_factory=list)   # [{"slot", "item_id", "score"}]

    @property
    def item_ids(self) -> list[str]:
        return [self.items[s] for s in SLOT_ORDER if s in self.items]

    def to_dict(self) -> dict[str, Any]:
        return {
            "items": dict(self.items), "item_ids": self.item_ids, "score": self.score,
            "sub_scores": dict(self.sub_scores), "missing_slots": list(self.missing_slots),
            "swaps": [dict(s) for s in self.swaps],
        }


@dataclass
class ScoringResult:
    outfits: list[ScoredOutfit]
    eligible_count: int
    ineligible: dict[str, str]                  # item_id -> reason (for debugging / tracing)
    note: str | None = None


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def _attrs(item: dict) -> dict:
    return item.get("attributes") or {}


def _id(item: dict) -> str:
    return item.get("item_id") or item["_id"]


def slot_of(item: dict) -> str | None:
    return CATEGORY_TO_SLOT.get(item.get("category"))


def _formality_level(item: dict) -> int | None:
    f = _attrs(item).get("formality")
    return FORMALITY.index(f) if f in FORMALITY else None


def _target_level(ctx: OutfitRequest) -> int | None:
    return FORMALITY.index(ctx.formality) if ctx.formality in FORMALITY else None


def _weights(ctx: OutfitRequest) -> dict[str, float]:
    target = _target_level(ctx)
    return DRESSY_WEIGHTS if target is not None and target >= FORMALITY.index("business") else BASE_WEIGHTS


# ---------------------------------------------------------------------------
# 1. eligibility
# ---------------------------------------------------------------------------
def eligibility(item: dict, ctx: OutfitRequest) -> str | None:
    """None if the item can be used, otherwise a short reason."""
    if slot_of(item) is None:
        return "unknown category"
    if _id(item) in ctx.exclude_item_ids:
        return "excluded by user"
    a = _attrs(item)
    if ctx.avoid_colors and a.get("colors") and a["colors"][0] in ctx.avoid_colors:
        return f"main colour {a['colors'][0]} is avoided"
    if ctx.season and a.get("seasons") and ctx.season not in a["seasons"]:
        return f"not for {ctx.season}"
    target, level = _target_level(ctx), _formality_level(item)
    # Accessories are flexible: a watch or bag rarely makes an outfit too casual
    if target is not None and level is not None and slot_of(item) != "accessory" and abs(level - target) > 1:
        return f"{a.get('formality')} is too far from {ctx.formality}"
    return None


# ---------------------------------------------------------------------------
# 3. sub-scores (each 0..1)
# ---------------------------------------------------------------------------
def color_score(items: list[dict], ctx: OutfitRequest) -> float:
    accents: list[str] = []
    for it in items:
        colors = _attrs(it).get("colors") or []
        accents += [c for c in colors[:2] if c not in NEUTRALS]
    distinct = list(dict.fromkeys(accents))
    if "multicolor" in distinct:
        distinct = [c for c in distinct if c != "multicolor"] + ["multicolor"]

    if len(distinct) <= 1:
        score = 1.0
    elif len(distinct) == 2:
        pair = frozenset(distinct)
        score = 0.35 if pair in CLASH_PAIRS else 0.9 if pair in GOOD_PAIRS else 0.7
    else:
        clashes = sum(frozenset((a, b)) in CLASH_PAIRS for i, a in enumerate(distinct) for b in distinct[i + 1:])
        score = max(0.1, 0.5 - 0.1 * (len(distinct) - 3) - 0.15 * clashes)

    all_colors = {c for it in items for c in (_attrs(it).get("colors") or [])}
    if ctx.preferred_colors and all_colors & set(ctx.preferred_colors):
        score = min(1.0, score + 0.1)
    return round(score, 3)


def formality_score(items: list[dict], ctx: OutfitRequest) -> float:
    levels = [lv for it in items if slot_of(it) != "accessory" and (lv := _formality_level(it)) is not None]
    if not levels:
        return 0.6  # unknown: neutral
    # Consistency is judged on the core pieces: a blazer over a shirt is a normal step up
    core = [lv for it in items if slot_of(it) not in OPTIONAL_SLOTS and (lv := _formality_level(it)) is not None]
    spread = max(core) - min(core) if core else 0
    consistency = max(0.0, 1 - 0.25 * spread)
    target = _target_level(ctx)
    if target is None:
        return round(consistency, 3)
    fit = sum({0: 1.0, 1: 0.6}.get(abs(lv - target), 0.2) for lv in levels) / len(levels)
    return round(0.7 * fit + 0.3 * consistency, 3)


def pattern_score(items: list[dict], _ctx: OutfitRequest) -> float:
    patterned = sum(1 for it in items if (_attrs(it).get("pattern") or "solid") not in ("solid",))
    return {0: 0.85, 1: 1.0, 2: 0.5}.get(patterned, 0.2)


def style_score(items: list[dict], ctx: OutfitRequest) -> float:
    styles = [set(_attrs(it).get("style") or []) for it in items]
    labelled = [s for s in styles if s]
    if len(labelled) >= 2:
        pairs = [(a, b) for i, a in enumerate(labelled) for b in labelled[i + 1:]]
        cohesion = sum(1 for a, b in pairs if a & b) / len(pairs)
        cohesion = 0.4 + 0.6 * cohesion
    else:
        cohesion = 0.6  # not enough labels to judge
    if not ctx.style_preferences:
        return round(cohesion, 3)
    prefs = set(ctx.style_preferences)
    match = sum(1 for s in styles if s & prefs) / len(styles)
    return round(0.6 * match + 0.4 * cohesion, 3)


def personal_score(items: list[dict], _ctx: OutfitRequest) -> float:
    """
    0..1 from the items' affinity (pipelines/personalization.py); 0.5 = nothing known.
    Liked pieces count on average; the most disliked piece counts in full, so adding a
    neutral accessory can't water down a piece the user rejected.
    """
    vals = [it.get("affinity", 0.0) for it in items]
    if not vals:
        return 0.5
    liked = sum(max(v, 0.0) for v in vals) / len(vals)
    disliked = min(min(vals), 0.0)
    return round(max(0.0, min(1.0, 0.5 + 0.5 * liked + 0.5 * disliked)), 3)


SUB_SCORES = {"color": color_score, "formality": formality_score, "pattern": pattern_score, "style": style_score}
# Share of the score taken by personal feedback when the user has any. Starting value: enough
# for 2-3 consistent signals to reorder close outfits, not enough to override a clear rule gap.
# Tune it with the ranking replay eval once real feedback exists.
PERSONAL_WEIGHT = 0.25


def score_combo(items: list[dict], ctx: OutfitRequest, missing: int = 0) -> tuple[float, dict[str, float]]:
    subs = {name: fn(items, ctx) for name, fn in SUB_SCORES.items()}
    weights = _weights(ctx)
    if any("affinity" in it for it in items):   # personalised run: the rule weights share 85%
        weights = {k: v * (1 - PERSONAL_WEIGHT) for k, v in weights.items()} | {"personal": PERSONAL_WEIGHT}
        subs["personal"] = personal_score(items, ctx)
    total = sum(weights[k] * v for k, v in subs.items()) * (MISSING_SLOT_PENALTY ** missing)
    return round(total, 4), subs


# ---------------------------------------------------------------------------
# 2 + 4. assemble, rank, pick, swaps
# ---------------------------------------------------------------------------
def _solo_score(item: dict, ctx: OutfitRequest) -> float:
    """Rough single-item fit, used only to trim candidates before enumeration."""
    s = formality_score([item], ctx)
    if ctx.style_preferences and set(_attrs(item).get("style") or []) & set(ctx.style_preferences):
        s += 0.3
    if ctx.preferred_colors and set(_attrs(item).get("colors") or []) & set(ctx.preferred_colors):
        s += 0.2
    s -= 0.02 * min(item.get("times_worn") or 0, 10)  # surface underused pieces a little
    s += 0.3 * item.get("affinity", 0.0)                # liked / worn pieces make the shortlist
    return s


def _by_slot(items: list[dict], ctx: OutfitRequest) -> dict[str, list[dict]]:
    slots: dict[str, list[dict]] = {}
    for it in items:
        slots.setdefault(slot_of(it), []).append(it)
    for slot, group in slots.items():
        group.sort(key=lambda it: (-_solo_score(it, ctx), _id(it)))
    return slots


def _templates_for(kept_slots: set[str], available: dict[str, list[dict]]) -> list[tuple[str, ...]]:
    out = []
    for tpl in TEMPLATES:
        if not kept_slots <= set(tpl) | set(OPTIONAL_SLOTS):
            continue
        # a template needs at least one of its main pieces (top/bottom or the one-piece)
        if any(available.get(s) for s in tpl if s != "shoes"):
            out.append(tpl)
    return out


def _add_optional(core: dict[str, dict], slots: dict[str, list[dict]], ctx: OutfitRequest,
                  kept_slots: set[str], missing: int) -> tuple[dict[str, dict], float, dict[str, float]]:
    chosen = dict(core)
    best_score, best_subs = score_combo(list(chosen.values()), ctx, missing)
    for opt in OPTIONAL_SLOTS:
        options = slots.get(opt) or []
        if not options:
            continue
        required = opt in kept_slots or (opt == "outerwear" and ctx.needs_outerwear)
        trial = []
        for cand in options[:CANDIDATES_PER_SLOT]:
            s, subs = score_combo(list(chosen.values()) + [cand], ctx, missing)
            trial.append((s, subs, cand))
        s, subs, cand = min(trial, key=lambda t: (-t[0], _id(t[2])))
        if required or s > best_score:
            chosen[opt] = cand
            best_score, best_subs = s, subs
    return chosen, best_score, best_subs


def _overlaps_too_much(a: ScoredOutfit, picked: list[ScoredOutfit]) -> bool:
    ids = set(a.items.values())
    for p in picked:
        shared = len(ids & set(p.items.values()))
        if shared >= max(2, min(len(ids), len(p.items)) - 1):
            return True
    return False


def _swaps_for(outfit: ScoredOutfit, slots: dict[str, list[dict]], by_id: dict[str, dict],
               ctx: OutfitRequest, kept_ids: set[str]) -> list[dict[str, Any]]:
    swaps: list[dict[str, Any]] = []
    for slot, item_id in outfit.items.items():
        if item_id in kept_ids:
            continue
        others = [by_id[i] for s, i in outfit.items.items() if s != slot]
        alts = []
        for cand in slots.get(slot) or []:
            if _id(cand) == item_id:
                continue
            s, _ = score_combo(others + [cand], ctx, len(outfit.missing_slots))
            alts.append((s, _id(cand)))
        alts.sort(key=lambda t: (-t[0], t[1]))
        swaps += [{"slot": slot, "item_id": i, "score": s} for s, i in alts[:SWAPS_PER_SLOT]]
    return swaps


SLOT_NOUNS = {"top": "tops", "bottom": "bottoms", "shoes": "shoes", "one_piece": "dresses",
              "outerwear": "outerwear", "accessory": "accessories"}


def missing_note(missing: list[str], items: list[dict], ctx: OutfitRequest) -> str:
    """Say whether a missing slot is empty in the closet or just has nothing that fits this request."""
    owned = {slot_of(it) for it in items}
    unfit = [SLOT_NOUNS.get(s, s) for s in missing if s in owned]
    absent = [SLOT_NOUNS.get(s, s) for s in missing if s not in owned]
    parts = []
    if unfit:
        excluded = any(slot_of(it) in missing and _id(it) in ctx.exclude_item_ids for it in items)
        why = "you've ruled out the others" if excluded else "they don't fit this request"
        parts.append(f"None of your {' or '.join(unfit)} can be used here ({why}).")
    if absent:
        parts.append(f"Add {', '.join(absent)} to your closet for complete outfits.")
    return " ".join(parts)


def score_outfits(items: list[dict], ctx: OutfitRequest, limit: int = 3) -> ScoringResult:
    """Rank complete (or, for small closets, partial) outfits from the user's own items."""
    ineligible: dict[str, str] = {}
    eligible: list[dict] = []
    for it in items:
        reason = eligibility(it, ctx)
        if reason and _id(it) not in ctx.keep_item_ids:  # a kept item always stays in
            ineligible[_id(it)] = reason
        elif slot_of(it):
            eligible.append(it)

    by_id = {_id(it): it for it in eligible}
    slots = _by_slot(eligible, ctx)

    kept = [by_id[i] for i in ctx.keep_item_ids if i in by_id]
    kept_ids = {_id(it) for it in kept}
    kept_slots: set[str] = set()
    for it in kept:  # restrict each kept slot to the kept item(s)
        kept_slots.add(slot_of(it))
    for slot in kept_slots:
        slots[slot] = [it for it in slots[slot] if _id(it) in kept_ids]

    templates = _templates_for(kept_slots, slots)
    if not templates:
        note = ("Your closet needs at least a top and bottom, or a dress, that fit this request."
                if eligible else "No closet items fit this request yet.")
        return ScoringResult(outfits=[], eligible_count=len(eligible), ineligible=ineligible, note=note)

    candidates: list[ScoredOutfit] = []
    seen: set[frozenset] = set()
    for tpl in templates:
        present = [s for s in tpl if slots.get(s)]
        missing = [s for s in tpl if not slots.get(s)]
        pools = [slots[s][:CANDIDATES_PER_SLOT] for s in present]
        for combo in product(*pools):
            core = dict(zip(present, combo))
            chosen, score, subs = _add_optional(core, slots, ctx, kept_slots, len(missing))
            key = frozenset(_id(it) for it in chosen.values())
            if key in seen:
                continue
            seen.add(key)
            candidates.append(ScoredOutfit(
                items={s: _id(it) for s, it in chosen.items()}, score=score,
                sub_scores=subs, missing_slots=missing,
            ))

    candidates.sort(key=lambda o: (-o.score, sorted(o.items.values())))
    picked: list[ScoredOutfit] = []
    for o in candidates:
        if len(picked) >= limit:
            break
        if not _overlaps_too_much(o, picked):
            picked.append(o)
    for o in candidates:  # small closet: allow more overlap rather than return too few
        if len(picked) >= limit:
            break
        if o not in picked:
            picked.append(o)

    picked.sort(key=lambda o: (-o.score, sorted(o.items.values())))
    for o in picked:
        o.swaps = _swaps_for(o, slots, by_id, ctx, kept_ids)

    note = None
    if picked and all(o.missing_slots for o in picked):
        note = missing_note(sorted({s for o in picked for s in o.missing_slots}), items, ctx)
    return ScoringResult(outfits=picked, eligible_count=len(eligible), ineligible=ineligible, note=note)
