"""Phase 3: match a found item (FR-08) and the router behind /chat. LLMs are scripted."""
import re

import pytest

from ai_agent.agents import outfit_graph as og
from ai_agent.agents import router as rt
from ai_agent.agents.outfit_graph import StylistOutput, run_outfit_graph
from ai_agent.agents.router import RouteDecision, keyword_filters, route, rule_route
from ai_agent.api import deps
from ai_agent.api.routes import match as match_route
from data.schemas import GarmentSuggestion, ItemAttributes
from helper.database import connect_to_s3 as s3
from test_outfit_graph import ScriptedLLM, closet_db, graph  # noqa: F401  (shared fixtures)

H = {"X-User-Id": "user_1"}
FOUND = {"item_id": "fnd_green_shirt", "category": "top", "type": "shirt", "name": "Green linen shirt",
         "image_ref": "closet/user_1/fnd_green_shirt.png", "times_worn": 0,
         "attributes": {"colors": ["green"], "pattern": "solid", "style": ["classic"], "formality": "smart casual",
                        "seasons": [], "material": None}}


def grounded_stylist(messages):
    """One entry per outfit in the prompt, citing its own IDs (closet and found)."""
    text = messages[0].content
    outfits = []
    for block in re.split(r"\n(?=o\d+ \()", text):
        m = re.match(r"o\d+", block.strip())
        if m:
            ids = re.findall(r"- ((?:itm|fnd)_\w+) \[", block)
            outfits.append({"outfit_id": m.group(0), "summary": "Fresh smart look",
                            "reasons": ["The colours sit well together."], "item_ids": ids})
    return StylistOutput(outfits=outfits)


@pytest.fixture
def llm(monkeypatch):
    s = ScriptedLLM()
    original = s.get_llm

    def get_llm(*, structured=None, **kw):
        if structured is RouteDecision:
            from langchain_core.runnables import RunnableLambda

            def answer(messages):
                reply = s.route.pop(0) if s.route else RouteDecision(intent="other")
                if isinstance(reply, Exception):
                    raise reply
                return reply
            return RunnableLambda(answer)
        return original(structured=structured, **kw)

    s.route = []
    monkeypatch.setattr(og, "get_llm", get_llm)
    monkeypatch.setattr(rt, "get_llm", get_llm)
    return s


# --- graph with a found item ----------------------------------------------------------
def test_every_outfit_uses_the_found_item(graph, closet_db, llm):
    llm.stylist.append(grounded_stylist)
    state = run_outfit_graph(graph, db=closet_db, user_id="user_1", thread_id="thr_m", message="dinner",
                             found_item=FOUND)
    assert state["outfits"]
    assert all(o["items"].get("top") == "fnd_green_shirt" for o in state["outfits"])
    assert state["reason_source"] == "llm"          # grounding accepts the found ID
    assert "does not own fnd_green_shirt" in llm.prompts["stylist"][0]


def test_refine_keeps_the_found_item(graph, closet_db, llm):
    run_outfit_graph(graph, db=closet_db, user_id="user_1", thread_id="thr_m2", message="dinner", found_item=FOUND)
    llm.parse.append(lambda _: og.OutfitRequest(exclude_item_ids=["fnd_green_shirt", "itm_loafers"]))
    state = run_outfit_graph(graph, db=closet_db, user_id="user_1", thread_id="thr_m2", message="swap the shoes",
                             refine=True)
    assert all(o["items"]["top"] == "fnd_green_shirt" for o in state["outfits"])   # can't be excluded
    assert all("itm_loafers" not in o["items"].values() for o in state["outfits"])


def test_new_thread_does_not_inherit_a_found_item(graph, closet_db, llm):
    run_outfit_graph(graph, db=closet_db, user_id="user_1", thread_id="thr_m3", message="dinner", found_item=FOUND)
    state = run_outfit_graph(graph, db=closet_db, user_id="user_1", thread_id="thr_m3", message="dinner")
    assert state.get("found_item") is None


def test_found_item_with_empty_closet(graph, db, llm):
    state = run_outfit_graph(graph, db=db, user_id="user_1", thread_id="thr_m4", message="x", found_item=FOUND)
    assert state["outfits"] == [] and "this piece" in state["note"]


def test_grounding_rejects_an_unrelated_found_id():
    outfits = [{"outfit_id": "o1", "items": {"top": "itm_a"}}]
    problems = og.check_grounding([{"outfit_id": "o1", "summary": "s", "reasons": ["r"], "item_ids": ["fnd_x"]}], outfits)
    assert any("fnd_x" in p for p in problems)


# --- router rules -----------------------------------------------------------------------
@pytest.mark.parametrize("msg,ctx,intent", [
    ("How many black tops do I have?", {}, "closet_query"),
    ("show me my summer dresses", {}, "closet_query"),
    ("What should I wear to a wedding?", {}, "recommend"),
    ("swap the shoes", {"has_thread": True}, "refine"),
    ("does it work for the office?", {"has_found_item": True}, "match"),
])
def test_rule_route(msg, ctx, intent):
    assert rule_route(msg, **{"has_thread": False, "has_found_item": False, **ctx}).intent == intent


def test_keyword_filters():
    assert keyword_filters("How many light blue shirts for summer?") == {
        "category": "top", "color": "light blue", "season": "summer", "formality": None}
    assert keyword_filters("do I have smart-casual shoes")["formality"] == "smart casual"
    assert keyword_filters("how many dresses")["category"] == "dress"


def test_mixed_closet_and_outfit_question_goes_to_llm():
    assert rule_route("Do I have anything to wear to a wedding?", has_thread=False, has_found_item=False) is None


def test_unclear_message_asks_the_llm(llm):
    llm.route.append(RouteDecision(intent="closet_query", category="jacket"))
    decision, source = route("hmm, jackets?")
    assert (decision.intent, decision.category, source) == ("closet_query", "outerwear", "llm")


def test_llm_failure_uses_rules_fallback(llm):
    llm.route.append(RuntimeError("down"))
    assert route("hello there") == (RouteDecision(intent="other"), "rules")
    llm.route.append(RuntimeError("down"))
    assert route("hmm", has_thread=True)[0].intent == "refine"


def test_impossible_intents_are_corrected(llm):
    llm.route.append(RouteDecision(intent="refine"))
    assert route("again please")[0].intent == "recommend"          # no thread to refine
    llm.route.append(RouteDecision(intent="match"))
    assert route("this one please")[0].intent == "other"           # nothing attached to match


# --- API ----------------------------------------------------------------------------------
@pytest.fixture
def api(client, closet_db, llm, graph):
    from ai_agent.main import app
    app.dependency_overrides[deps.get_outfit_graph] = lambda: graph
    return client


def _upload_found(api):
    r = api.post("/api/v1/match/upload-url", headers=H, json={"content_type": "image/png"})
    assert r.status_code == 200
    body = r.json()
    s3.upload_image(b"fake-png", body["image_ref"], "image/png")
    return body


def test_match_flow_end_to_end(api, closet_db, llm, monkeypatch):
    suggestion = GarmentSuggestion(category="top", type="shirt", name="Green linen shirt",
                                   attributes=ItemAttributes(colors=["green"], formality="smart casual"))
    monkeypatch.setattr(match_route, "analyze_garment", lambda *a, **k: suggestion)
    up = _upload_found(api)
    fid = up["item_id"]
    assert fid.startswith("fnd_")

    r = api.post(f"/api/v1/match/{fid}/analyze", headers=H, json={"image_ref": up["image_ref"]})
    assert r.status_code == 200 and r.json()["status"] == "draft"
    assert r.json()["suggestion"]["type"] == "shirt"

    llm.stylist.append(grounded_stylist)
    r = api.post(f"/api/v1/match/{fid}/outfits", headers=H,
                 json={"category": "top", "type": "shirt", "name": "Green linen shirt",
                       "attributes": {"colors": ["green"], "formality": "smart casual"}, "message": "dinner"})
    assert r.status_code == 200, r.text
    rec = r.json()
    assert rec["found_item_id"] == fid and rec["outfits"]
    for o in rec["outfits"]:
        found = [i for i in o["items"] if not i["owned"]]
        assert [i["item_id"] for i in found] == [fid]
    assert closet_db.found_items.find_one({"_id": fid})["status"] == "confirmed"
    assert closet_db.closet_items.find_one({"_id": fid}) is None       # never added to the closet
    assert closet_db.recommendation_requests.find_one({"thread_id": rec["thread_id"]})["kind"] == "match"

    # refine the match thread through the normal refine endpoint
    r = api.post(f"/api/v1/outfits/{rec['thread_id']}/refine", headers=H, json={"message": "more formal"})
    assert r.status_code == 200 and r.json()["found_item_id"] == fid

    assert api.delete(f"/api/v1/match/{fid}", headers=H).status_code == 204
    assert not s3.image_exists(up["image_ref"])
    assert api.get(f"/api/v1/match/{fid}", headers=H).status_code == 404


def test_match_is_owner_only(api, monkeypatch):
    monkeypatch.setattr(match_route, "analyze_garment", lambda *a, **k: GarmentSuggestion(category="top", type="shirt"))
    up = _upload_found(api)
    api.post(f"/api/v1/match/{up['item_id']}/analyze", headers=H, json={"image_ref": up["image_ref"]})
    other = {"X-User-Id": "user_2"}
    assert api.get(f"/api/v1/match/{up['item_id']}", headers=other).status_code == 404
    r = api.post(f"/api/v1/match/{up['item_id']}/analyze", headers=other, json={"image_ref": up["image_ref"]})
    assert r.status_code == 400   # the image_ref is in user_1's folder


def test_match_rejects_non_garment(api, monkeypatch):
    monkeypatch.setattr(match_route, "analyze_garment", lambda *a, **k: GarmentSuggestion(is_garment=False))
    up = _upload_found(api)
    r = api.post(f"/api/v1/match/{up['item_id']}/analyze", headers=H, json={"image_ref": up["image_ref"]})
    assert r.status_code == 422


def test_chat_closet_query(api):
    r = api.post("/api/v1/chat", headers=H, json={"message": "How many tops do I have?"})
    body = r.json()
    assert r.status_code == 200 and body["intent"] == "closet_query" and body["route_source"] == "rules"
    assert body["closet"]["total"] == 4 and body["text"] == "You have 4 tops."


def test_chat_recommend_then_refine(api, llm):
    r = api.post("/api/v1/chat", headers=H, json={"message": "What should I wear to dinner?"})
    body = r.json()
    assert body["intent"] == "recommend" and body["recommendation"]["outfits"]
    thread = body["recommendation"]["thread_id"]
    r = api.post("/api/v1/chat", headers=H, json={"message": "swap the shoes", "thread_id": thread})
    assert r.json()["intent"] == "refine" and r.json()["recommendation"]["thread_id"] == thread


def test_chat_other_and_bad_context(api, llm):
    llm.route.append(RouteDecision(intent="other"))
    assert api.post("/api/v1/chat", headers=H, json={"message": "hi"}).json()["intent"] == "other"
    assert api.post("/api/v1/chat", headers=H, json={"message": "x", "thread_id": "thr_nope"}).status_code == 404
    assert api.post("/api/v1/chat", headers=H, json={"message": "x", "found_item_id": "fnd_nope"}).status_code == 404


def test_closet_answer_total_is_not_capped(api, closet_db):
    from fake_closet import item
    closet_db.closet_items.insert_many([item(f"itm_extra_{n}", "top", "t-shirt", ["white"], "casual") for n in range(20)])
    r = api.post("/api/v1/chat", headers=H, json={"message": "How many tops do I have?"}).json()
    assert r["closet"]["total"] == 24 and len(r["closet"]["items"]) == 12 and r["text"] == "You have 24 tops."


def test_confirmed_found_item_cannot_be_reanalysed(api, closet_db, monkeypatch):
    monkeypatch.setattr(match_route, "analyze_garment", lambda *a, **k: GarmentSuggestion(category="top", type="shirt"))
    up = _upload_found(api)
    fid = up["item_id"]
    api.post(f"/api/v1/match/{fid}/analyze", headers=H, json={"image_ref": up["image_ref"]})
    api.post(f"/api/v1/match/{fid}/outfits", headers=H, json={"category": "top", "type": "shirt"})
    r = api.post(f"/api/v1/match/{fid}/analyze", headers=H, json={"image_ref": up["image_ref"]})
    assert r.status_code == 409


@pytest.mark.parametrize("text", ["A shorter hem keeps it light.", "The relaxed silhouette of the coat works here."])
def test_garment_shape_words_are_allowed(text):
    outfits = [{"outfit_id": "o1", "items": {"top": "itm_a"}}]
    assert og.check_grounding([{"outfit_id": "o1", "summary": "s", "reasons": [text], "item_ids": ["itm_a"]}], outfits) == []


def test_second_swap_keeps_shoes_in_the_outfit(graph, closet_db, llm):
    """BUG-8: exclusions from earlier refines must not leave every outfit without shoes."""
    run_outfit_graph(graph, db=closet_db, user_id="user_1", thread_id="thr_sw", message="smart casual dinner")
    llm.parse.append(lambda _: og.OutfitRequest(formality="smart casual", exclude_item_ids=["itm_loafers"]))
    s1 = run_outfit_graph(graph, db=closet_db, user_id="user_1", thread_id="thr_sw", message="swap the shoes", refine=True)
    assert all(o["items"].get("shoes") == "itm_sneakers" for o in s1["outfits"])
    llm.parse.append(lambda _: og.OutfitRequest(formality="smart casual", exclude_item_ids=["itm_loafers", "itm_sneakers"]))
    s2 = run_outfit_graph(graph, db=closet_db, user_id="user_1", thread_id="thr_sw", message="swap the shoes", refine=True)
    assert all(o["items"].get("shoes") == "itm_loafers" for o in s2["outfits"])     # older exclusion released
    assert s2["request"]["exclude_item_ids"] == ["itm_sneakers"]


def test_this_turns_exclusion_is_respected_with_a_note(graph, db, llm):
    from fake_closet import item
    db.closet_items.insert_many([item("itm_t", "top", "tee", ["white"], "casual"),
                                 item("itm_b", "bottom", "jeans", ["blue"], "casual"),
                                 item("itm_s", "footwear", "sneakers", ["white"], "casual")])
    llm.parse.append(lambda _: og.OutfitRequest(exclude_item_ids=["itm_s"]))
    s = run_outfit_graph(graph, db=db, user_id="user_1", thread_id="thr_one", message="no sneakers")
    assert "shoes" not in s["outfits"][0]["items"]
    assert s["note"] == "None of your shoes can be used here (you've ruled out the others)."


def test_missing_note_tells_unfit_from_absent():
    from pipelines.outfit_scoring import missing_note
    items = [{"item_id": "itm_s", "category": "footwear"}]
    assert "None of your shoes" in missing_note(["shoes"], items, og.OutfitRequest())
    assert missing_note(["shoes"], [], og.OutfitRequest()) == "Add shoes to your closet for complete outfits."


@pytest.mark.parametrize("text,flagged", [("A taller heel adds polish.", False), ("A slimmer fit trouser.", False),
                                          ("It makes you look taller and slimmer.", True)])
def test_taller_slimmer_only_flagged_about_the_wearer(text, flagged):
    outfits = [{"outfit_id": "o1", "items": {"top": "itm_a"}}]
    problems = og.check_grounding([{"outfit_id": "o1", "summary": "s", "reasons": [text], "item_ids": ["itm_a"]}], outfits)
    assert bool(problems) is flagged


@pytest.mark.parametrize("msg", ["no idea what to wear to a wedding", "what about the party on Friday, but casual"])
def test_new_occasion_with_thread_is_not_ruled_refine(msg):
    assert rule_route(msg, has_thread=True, has_found_item=False) is None


def test_chat_rejects_thread_and_found_item_together(api):
    r = api.post("/api/v1/chat", headers=H, json={"message": "x", "thread_id": "thr_a", "found_item_id": "fnd_b"})
    assert r.status_code == 400
