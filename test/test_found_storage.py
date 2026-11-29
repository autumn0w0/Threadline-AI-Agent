"""Found-item photo storage (FR-08 privacy): separate found/ prefix, save-to-closet copies the photo."""
import json
from pathlib import Path

from ai_agent.api.routes import match as match_route
from data.schemas import GarmentSuggestion, ItemAttributes
from helper.database import connect_to_s3 as s3

H = {"X-User-Id": "user_1"}
SUGGESTION = GarmentSuggestion(category="top", type="shirt", name="Green linen shirt",
                               attributes=ItemAttributes(colors=["green"], formality="smart casual"),
                               confidence={"category": 0.95, "colors": 0.9})


def _found(client, db, monkeypatch, *, confirm=True, edit_type=None):
    monkeypatch.setattr(match_route, "analyze_garment", lambda *a, **k: SUGGESTION)
    up = client.post("/api/v1/match/upload-url", headers=H, json={"content_type": "image/png"}).json()
    s3.upload_image(b"fake-png", up["image_ref"], "image/png")
    assert client.post(f"/api/v1/match/{up['item_id']}/analyze", headers=H,
                       json={"image_ref": up["image_ref"]}).status_code == 200
    if confirm:  # what POST /match/{id}/outfits stores, without running the outfit graph
        db.found_items.update_one({"_id": up["item_id"]}, {"$set": {
            "status": "confirmed", "category": "top", "type": edit_type or "shirt", "name": "Green linen shirt",
            "attributes": SUGGESTION.attributes.model_dump()}})
    return up


def test_found_photo_uses_found_prefix(client):
    up = client.post("/api/v1/match/upload-url", headers=H, json={"content_type": "image/webp"}).json()
    assert up["image_ref"] == f"found/user_1/{up['item_id']}.webp"


def test_analyze_rejects_closet_prefix(client, db, monkeypatch):
    monkeypatch.setattr(match_route, "analyze_garment", lambda *a, **k: SUGGESTION)
    up = client.post("/api/v1/match/upload-url", headers=H, json={"content_type": "image/png"}).json()
    wrong = f"closet/user_1/{up['item_id']}.png"
    s3.upload_image(b"x", wrong, "image/png")
    r = client.post(f"/api/v1/match/{up['item_id']}/analyze", headers=H, json={"image_ref": wrong})
    assert r.status_code == 400


def test_save_to_closet_copies_photo_and_fields(client, db, monkeypatch):
    up = _found(client, db, monkeypatch, edit_type="overshirt")
    r = client.post(f"/api/v1/match/{up['item_id']}/save-to-closet", headers=H)
    assert r.status_code == 201, r.text
    item = r.json()
    assert item["item_id"].startswith("itm_") and item["image_ref"] == f"closet/user_1/{item['item_id']}.png"
    assert item["type"] == "overshirt" and item["attributes"]["colors"] == ["green"]

    doc = db.closet_items.find_one({"_id": item["item_id"]})
    assert doc["user_id"] == "user_1" and doc["times_worn"] == 0
    assert doc["source_found_item_id"] == up["item_id"]
    assert doc["confidence"] == {"category": 0.95, "colors": 0.9}
    assert doc["user_edited"] == ["type"]                      # only what the user changed from the AI
    assert s3.image_exists(doc["image_ref"]) and s3.image_exists(up["image_ref"])
    assert s3.download_image(doc["image_ref"]) == b"fake-png"
    assert client.get(f"/api/v1/match/{up['item_id']}", headers=H).json()["saved_item_id"] == item["item_id"]

    # twice -> 409, no second closet item
    assert client.post(f"/api/v1/match/{up['item_id']}/save-to-closet", headers=H).status_code == 409
    assert db.closet_items.count_documents({"source_found_item_id": up["item_id"]}) == 1


def test_save_to_closet_needs_confirmed_owned_item(client, db, monkeypatch):
    up = _found(client, db, monkeypatch, confirm=False)
    assert client.post(f"/api/v1/match/{up['item_id']}/save-to-closet", headers=H).status_code == 409
    db.found_items.update_one({"_id": up["item_id"]}, {"$set": {"status": "confirmed", "category": "top",
                                                              "type": "shirt", "attributes": {}}})
    assert client.post(f"/api/v1/match/{up['item_id']}/save-to-closet",
                       headers={"X-User-Id": "user_2"}).status_code == 404
    assert db.closet_items.count_documents({}) == 0


def test_save_to_closet_when_photo_expired(client, db, monkeypatch):
    up = _found(client, db, monkeypatch)
    s3.delete_image(up["image_ref"])          # what the lifecycle rule does after 31 days
    assert client.post(f"/api/v1/match/{up['item_id']}/save-to-closet", headers=H).status_code == 409
    assert db.closet_items.count_documents({}) == 0
    assert db.found_items.find_one({"_id": up["item_id"]})["saved_item_id"] is None   # can retry later


def test_deleting_closet_copy_keeps_found_photo(client, db, monkeypatch):
    up = _found(client, db, monkeypatch)
    item = client.post(f"/api/v1/match/{up['item_id']}/save-to-closet", headers=H).json()
    assert client.delete(f"/api/v1/closet/items/{item['item_id']}", headers=H).status_code == 204
    assert not s3.image_exists(item["image_ref"])
    assert s3.image_exists(up["image_ref"])
    assert client.get(f"/api/v1/match/{up['item_id']}", headers=H).json()["image_url"]


def test_deleting_found_item_keeps_closet_copy(client, db, monkeypatch):
    up = _found(client, db, monkeypatch)
    item = client.post(f"/api/v1/match/{up['item_id']}/save-to-closet", headers=H).json()
    assert client.delete(f"/api/v1/match/{up['item_id']}", headers=H).status_code == 204
    assert not s3.image_exists(up["image_ref"])
    assert s3.image_exists(item["image_ref"])
    assert client.get(f"/api/v1/closet/items/{item['item_id']}", headers=H).status_code == 200


def test_account_image_deletion_covers_both_prefixes(s3_bucket):
    s3.upload_image(b"a", "closet/user_9/itm_a.png", "image/png")
    s3.upload_image(b"b", "found/user_9/fnd_b.png", "image/png")
    s3.upload_image(b"c", "found/user_10/fnd_c.png", "image/png")
    assert s3.delete_user_images("user_9") == 2
    assert s3.image_exists("found/user_10/fnd_c.png")


def test_lifecycle_rule_targets_found_prefix_only():
    rules = json.loads(Path("setup/s3/found-photos-lifecycle.json").read_text())["Rules"]
    assert len(rules) == 1 and rules[0]["Status"] == "Enabled"
    assert rules[0]["Filter"] == {"Prefix": "found/"} and rules[0]["Expiration"] == {"Days": 31}
