"""Phase 4 backend: feedback events (FR-07), user preferences (PRD 10) and CORS."""
from datetime import datetime, timezone

import pytest

from pipelines import db_creation

U1 = {"X-User-Id": "user_1"}
U2 = {"X-User-Id": "user_2"}


def _seed(db, *, found_item_id=None):
    now = datetime.now(timezone.utc)
    for i, cat in (("itm_top", "top"), ("itm_bottom", "bottom"), ("itm_shoes", "footwear"), ("itm_alt", "footwear")):
        db.closet_items.insert_one({"_id": i, "user_id": "user_1", "category": cat, "type": cat,
                                    "image_ref": f"closet/user_1/{i}.jpg", "times_worn": 0,
                                    "last_worn_at": None, "created_at": now})
    db.closet_items.insert_one({"_id": "itm_other", "user_id": "user_2", "category": "footwear", "type": "shoe",
                                "image_ref": "closet/user_2/itm_other.jpg", "times_worn": 0, "created_at": now})
    db.recommendation_results.insert_one({
        "_id": "res_1", "request_id": "req_1", "user_id": "user_1", "thread_id": "thr_1",
        "found_item_id": found_item_id,
        "outfits": [{"outfit_id": "o1", "rank": 1, "score": 0.81,
                     "item_ids": ["itm_top", "itm_bottom", "itm_shoes"] + ([found_item_id] if found_item_id else []),
                     "slots": {"top": "itm_top", "bottom": "itm_bottom", "footwear": "itm_shoes"},
                     "sub_scores": {"color": 0.9, "formality": 0.7}, "missing_slots": ["outerwear"],
                     "swaps": [{"slot": "footwear", "item_id": "itm_alt"}]}],
        "reason_source": "llm", "feedback": [], "created_at": now,
    })


def _post(client, body, headers=U1, result_id="res_1"):
    return client.post(f"/api/v1/outfits/results/{result_id}/feedback", json=body, headers=headers)


# ---------------------------------------------------------------- feedback
def test_like_stores_event_with_outfit_context(client, db):
    _seed(db)
    r = _post(client, {"outfit_id": "o1", "action": "like"})
    assert r.status_code == 201, r.text
    out = r.json()
    assert out["feedback_id"].startswith("fbk_") and out["action"] == "like"

    ev = db.feedback_events.find_one({"_id": out["feedback_id"]})
    assert ev["user_id"] == "user_1" and ev["thread_id"] == "thr_1" and ev["request_id"] == "req_1"
    assert ev["result_id"] == "res_1" and ev["outfit_id"] == "o1"
    assert ev["item_ids"] == ["itm_top", "itm_bottom", "itm_shoes"]
    assert ev["sub_scores"] == {"color": 0.9, "formality": 0.7} and ev["score"] == 0.81
    assert ev["slot"] is None and ev["item_id"] is None and ev["found_item_id"] is None

    fb = db.recommendation_results.find_one({"_id": "res_1"})["feedback"]
    assert len(fb) == 1 and fb[0]["feedback_id"] == out["feedback_id"] and fb[0]["action"] == "like"


def test_item_level_dislike(client, db):
    _seed(db)
    r = _post(client, {"outfit_id": "o1", "action": "dislike", "slot": "footwear", "item_id": "itm_shoes"})
    assert r.status_code == 201
    ev = db.feedback_events.find_one()
    assert (ev["slot"], ev["item_id"]) == ("footwear", "itm_shoes")


def test_wear_bumps_owned_items_only(client, db):
    _seed(db, found_item_id="fnd_abc")
    assert _post(client, {"outfit_id": "o1", "action": "wear"}).status_code == 201
    for i in ("itm_top", "itm_bottom", "itm_shoes"):
        doc = db.closet_items.find_one({"_id": i})
        assert doc["times_worn"] == 1 and doc["last_worn_at"] is not None
    assert db.closet_items.find_one({"_id": "itm_alt"})["times_worn"] == 0
    assert db.feedback_events.find_one()["found_item_id"] == "fnd_abc"


def test_double_wear_counts_once(client, db):
    _seed(db)
    first = _post(client, {"outfit_id": "o1", "action": "wear"})
    again = _post(client, {"outfit_id": "o1", "action": "wear"})
    assert first.status_code == 201 and again.status_code == 200
    assert again.json()["feedback_id"] == first.json()["feedback_id"]
    assert db.feedback_events.count_documents({"action": "wear"}) == 1
    assert len(db.recommendation_results.find_one({"_id": "res_1"})["feedback"]) == 1
    assert db.closet_items.find_one({"_id": "itm_top"})["times_worn"] == 1
    # other actions are not deduplicated
    assert _post(client, {"outfit_id": "o1", "action": "like"}).status_code == 201
    assert _post(client, {"outfit_id": "o1", "action": "like"}).status_code == 201


def test_wear_counts_again_after_window(client, db):
    from datetime import timedelta
    from ai_agent.api.routes.feedback import WEAR_DEDUPE_WINDOW
    _seed(db)
    first = _post(client, {"outfit_id": "o1", "action": "wear"}).json()
    db.feedback_events.update_one({"_id": first["feedback_id"]}, {"$set": {
        "created_at": datetime.now(timezone.utc) - WEAR_DEDUPE_WINDOW - timedelta(minutes=1)}})
    assert _post(client, {"outfit_id": "o1", "action": "wear"}).status_code == 201
    assert db.closet_items.find_one({"_id": "itm_top"})["times_worn"] == 2


def test_swap_to_offered_item(client, db):
    _seed(db)
    r = _post(client, {"outfit_id": "o1", "action": "swap", "slot": "footwear", "item_id": "itm_alt"})
    assert r.status_code == 201, r.text
    assert db.feedback_events.find_one()["offered"] is True


def test_swap_to_own_item_not_offered(client, db):
    _seed(db)
    # same item but for a slot it wasn't offered in (a missing slot) -> accepted, offered=False
    r = _post(client, {"outfit_id": "o1", "action": "swap", "slot": "outerwear", "item_id": "itm_alt"})
    assert r.status_code == 201
    r = _post(client, {"outfit_id": "o1", "action": "swap", "slot": "footwear", "item_id": "itm_top"})
    assert r.status_code == 201
    assert [e["offered"] for e in db.feedback_events.find()] == [False, False]


def test_swap_on_result_without_stored_swaps(client, db):
    _seed(db)
    db.recommendation_results.update_one({"_id": "res_1"}, {"$unset": {"outfits.0.swaps": ""}})
    assert _post(client, {"outfit_id": "o1", "action": "swap", "slot": "footwear", "item_id": "itm_alt"}).status_code == 201
    assert db.feedback_events.find_one()["offered"] is None


def test_non_swap_actions_have_no_offered_flag(client, db):
    _seed(db)
    _post(client, {"outfit_id": "o1", "action": "like"})
    assert db.feedback_events.find_one()["offered"] is None


@pytest.mark.parametrize("body,code", [
    ({"outfit_id": "o1", "action": "swap", "slot": "footwear"}, 422),                       # no item_id
    ({"outfit_id": "o1", "action": "swap", "slot": "footwear", "item_id": "itm_other"}, 422),  # not mine
    ({"outfit_id": "o1", "action": "swap", "slot": "hat", "item_id": "itm_alt"}, 422),       # unknown slot
    ({"outfit_id": "o1", "action": "like", "item_id": "itm_alt"}, 422),                      # not in outfit
    ({"outfit_id": "o1", "action": "like", "slot": "top", "item_id": "itm_shoes"}, 422),     # wrong slot
    ({"outfit_id": "o1", "action": "love"}, 422),                                            # unknown action
    ({"outfit_id": "o9", "action": "like"}, 404),                                            # unknown outfit
])
def test_feedback_validation(client, db, body, code):
    _seed(db)
    assert _post(client, body).status_code == code
    assert db.feedback_events.count_documents({}) == 0


def test_only_owner_can_send_feedback(client, db):
    _seed(db)
    assert _post(client, {"outfit_id": "o1", "action": "like"}, headers=U2).status_code == 404
    assert _post(client, {"outfit_id": "o1", "action": "like"}, result_id="res_nope").status_code == 404
    assert db.feedback_events.count_documents({}) == 0


def test_feedback_on_real_recommendation(client, db, monkeypatch):
    """End to end with the result stored by run_turn, so field names line up with Phase 2/3."""
    from ai_agent.api import deps
    from ai_agent.api.routes import outfits
    from ai_agent.main import app

    _seed(db)
    state = {"candidates": [{"item_id": "itm_top", "category": "top", "type": "tee", "image_ref": None},
                            {"item_id": "itm_bottom", "category": "bottom", "type": "jeans", "image_ref": None}],
             "outfits": [{"outfit_id": "out_1", "rank": 1, "score": 0.7, "sub_scores": {"color": 0.7},
                          "items": {"top": "itm_top", "bottom": "itm_bottom"}}],
             "explanations": [], "request": {}, "reason_source": "template"}
    monkeypatch.setattr(outfits, "run_outfit_graph", lambda *a, **k: state)
    app.dependency_overrides[deps.get_outfit_graph] = lambda: object()
    rec = client.post("/api/v1/outfits/recommend", json={"message": "dinner"}, headers=U1).json()
    r = _post(client, {"outfit_id": "out_1", "action": "save", "slot": "top", "item_id": "itm_top"},
              result_id=rec["result_id"])
    assert r.status_code == 201, r.text
    ev = db.feedback_events.find_one({"result_id": rec["result_id"]})
    assert ev["request_id"] == rec["request_id"] and ev["thread_id"] == rec["thread_id"]
    assert ev["item_ids"] == ["itm_top", "itm_bottom"]


# ---------------------------------------------------------------- preferences
def test_preferences_empty_for_new_user(client):
    r = client.get("/api/v1/me/preferences", headers=U1)
    assert r.status_code == 200
    body = r.json()
    assert body["preferred_colors"] == [] and body["comfort"] is None and body["updated_at"] is None


def test_put_normalises_and_round_trips(client, db):
    r = client.put("/api/v1/me/preferences", headers=U1, json={
        "preferred_colors": ["Navy Blue", "gray", "navy"], "avoid_colors": ["mustard"],
        "preferred_styles": ["Minimalist", "minimalist ", "street_wear"], "avoid_styles": ["boho"],
        "comfort": "high", "modesty": "medium", "trend_appetite": "classic", "locale": "en-GB",
    })
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["preferred_colors"] == ["navy", "grey"] and body["avoid_colors"] == ["yellow"]
    assert body["preferred_styles"] == ["minimalist", "street wear"]

    user = db.users.find_one({"_id": "user_1"})
    assert user["name"] == "user_1" and user["created_at"] is not None
    assert set(user["preferences"]) == {"preferred_colors", "avoid_colors", "preferred_styles", "avoid_styles",
                                        "comfort", "modesty", "trend_appetite", "locale"}
    got = client.get("/api/v1/me/preferences", headers=U1).json()
    assert got["preferred_colors"] == ["navy", "grey"] and got["updated_at"] is not None
    # other users don't see it
    assert client.get("/api/v1/me/preferences", headers=U2).json()["preferred_colors"] == []


def test_put_replaces_whole_document(client, db):
    client.put("/api/v1/me/preferences", headers=U1, json={"preferred_colors": ["red"], "comfort": "low"})
    client.put("/api/v1/me/preferences", headers=U1, json={"modesty": "high"})
    prefs = db.users.find_one({"_id": "user_1"})["preferences"]
    assert prefs["preferred_colors"] == [] and prefs["comfort"] is None and prefs["modesty"] == "high"


def test_put_keeps_existing_user_fields(client, db):
    db.users.insert_one({"_id": "user_1", "name": "Ada", "email": "a@example.com",
                         "created_at": datetime(2026, 1, 1, tzinfo=timezone.utc)})
    client.put("/api/v1/me/preferences", headers=U1, json={"comfort": "low"})
    user = db.users.find_one({"_id": "user_1"})
    assert user["name"] == "Ada" and user["email"] == "a@example.com"


@pytest.mark.parametrize("body", [
    {"preferred_colors": ["blurple"]},
    {"preferred_colors": ["red"], "avoid_colors": ["crimson"]},     # same colour after normalising
    {"preferred_styles": ["boho"], "avoid_styles": ["Boho"]},
    {"comfort": "extreme"},
    {"trend_appetite": "trendy"},
    {"locale": "english"},
    {"preferred_colors": "red"},
])
def test_put_rejects_bad_values(client, db, body):
    assert client.put("/api/v1/me/preferences", headers=U1, json=body).status_code == 422
    assert db.users.count_documents({}) == 0


# ---------------------------------------------------------------- db + cors
def test_feedback_events_collection_registered():
    validator, indexes = db_creation.COLLECTIONS["feedback_events"]
    props = validator["$jsonSchema"]["properties"]
    for f in ("_id", "user_id", "thread_id", "request_id", "result_id", "outfit_id", "action", "slot", "item_id",
              "offered", "item_ids", "sub_scores", "score", "found_item_id", "created_at"):
        assert f in props
    assert [k for k, _ in indexes] == [[("user_id", 1), ("created_at", -1)], [("result_id", 1)]]
    prefs = db_creation.USERS_VALIDATOR["$jsonSchema"]["properties"]["preferences"]["properties"]
    assert set(prefs) == {"preferred_colors", "avoid_colors", "preferred_styles", "avoid_styles",
                          "comfort", "modesty", "trend_appetite", "locale"}


def test_cors_allows_configured_origin_only(client):
    ok = client.options("/api/v1/me/preferences", headers={
        "Origin": "http://localhost:3001", "Access-Control-Request-Method": "PUT",
        "Access-Control-Request-Headers": "x-user-id,content-type"})
    assert ok.status_code == 200
    assert ok.headers["access-control-allow-origin"] == "http://localhost:3001"
    bad = client.get("/api/v1/health", headers={"Origin": "http://evil.example"})
    assert "access-control-allow-origin" not in bad.headers


def test_cors_origins_parsing():
    from helper.settings import Settings
    s = Settings(cors_allowed_origins=" http://a.test/ , https://b.test ,")
    assert s.cors_origins == ["http://a.test", "https://b.test"]
