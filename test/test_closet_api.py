import pytest

from ai_agent.api.routes import closet
from data.schemas import GarmentSuggestion, ItemAttributes
from helper.database import connect_to_s3 as s3

H = {"X-User-Id": "user_1"}
OTHER = {"X-User-Id": "user_2"}
API = "/api/v1/closet"
PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
    "1f15c4890000000d49444154789c6360000002000154a24f5d0000000049454e44ae426082"
)

SUGGESTION = GarmentSuggestion(
    category="top", type="t-shirt", name="White tee", description="Crew neck tee",
    attributes=ItemAttributes(colors=["white"], pattern="solid", style=["minimalist"],
                              formality="casual", seasons=["spring", "summer"]),
    confidence={"category": 0.98, "type": 0.9, "colors": 0.95, "material": 0.2,
                "pattern": 0.9, "style": 0.7, "formality": 0.8, "seasons": 0.7},
    low_confidence_fields=["material"],
)


@pytest.fixture(autouse=True)
def fake_vision(monkeypatch):
    calls = []

    def fake(image, mime_type, **_):
        calls.append(mime_type)
        return SUGGESTION

    monkeypatch.setattr(closet, "analyze_garment", fake)
    return calls


def _upload(client, headers=H):
    r = client.post(f"{API}/items/upload-url", json={"content_type": "image/png"}, headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    s3.upload_image(PNG, body["image_ref"], "image/png")  # stands in for the app's PUT
    return body


def _analyze(client, up, headers=H):
    return client.post(f"{API}/items/{up['item_id']}/analyze", json={"image_ref": up["image_ref"]}, headers=headers)


def test_full_add_flow(client, db, fake_vision):
    up = _upload(client)
    assert up["image_ref"] == f"closet/user_1/{up['item_id']}.png"
    assert up["upload_url"].startswith("https://")

    r = _analyze(client, up)
    assert r.status_code == 200, r.text
    assert r.json()["suggestion"]["category"] == "top"
    assert fake_vision == ["image/png"]
    assert db.closet_drafts.count_documents({}) == 1

    # user changes the name and adds a colour
    r = client.post(f"{API}/items", headers=H, json={
        "item_id": up["item_id"], "image_ref": up["image_ref"], "category": "Shirt",
        "type": "T-Shirt", "name": "My fave tee", "description": "Crew neck tee",
        "attributes": {"colors": ["White", "gray"], "pattern": "solid", "style": ["minimalist"],
                       "formality": "casual", "seasons": ["spring", "summer"]},
    })
    assert r.status_code == 201, r.text
    item = r.json()
    assert item["category"] == "top" and item["type"] == "t-shirt"
    assert item["attributes"]["colors"] == ["white", "grey"]
    assert set(item["user_edited"]) == {"name", "colors"}
    assert item["confidence"]["category"] == 0.98
    assert item["image_url"].startswith("https://")
    assert db.closet_drafts.count_documents({}) == 0


def test_rejects_unsupported_type(client):
    r = client.post(f"{API}/items/upload-url", json={"content_type": "application/pdf"}, headers=H)
    assert r.status_code == 415


def test_analyze_requires_upload(client):
    r = client.post(f"{API}/items/upload-url", json={"content_type": "image/png"}, headers=H).json()
    assert _analyze(client, r).status_code == 400


def test_cannot_use_someone_elses_image(client):
    up = _upload(client)
    assert _analyze(client, up, headers=OTHER).status_code == 400


def test_non_garment_photo(client, monkeypatch):
    monkeypatch.setattr(closet, "analyze_garment", lambda *_, **__: GarmentSuggestion(is_garment=False))
    assert _analyze(client, _upload(client)).status_code == 422


def test_vision_failure_returns_502(client, monkeypatch):
    def boom(*_):
        raise RuntimeError("model down")
    monkeypatch.setattr(closet, "analyze_garment", boom)
    assert _analyze(client, _upload(client)).status_code == 502


def _create(client, category="top", type_="t-shirt", colors=("white",), headers=H):
    up = _upload(client, headers)
    r = client.post(f"{API}/items", headers=headers, json={
        "item_id": up["item_id"], "image_ref": up["image_ref"], "category": category,
        "type": type_, "attributes": {"colors": list(colors), "seasons": ["summer"]},
    })
    assert r.status_code == 201, r.text
    return r.json()


def test_manual_create_without_analysis_and_filters(client):
    tee = _create(client)
    _create(client, "bottom", "jeans", ["blue"])
    _create(client, "footwear", "sneakers", ["white", "black"])
    _create(client, headers=OTHER)

    assert set(tee["user_edited"]) >= {"category", "colors"}
    assert client.get(f"{API}/items", headers=H).json()["total"] == 3
    assert client.get(f"{API}/items?color=White", headers=H).json()["total"] == 2
    assert client.get(f"{API}/items?category=bottom", headers=H).json()["total"] == 1
    assert client.get(f"{API}/items?season=summer&limit=1", headers=H).json()["total"] == 3
    assert len(client.get(f"{API}/items?limit=1", headers=H).json()["items"]) == 1


def test_get_patch_delete(client, db):
    item = _create(client)
    url = f"{API}/items/{item['item_id']}"

    assert client.get(url, headers=OTHER).status_code == 404

    r = client.patch(url, headers=H, json={"name": "Old tee", "attributes": {"formality": "lounge"}})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["name"] == "Old tee"
    assert body["attributes"]["formality"] == "lounge"
    assert body["attributes"]["colors"] == ["white"]  # untouched
    assert body["updated_at"] is not None

    assert client.patch(url, headers=H, json={"category": None}).status_code == 422

    assert client.delete(url, headers=H).status_code == 204
    assert client.get(url, headers=H).status_code == 404
    assert not s3.image_exists(item["image_ref"])


def test_missing_user_header(client):
    assert client.get(f"{API}/items").status_code == 422
