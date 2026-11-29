"""Phase 4 (FR-07): feedback and saved preferences change the ranking."""
from datetime import datetime, timedelta, timezone

import pytest

from ai_agent.agents import outfit_graph as og
from ai_agent.agents.outfit_graph import run_outfit_graph
from data.schemas import OutfitRequest
from fake_closet import CLOSET
from pipelines.outfit_scoring import score_outfits
from pipelines.personalization import Profile, build_profile, profile_from_events
from test_outfit_graph import ScriptedLLM, closet_db, graph  # noqa: F401  (shared fixtures)
from test_outfit_graph import llm  # noqa: F401

NOW = datetime(2026, 11, 29, tzinfo=timezone.utc)
CANDIDATES = [{**{k: v for k, v in i.items() if k != "_id"}, "item_id": i["_id"]} for i in CLOSET]
SMART = OutfitRequest(formality="smart casual")


def ev(action, item_ids=(), item_id=None, days_ago=0):
    return {"action": action, "item_ids": list(item_ids), "item_id": item_id,
            "created_at": NOW - timedelta(days=days_ago)}


def top_ids(items, ctx=SMART):
    return [set(o.items.values()) for o in score_outfits(items, ctx, limit=3).outfits]


def test_no_signal_keeps_the_rule_ranking_exactly():
    prof = profile_from_events([], {}, NOW)
    assert not prof.has_signal and prof.annotate(CANDIDATES) is CANDIDATES
    res = score_outfits(prof.annotate(CANDIDATES), SMART)
    assert all("personal" not in o.sub_scores for o in res.outfits)


def test_worn_and_liked_pieces_move_up():
    base = score_outfits(CANDIDATES, SMART).outfits
    assert base[0].items.get("bottom") == "itm_chinos" and base[1].items.get("bottom") == "itm_jeans"
    prof = profile_from_events([ev("wear", ["itm_navy_tee", "itm_jeans", "itm_sneakers"])] * 3, {}, NOW)
    first = score_outfits(prof.annotate(CANDIDATES), SMART).outfits[0]
    assert first.items.get("bottom") == "itm_jeans" and first.sub_scores["personal"] > 0.9


def test_one_like_does_not_override_a_clear_rule_gap():
    prof = profile_from_events([ev("like", ["itm_pink_skirt", "itm_red_floral"])], {}, NOW)
    assert score_outfits(prof.annotate(CANDIDATES), SMART).outfits[0].items.get("bottom") == "itm_chinos"


def test_disliked_pieces_move_down():
    prof = profile_from_events([ev("dislike", item_id="itm_chinos")] * 2, {}, NOW)
    assert prof.affinity({"item_id": "itm_chinos"}) < -0.5
    first = score_outfits(prof.annotate(CANDIDATES), SMART).outfits[0]
    assert first.items.get("bottom") != "itm_chinos"


def test_old_feedback_counts_less():
    fresh = profile_from_events([ev("like", ["itm_jeans"])], {}, NOW).item_points["itm_jeans"]
    old = profile_from_events([ev("like", ["itm_jeans"], days_ago=60)], {}, NOW).item_points["itm_jeans"]
    assert old == pytest.approx(fresh / 4)   # two half-lives


def test_swap_rewards_the_picked_piece_only_and_found_items_are_ignored():
    prof = profile_from_events([ev("swap", ["itm_a", "itm_b"], item_id="itm_c"),
                                ev("wear", ["fnd_x", "itm_a"])], {}, NOW)
    assert set(prof.item_points) == {"itm_a", "itm_c"} and "fnd_x" not in prof.item_points


def test_saved_style_preferences_shift_affinity():
    prof = Profile(preferences={"avoid_styles": ["romantic"], "preferred_styles": ["classic"]})
    floral = next(c for c in CANDIDATES if c["item_id"] == "itm_red_floral")
    oxford = next(c for c in CANDIDATES if c["item_id"] == "itm_white_oxford")
    assert prof.affinity(floral) < 0 < prof.affinity(oxford)


def test_saved_avoid_colours_filter_but_the_request_wins():
    prof = Profile(preferences={"avoid_colors": ["red", "pink"], "preferred_colors": ["navy"]})
    req = prof.apply_to_request({"preferred_colors": ["pink"], "avoid_colors": []})
    assert req["avoid_colors"] == ["red"] and req["preferred_colors"] == ["pink"]
    assert prof.apply_to_request({})["preferred_colors"] == ["navy"]


def test_graph_uses_feedback_from_the_db(graph, closet_db, llm):
    closet_db.feedback_events.insert_many([
        {"_id": f"fbk_{n}", "user_id": "user_1", "action": "wear", "item_id": None,
         "item_ids": ["itm_navy_tee", "itm_jeans", "itm_sneakers"], "created_at": datetime.now(timezone.utc)}
        for n in range(3)])
    closet_db.feedback_events.insert_one({"_id": "fbk_other", "user_id": "user_2", "action": "dislike",
                                          "item_ids": ["itm_jeans"], "created_at": datetime.now(timezone.utc)})
    llm.parse.append(OutfitRequest(formality="smart casual"))
    state = run_outfit_graph(graph, db=closet_db, user_id="user_1", thread_id="thr_p", message="smart casual")
    assert state["outfits"][0]["items"].get("bottom") == "itm_jeans"
    assert "personal" in state["outfits"][0]["sub_scores"]


def test_build_profile_reads_only_this_user(closet_db):
    closet_db.feedback_events.insert_one({"_id": "fbk_1", "user_id": "user_2", "action": "like",
                                          "item_ids": ["itm_x"], "created_at": NOW})
    closet_db.users.insert_one({"_id": "user_1", "preferences": {"avoid_styles": ["sporty"]}})
    prof = build_profile(closet_db, "user_1", NOW)
    assert prof.item_points == {} and prof.preferences["avoid_styles"] == ["sporty"]
