"""Phase 2: the rule-based scoring engine (no LLM)."""
from data.schemas import OutfitRequest
from pipelines.outfit_scoring import (
    color_score, eligibility, formality_score, pattern_score, score_outfits,
)
from fake_closet import CLOSET, item

BY_ID = {i["_id"]: i for i in CLOSET}


def ids(outfit):
    return set(outfit.items.values())


def test_returns_three_distinct_complete_outfits():
    r = score_outfits(CLOSET, OutfitRequest(formality="smart casual"), limit=3)
    assert len(r.outfits) == 3
    for o in r.outfits:
        assert not o.missing_slots
        assert set(o.items) >= {"shoes"} and ({"top", "bottom"} <= set(o.items) or "one_piece" in o.items)
        assert set(o.sub_scores) == {"color", "formality", "pattern", "style"}
        assert all(0 <= v <= 1 for v in o.sub_scores.values())
    scores = [o.score for o in r.outfits]
    assert scores == sorted(scores, reverse=True)
    assert len({frozenset(ids(o)) for o in r.outfits}) == 3


def test_is_deterministic():
    ctx = OutfitRequest(formality="casual", style_preferences=["minimalist"])
    a = [o.to_dict() for o in score_outfits(CLOSET, ctx).outfits]
    b = [o.to_dict() for o in score_outfits(list(reversed(CLOSET)), ctx).outfits]
    assert a == b


def test_formal_request_filters_lounge_and_athletic():
    r = score_outfits(CLOSET, OutfitRequest(formality="formal"))
    used = {i for o in r.outfits for i in ids(o)}
    assert not used & {"itm_hoodie", "itm_joggers", "itm_navy_tee", "itm_jeans", "itm_sneakers"}
    assert r.ineligible["itm_joggers"].startswith("athletic is too far")
    assert r.outfits[0].items.get("one_piece") == "itm_black_dress"


def test_season_and_exclusions():
    ctx = OutfitRequest(season="summer", exclude_item_ids=["itm_loafers"], avoid_colors=["pink"])
    assert eligibility(BY_ID["itm_hoodie"], ctx) == "not for summer"
    assert eligibility(BY_ID["itm_loafers"], ctx) == "excluded by user"
    assert "avoided" in eligibility(BY_ID["itm_pink_skirt"], ctx)
    assert eligibility(BY_ID["itm_jeans"], ctx) is None  # no seasons set -> fine all year


def test_keep_item_is_in_every_outfit_and_has_no_swap():
    r = score_outfits(CLOSET, OutfitRequest(keep_item_ids=["itm_jeans"]), limit=3)
    assert r.outfits and all(o.items["bottom"] == "itm_jeans" for o in r.outfits)
    assert all(s["item_id"] != "itm_jeans" and s["slot"] != "bottom" for o in r.outfits for s in o.swaps)


def test_needs_outerwear_adds_a_layer():
    r = score_outfits(CLOSET, OutfitRequest(formality="smart casual", needs_outerwear=True))
    assert all("outerwear" in o.items for o in r.outfits)


def test_swaps_are_next_best_per_slot():
    o = score_outfits(CLOSET, OutfitRequest(formality="smart casual"), limit=1).outfits[0]
    slots_with_swaps = {s["slot"] for s in o.swaps}
    assert "shoes" in slots_with_swaps
    for s in o.swaps:
        assert s["item_id"] not in ids(o) and s["item_id"] in BY_ID


def test_sub_scores():
    neutral = [BY_ID["itm_white_oxford"], BY_ID["itm_chinos"], BY_ID["itm_loafers"]]
    clash = [BY_ID["itm_red_floral"], BY_ID["itm_pink_skirt"], BY_ID["itm_loafers"]]
    ctx = OutfitRequest()
    assert color_score(neutral, ctx) == 1.0
    assert color_score(clash, ctx) < 0.5
    assert pattern_score(neutral, ctx) == 0.85 and pattern_score(clash, ctx) == 0.5
    assert formality_score(neutral, OutfitRequest(formality="smart casual")) == 1.0
    mixed = [BY_ID["itm_hoodie"], BY_ID["itm_chinos"], BY_ID["itm_loafers"]]
    assert formality_score(mixed, OutfitRequest(formality="smart casual")) < 0.9


def test_small_closet_gets_partial_outfit_and_note():
    closet = [item("t1", "top", "t-shirt", ["white"], "casual"), item("b1", "bottom", "jeans", ["blue"], "casual")]
    r = score_outfits(closet, OutfitRequest())
    assert len(r.outfits) == 1 and r.outfits[0].missing_slots == ["shoes"]
    assert "shoes" in r.note


def test_no_main_piece_returns_note():
    r = score_outfits([item("s1", "footwear", "sneakers", ["white"], "casual")], OutfitRequest())
    assert r.outfits == [] and r.note
    assert score_outfits([], OutfitRequest()).note == "No closet items fit this request yet."
