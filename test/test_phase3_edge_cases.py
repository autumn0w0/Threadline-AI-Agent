"""
Phase 3 QA: edge cases for /match, /chat and the router (all mocked, no live LLM).

Tests marked xfail(strict=True) document a real bug that was reported to the owner;
they start passing (and so fail the suite as XPASS) once the bug is fixed, so the
marker must then be removed.
"""
import pytest

from ai_agent.agents import outfit_graph as og
from ai_agent.agents.outfit_graph import OutfitRequest, check_grounding, run_outfit_graph
from ai_agent.agents.router import RouteDecision, keyword_filters, route, rule_route
from ai_agent.api.routes import match as match_route
from data.schemas import GarmentSuggestion
from test_match_and_router import FOUND, H, _upload_found, api, grounded_stylist, llm  # noqa: F401
from test_outfit_graph import closet_db, graph  # noqa: F401

OTHER = {"X-User-Id": "user_2"}
NO_CTX = {"has_thread": False, "has_found_item": False}


def found(item_id, category, type_, colors, formality):
    return {"item_id": item_id, "category": category, "type": type_, "name": f"{colors[0]} {type_}",
            "image_ref": f"closet/user_1/{item_id}.png", "times_worn": 0,
            "attributes": {"colors": colors, "pattern": "solid", "style": ["classic"], "formality": formality,
                           "seasons": [], "material": None}}


def _confirmed_match(api, monkeypatch, llm, body=None):
    """Upload, analyze and confirm a found item as user_1; returns (found_item_id, recommendation json)."""
    monkeypatch.setattr(match_route, "analyze_garment",
                        lambda *a, **k: GarmentSuggestion(category="top", type="shirt"))
    up = _upload_found(api)
    fid = up["item_id"]
    assert api.post(f"/api/v1/match/{fid}/analyze", headers=H, json={"image_ref": up["image_ref"]}).status_code == 200
    llm.stylist.append(grounded_stylist)
    r = api.post(f"/api/v1/match/{fid}/outfits", headers=H,
                 json=body or {"category": "top", "type": "shirt", "attributes": {"colors": ["green"],
                                                                                  "formality": "smart casual"}})
    assert r.status_code == 200, r.text
    return fid, up, r.json()


# =============================================================================
# 1. owner isolation: /match, /chat, refine
# =============================================================================
def test_other_user_cannot_confirm_or_delete_a_found_item(api, monkeypatch, llm, closet_db):
    fid, up, _ = _confirmed_match(api, monkeypatch, llm)
    body = {"category": "top", "type": "shirt"}
    assert api.post(f"/api/v1/match/{fid}/outfits", headers=OTHER, json=body).status_code == 404
    assert api.delete(f"/api/v1/match/{fid}", headers=OTHER).status_code == 404
    assert closet_db.found_items.find_one({"_id": fid})["user_id"] == "user_1"     # untouched
    from helper.database import connect_to_s3 as s3
    assert s3.image_exists(up["image_ref"])                                        # photo still there


def test_other_user_cannot_refine_a_match_thread(api, monkeypatch, llm):
    _, _, rec = _confirmed_match(api, monkeypatch, llm)
    thread = rec["thread_id"]
    assert api.post(f"/api/v1/outfits/{thread}/refine", headers=OTHER, json={"message": "more formal"}).status_code == 404
    r = api.post("/api/v1/chat", headers=OTHER, json={"message": "swap the shoes", "thread_id": thread})
    assert r.status_code == 404


def test_other_user_cannot_chat_with_my_found_item(api, monkeypatch, llm):
    fid, _, _ = _confirmed_match(api, monkeypatch, llm)
    r = api.post("/api/v1/chat", headers=OTHER, json={"message": "does it work for the office?", "found_item_id": fid})
    assert r.status_code == 404


def test_chat_refuses_a_draft_found_item(api, monkeypatch):
    monkeypatch.setattr(match_route, "analyze_garment", lambda *a, **k: GarmentSuggestion(category="top", type="shirt"))
    up = _upload_found(api)
    api.post(f"/api/v1/match/{up['item_id']}/analyze", headers=H, json={"image_ref": up["image_ref"]})
    r = api.post("/api/v1/chat", headers=H, json={"message": "office?", "found_item_id": up["item_id"]})
    assert r.status_code == 404


def test_closet_query_only_counts_my_items(api):
    # user_2 owns black formal heels (itm_not_mine); user_1 has no formal footwear
    r = api.post("/api/v1/chat", headers=H, json={"message": "how many formal shoes do I have?"}).json()
    assert r["intent"] == "closet_query" and r["closet"]["total"] == 0
    assert all(i["item_id"] != "itm_not_mine" for i in r["closet"]["items"])


def test_chat_match_outfits_never_use_other_users_items(api, monkeypatch, llm):
    fid, _, _ = _confirmed_match(api, monkeypatch, llm)
    llm.stylist.append(grounded_stylist)
    r = api.post("/api/v1/chat", headers=H, json={"message": "formal dinner", "found_item_id": fid}).json()
    assert r["intent"] == "match"
    ids = {i["item_id"] for o in r["recommendation"]["outfits"] for i in o["items"]}
    assert "itm_not_mine" not in ids and fid in ids


# =============================================================================
# 2. a found item in each slot
# =============================================================================
@pytest.mark.parametrize("item,slot", [
    (found("fnd_red_dress", "dress", "wrap dress", ["red"], "smart casual"), "one_piece"),
    (found("fnd_boots", "footwear", "chelsea boots", ["black"], "smart casual"), "shoes"),
    (found("fnd_trench", "outerwear", "trench coat", ["beige"], "smart casual"), "outerwear"),
    (found("fnd_scarf", "accessory", "scarf", ["green"], "casual"), "accessory"),
])
def test_found_item_in_every_slot(graph, closet_db, llm, item, slot):
    llm.stylist.append(grounded_stylist)
    state = run_outfit_graph(graph, db=closet_db, user_id="user_1", thread_id=f"thr_{slot}", message="dinner",
                             found_item=item)
    assert state["outfits"], state.get("note")
    for o in state["outfits"]:
        assert o["items"].get(slot) == item["item_id"]
        if slot == "one_piece":       # a dress never comes with a separate top or bottom
            assert "top" not in o["items"] and "bottom" not in o["items"]
        assert item["item_id"] not in {s["item_id"] for s in o.get("swaps") or []}
    assert state["reason_source"] == "llm"


# =============================================================================
# 3. found item formality far from the request
# =============================================================================
@pytest.mark.parametrize("item,formality", [
    (found("fnd_track", "bottom", "track pants", ["black"], "athletic"), "formal"),
    (found("fnd_tux", "top", "tuxedo shirt", ["white"], "formal"), "athletic"),
])
def test_found_item_kept_when_formality_is_far_from_request(graph, closet_db, llm, item, formality):
    llm.parse.append(lambda _: OutfitRequest(formality=formality))
    llm.stylist.append(grounded_stylist)
    state = run_outfit_graph(graph, db=closet_db, user_id="user_1", thread_id="thr_far", message=f"{formality} event",
                             found_item=item)
    # the found item is never dropped by eligibility; either it is in every outfit, or there is a note why not
    if state["outfits"]:
        assert all(item["item_id"] in o["items"].values() for o in state["outfits"])
    else:
        assert state.get("note")


# =============================================================================
# 4. refine trying to exclude the found item
# =============================================================================
@pytest.mark.parametrize("parsed", [
    OutfitRequest(exclude_item_ids=["fnd_green_shirt"]),
    OutfitRequest(avoid_colors=["green"]),                          # the found item's main colour
    OutfitRequest(formality="formal"),                              # found item is smart casual, 1 level off
])
def test_refine_cannot_drop_the_found_item(graph, closet_db, llm, parsed):
    run_outfit_graph(graph, db=closet_db, user_id="user_1", thread_id="thr_ex", message="dinner", found_item=FOUND)
    llm.parse.append(lambda _: parsed)
    state = run_outfit_graph(graph, db=closet_db, user_id="user_1", thread_id="thr_ex", message="without that shirt",
                             refine=True)
    assert state["found_item"]["item_id"] == "fnd_green_shirt"
    assert state["outfits"] and all(o["items"]["top"] == "fnd_green_shirt" for o in state["outfits"])


def test_refine_through_chat_keeps_found_item(api, monkeypatch, llm):
    fid, _, rec = _confirmed_match(api, monkeypatch, llm)
    llm.parse.append(lambda _: OutfitRequest(exclude_item_ids=[fid]))
    r = api.post("/api/v1/chat", headers=H, json={"message": "no, without the shirt", "thread_id": rec["thread_id"]})
    body = r.json()
    assert body["intent"] == "refine" and body["recommendation"]["found_item_id"] == fid
    assert all(any(i["item_id"] == fid and not i["owned"] for i in o["items"]) for o in body["recommendation"]["outfits"])


# =============================================================================
# 5. router misroutes
# =============================================================================
@pytest.mark.parametrize("msg", [
    "Do I have anything to wear to a wedding?",
    "how many outfits can I make for work",
    "show me my red tops and what to wear with them",
    "I need something for a wedding but do I have a tie?",
])
def test_mixed_closet_and_outfit_goes_to_llm(msg):
    assert rule_route(msg, **NO_CTX) is None


def test_short_refine_without_thread_is_never_refine(llm):
    llm.route.append(RouteDecision(intent="refine"))
    decision, _ = route("swap the shoes")
    assert decision.intent != "refine"
    assert rule_route("but", has_thread=False, has_found_item=False) is None


@pytest.mark.parametrize("msg", ["¿Qué me pongo para una boda?", "Was soll ich zur Hochzeit anziehen?",
                                 "結婚式に何を着ればいい？"])
def test_non_english_goes_to_llm_and_survives_llm_failure(llm, msg):
    assert rule_route(msg, **NO_CTX) is None
    llm.route.append(RouteDecision(intent="recommend"))
    assert route(msg) == (RouteDecision(intent="recommend"), "llm")
    llm.route.append(RuntimeError("down"))
    assert route(msg)[0].intent in ("recommend", "other")


def test_empty_and_too_long_messages_rejected(api):
    assert api.post("/api/v1/chat", headers=H, json={"message": ""}).status_code == 422
    assert api.post("/api/v1/chat", headers=H, json={"message": "a" * 1001}).status_code == 422
    assert api.post("/api/v1/chat", headers=H, json={}).status_code == 422


@pytest.mark.xfail(strict=True, reason="BUG-1: whitespace-only message passes validation and reaches the LLM router")
def test_whitespace_only_message_rejected(api, llm):
    r = api.post("/api/v1/chat", headers=H, json={"message": "   \n\t "})
    assert r.status_code == 422


def test_long_refine_with_thread_goes_to_llm():
    msg = "could you maybe swap the shoes for something a little bit dressier because the dinner is fancy now"
    assert len(msg.split()) > 12
    assert rule_route(msg, has_thread=True, has_found_item=False) is None


@pytest.mark.xfail(strict=True, reason="BUG-2: OUTFIT_WORDS 'date'/'work'/'look' send non-outfit questions to recommend")
@pytest.mark.parametrize("msg", ["What is the date today?", "Does the app work offline?", "Can you look at my closet?"])
def test_non_outfit_questions_are_not_recommend(msg):
    d = rule_route(msg, **NO_CTX)
    assert d is None or d.intent != "recommend"


@pytest.mark.xfail(strict=True, reason="BUG-3: 'dress shoes' is read as category dress, not footwear")
def test_dress_shoes_filter_is_footwear():
    assert keyword_filters("how many dress shoes do I have")["category"] == "footwear"


def test_closet_question_with_found_item_stays_closet_query():
    d = rule_route("how many black tops do I have?", has_thread=False, has_found_item=True)
    assert d.intent == "closet_query" and d.category == "top" and d.color == "black"


def test_found_item_with_thread_becomes_refine(llm):
    llm.route.append(RouteDecision(intent="match"))
    assert route("hmm what about this", has_thread=True, has_found_item=True)[0].intent == "refine"


@pytest.mark.xfail(strict=True, reason="BUG-4: closet answer says 'You have 1 tops.'")
def test_closet_answer_singular(api, closet_db):
    r = api.post("/api/v1/chat", headers=H, json={"message": "how many dresses do I have?"}).json()
    assert r["closet"]["total"] == 1
    assert r["text"] == "You have 1 dress."


# =============================================================================
# 6. grounding check: body language and foreign IDs
# =============================================================================
OUTFITS = [{"outfit_id": "o1", "items": {"top": "fnd_green_shirt", "bottom": "itm_chinos"}},
           {"outfit_id": "o2", "items": {"top": "fnd_green_shirt", "bottom": "itm_jeans"}}]


def _expl(o1_text, o1_ids=("fnd_green_shirt", "itm_chinos")):
    return [{"outfit_id": "o1", "summary": "Smart look", "reasons": [o1_text], "item_ids": list(o1_ids)},
            {"outfit_id": "o2", "summary": "Casual look", "reasons": ["Easy pairing."],
             "item_ids": ["fnd_green_shirt", "itm_jeans"]}]


def test_grounded_answer_with_found_id_passes():
    assert check_grounding(_expl("fnd_green_shirt lifts itm_chinos."), OUTFITS) == []


@pytest.mark.parametrize("text,bad", [
    ("itm_jeans would also work.", "itm_jeans"),              # another outfit's item
    ("Pair with itm_not_mine.", "itm_not_mine"),              # another user's item
    ("Try fnd_other instead.", "fnd_other"),                  # a different found item
    ("Looks great with fnd_green_shirt_v2.", "fnd_green_shirt_v2"),
])
def test_foreign_ids_in_text_are_flagged(text, bad):
    problems = check_grounding(_expl(text), OUTFITS)
    assert any(bad in p for p in problems), problems


def test_foreign_id_in_item_ids_list_is_flagged():
    problems = check_grounding(_expl("Nice.", o1_ids=("fnd_green_shirt", "itm_chinos", "fnd_zzz")), OUTFITS)
    assert any("fnd_zzz" in p for p in problems)


@pytest.mark.xfail(strict=True, reason="BUG-5: upper-case IDs (FND_/ITM_) slip past ITEM_ID_PATTERN")
def test_uppercase_foreign_id_is_flagged():
    assert check_grounding(_expl("Swap in FND_OTHER."), OUTFITS)


@pytest.mark.parametrize("text", [
    "This shape is flattering.", "A slimming cut.", "It hides the tummy.", "Good for curvy figures.",
    "Works for your body type.", "Draws the eye away from the hips.", "Plus-size friendly.",
])
def test_body_language_is_flagged(text):
    assert any("body" in p for p in check_grounding(_expl(text), OUTFITS))


@pytest.mark.xfail(strict=True, reason="BUG-6: body comments without the listed words pass the check")
@pytest.mark.parametrize("text", [
    "It makes your legs look longer.", "Great for a petite frame.", "It elongates your silhouette.",
    "Ideal for an hourglass shape.", "It makes you look taller and slimmer.",
])
def test_body_language_variants_are_flagged(text):
    assert any("body" in p for p in check_grounding(_expl(text), OUTFITS))


@pytest.mark.xfail(strict=True, reason="BUG-7: garment words 'hip-length' / 'mid-weight' are flagged as body language")
@pytest.mark.parametrize("text", ["A hip-length jacket keeps it neat.", "The mid-weight wool suits autumn."])
def test_garment_terms_are_not_body_language(text):
    assert check_grounding(_expl(text), OUTFITS) == []
