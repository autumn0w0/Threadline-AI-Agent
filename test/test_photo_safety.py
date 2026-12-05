"""
Photos that are not a real garment (a passport, a drawing, a random object): rejected,
deleted from S3 at once, not saveable by hand, and never sent to Langfuse. Plus the
cleanup of closet photos that were uploaded but never saved.
"""
from datetime import datetime, timedelta, timezone

import pytest

from ai_agent.api.routes import closet
from ai_agent.api.routes import match as match_route
from data.schemas import GarmentSuggestion
from helper.database import connect_to_s3 as s3
from helper.observability import mask_images
from pipelines.garment_analysis import VisionGarment, build_messages, build_prompt, to_suggestion
from pipelines.photo_cleanup import delete_orphan_photos, find_orphan_photos

H = {"X-User-Id": "user_1"}
CONFIDENT = {"category": 0.9, "type": 0.9, "colors": 0.9, "material": 0.9, "pattern": 0.9,
             "style": 0.9, "formality": 0.9, "seasons": 0.9}


# --- vision answer -> suggestion ------------------------------------------------
@pytest.mark.parametrize("kind", ["document", "drawing", "other"])
def test_rejected_kinds_keep_nothing(kind):
    # even if the model also filled in garment fields, nothing of it is kept
    raw = VisionGarment(is_garment=True, image_kind=kind, category="top", type="shirt",
                        name="Passport of J. Smith", description="Name: John Smith, no. 123456",
                        colors=["blue"], confidence=CONFIDENT)
    s = to_suggestion(raw)
    assert s.is_garment is False and s.image_kind == kind
    assert s.name is None and s.description is None and s.category is None and s.attributes.colors == []


def test_screenshot_of_a_real_garment_is_accepted():
    raw = VisionGarment(is_garment=True, image_kind="product_screenshot", category="top", type="shirt",
                        colors=["white"], confidence=CONFIDENT)
    s = to_suggestion(raw)
    assert s.is_garment is True and s.image_kind == "product_screenshot" and s.category == "top"


def test_not_a_garment_without_kind_is_other():
    s = to_suggestion(VisionGarment(is_garment=False))
    assert s.is_garment is False and s.image_kind == "other"


def test_prompt_asks_for_image_kind():
    prompt = build_prompt()
    for word in ("image_kind", "drawing", "document", "passport", "product_screenshot"):
        assert word in prompt


# --- closet API ------------------------------------------------------------------
def _closet_upload(client):
    up = client.post("/api/v1/closet/items/upload-url", headers=H, json={"content_type": "image/png"}).json()
    s3.upload_image(b"fake-png", up["image_ref"], "image/png")
    return up


@pytest.mark.parametrize("kind, words", [("document", "document"), ("drawing", "drawing"), ("other", "clothing")])
def test_closet_rejection_deletes_photo_and_blocks_saving(client, db, monkeypatch, kind, words):
    monkeypatch.setattr(closet, "analyze_garment",
                        lambda *a, **k: GarmentSuggestion(is_garment=False, image_kind=kind))
    up = _closet_upload(client)
    r = client.post(f"/api/v1/closet/items/{up['item_id']}/analyze", headers=H, json={"image_ref": up["image_ref"]})
    assert r.status_code == 422 and words in r.json()["detail"] and "deleted" in r.json()["detail"]
    assert not s3.image_exists(up["image_ref"])

    # the app re-uploads to the same key within the URL's lifetime and tries to save by hand: refused
    s3.upload_image(b"fake-png", up["image_ref"], "image/png")
    r = client.post("/api/v1/closet/items", headers=H, json={
        "item_id": up["item_id"], "image_ref": up["image_ref"], "category": "top", "type": "shirt",
        "attributes": {"colors": ["blue"]},
    })
    assert r.status_code == 409
    assert db.closet_items.count_documents({}) == 0


def test_manual_save_without_analysis_still_works(client, db):
    up = _closet_upload(client)
    r = client.post("/api/v1/closet/items", headers=H, json={
        "item_id": up["item_id"], "image_ref": up["image_ref"], "category": "top", "type": "shirt",
        "attributes": {"colors": ["blue"]},
    })
    assert r.status_code == 201


# --- match API -------------------------------------------------------------------
def test_match_rejection_deletes_photo(client, db, monkeypatch):
    monkeypatch.setattr(match_route, "analyze_garment",
                        lambda *a, **k: GarmentSuggestion(is_garment=False, image_kind="document"))
    up = client.post("/api/v1/match/upload-url", headers=H, json={"content_type": "image/png"}).json()
    s3.upload_image(b"fake-png", up["image_ref"], "image/png")
    r = client.post(f"/api/v1/match/{up['item_id']}/analyze", headers=H, json={"image_ref": up["image_ref"]})
    assert r.status_code == 422 and "document" in r.json()["detail"]
    assert not s3.image_exists(up["image_ref"])
    assert db.found_items.count_documents({}) == 0


# --- Langfuse masking ------------------------------------------------------------
def test_mask_removes_image_data_and_keeps_text():
    b64 = "iVBORw0KGgo" + "A" * 5000
    traced = {
        "input": [{"role": "user", "content": [
            {"type": "image", "base64": b64, "mime_type": "image/png"},
            {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
            {"inline_data": {"mime_type": "image/png", "data": b64}},
            {"type": "text", "text": "Describe the garment"},
        ]}],
        "metadata": {"image_bytes": 1234, "mime_type": "image/png"},
    }
    out = mask_images(data=traced)
    text = str(out)
    assert "AAAA" not in text and "iVBOR" not in text
    assert "Describe the garment" in text and out["metadata"] == traced["metadata"]


def test_mask_on_real_vision_messages():
    msgs = build_messages(b"\x89PNG" + b"\x00" * 3000, "image/png", "prompt text")
    serialised = [{"role": "user", "content": m.content} for m in msgs]
    text = str(mask_images(data=serialised))
    assert "image removed" in text and "prompt text" in text and len(text) < 500


# --- orphan photo cleanup --------------------------------------------------------
def test_cleanup_finds_only_old_unsaved_closet_photos(client, db):
    kept = _closet_upload(client)
    db.closet_items.insert_one({"_id": kept["item_id"], "user_id": "user_1", "image_ref": kept["image_ref"]})
    orphan = _closet_upload(client)
    found = client.post("/api/v1/match/upload-url", headers=H, json={"content_type": "image/png"}).json()
    s3.upload_image(b"fake-png", found["image_ref"], "image/png")   # found/ photos are left to the lifecycle rule

    assert find_orphan_photos(db) == []                                    # all younger than 24 h
    later = datetime.now(timezone.utc) + timedelta(days=2)
    assert find_orphan_photos(db, now=later) == [orphan["image_ref"]]

    assert delete_orphan_photos(db, timedelta(0), dry_run=True) == [orphan["image_ref"]]
    assert s3.image_exists(orphan["image_ref"])                           # dry run deletes nothing
    delete_orphan_photos(db, timedelta(0), dry_run=False)
    assert not s3.image_exists(orphan["image_ref"])
    assert s3.image_exists(kept["image_ref"]) and s3.image_exists(found["image_ref"])
