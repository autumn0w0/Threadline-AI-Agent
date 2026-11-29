"""Phase 2: the outfit LangGraph flow and its API, with a scripted (mocked) LLM."""
import pytest
from langchain_core.runnables import RunnableLambda
from langgraph.checkpoint.memory import InMemorySaver

from ai_agent.agents import outfit_graph as og
from ai_agent.agents.outfit_graph import StylistOutput, build_outfit_graph, check_grounding, run_outfit_graph
from ai_agent.agents.tools import build_tools, get_items, search_closet
from ai_agent.api import deps
from data.schemas import OutfitRequest
from fake_closet import CLOSET, item

API = "/api/v1/outfits"
H = {"X-User-Id": "user_1"}


class ScriptedLLM:
    """Stands in for get_llm(): returns queued answers per schema and records the prompts."""

    def __init__(self):
        self.parse: list = []
        self.stylist: list = []
        self.prompts: dict[str, list[str]] = {"parse": [], "stylist": []}

    def get_llm(self, *, structured=None, **_):
        kind = "stylist" if structured is StylistOutput else "parse"

        def answer(messages):
            self.prompts[kind].append(messages[0].content)
            queue = self.stylist if kind == "stylist" else self.parse
            reply = queue.pop(0) if queue else None
            if isinstance(reply, Exception):
                raise reply
            if callable(reply):
                return reply(messages)
            return reply if reply is not None else (OutfitRequest() if kind == "parse" else good_stylist(messages))

        return RunnableLambda(answer)


def good_stylist(messages):
    """A grounded answer: one entry per outfit listed in the prompt, citing its own IDs."""
    import re
    text = messages[0].content
    outfits = []
    for block in re.split(r"\n(?=o\d+ \()", text):
        m = re.match(r"o\d+", block.strip())
        if not m:
            continue
        ids = re.findall(r"- (itm_\w+) \[", block)
        outfits.append({"outfit_id": m.group(0), "summary": "Easy smart look",
                        "reasons": ["Neutral colours keep it calm.", "Same dress code throughout."], "item_ids": ids})
    return StylistOutput(outfits=outfits)


@pytest.fixture
def llm(monkeypatch):
    s = ScriptedLLM()
    monkeypatch.setattr(og, "get_llm", s.get_llm)
    return s


@pytest.fixture
def closet_db(db):
    db.closet_items.insert_many([dict(i) for i in CLOSET])
    db.closet_items.insert_one(item("itm_not_mine", "footwear", "heels", ["black"], "formal", user_id="user_2"))
    return db


@pytest.fixture
def graph():
    return build_outfit_graph(checkpointer=InMemorySaver())


def run(graph, db, msg, refine=False, thread="thr_test"):
    return run_outfit_graph(graph, db=db, user_id="user_1", thread_id=thread, message=msg, refine=refine)


# --- graph ---------------------------------------------------------------------
def test_happy_path_returns_grounded_outfits(graph, closet_db, llm):
    llm.parse.append(OutfitRequest(occasion="dinner", formality="smart casual"))
    state = run(graph, closet_db, "Dinner with friends, smart casual")

    assert len(state["outfits"]) == 3 and state["reason_source"] == "llm"
    assert state["stylist_attempts"] == 1
    owned = {i["_id"] for i in CLOSET}
    for o in state["outfits"]:
        assert set(o["items"].values()) <= owned
    assert {e["outfit_id"] for e in state["explanations"]} == {"o1", "o2", "o3"}
    assert "itm_not_mine" not in str(state["outfits"])
    assert "Dinner with friends" in llm.prompts["parse"][0]
    assert state["messages"][-1].type == "ai"


def test_invented_id_retries_once_then_succeeds(graph, closet_db, llm):
    bad = StylistOutput(outfits=[{"outfit_id": "o1", "summary": "Nice", "reasons": ["Pairs with itm_ghost."],
                                  "item_ids": ["itm_ghost"]}])
    llm.stylist += [bad]  # second call falls through to good_stylist
    state = run(graph, closet_db, "something casual")

    assert state["stylist_attempts"] == 2 and state["reason_source"] == "llm"
    assert "itm_ghost" in llm.prompts["stylist"][1]  # the retry is told what was wrong


def test_two_failures_fall_back_to_template(graph, closet_db, llm):
    body = lambda m: StylistOutput(outfits=[
        {**e.model_dump(), "reasons": ["This flatters your figure."]} for e in good_stylist(m).outfits])
    llm.stylist += [body, RuntimeError("LLM down")]
    state = run(graph, closet_db, "office day")

    assert state["stylist_attempts"] == 2 and state["reason_source"] == "template"
    assert all(e["reasons"] and e["summary"] for e in state["explanations"])
    assert "flatter" not in str(state["explanations"]).lower()


def test_parser_failure_falls_back_to_keywords(graph, closet_db, llm):
    llm.parse.append(RuntimeError("bad json"))
    state = run(graph, closet_db, "Smart-casual brunch, might be chilly")
    assert state["outfits"]
    assert state["request"]["formality"] == "smart casual" and state["request"]["needs_outerwear"] is True
    assert any("parse_request failed" in e for e in state["errors"])


def test_keyword_request():
    assert og.keyword_request("black tie gala in winter").model_dump(include={"formality", "season"}) == \
        {"formality": "formal", "season": "winter"}
    assert og.keyword_request("something casual").formality == "casual"
    assert og.keyword_request("hello").formality is None


def test_refine_continues_the_thread(graph, closet_db, llm):
    llm.parse.append(OutfitRequest(formality="smart casual"))
    first = run(graph, closet_db, "smart casual please")
    shoes = {o["items"]["shoes"] for o in first["outfits"] if "shoes" in o["items"]}

    def swap_shoes(messages):
        assert "Previous settings" in messages[0].content and "itm_loafers" in messages[0].content
        return OutfitRequest(formality="smart casual", exclude_item_ids=sorted(shoes) + ["itm_made_up"])

    llm.parse.append(swap_shoes)
    second = run(graph, closet_db, "swap the shoes", refine=True)

    assert second["turn"] == 1
    assert second["request"]["exclude_item_ids"] == sorted(shoes)  # unknown ID dropped
    assert not {o["items"].get("shoes") for o in second["outfits"]} & shoes
    assert [m.type for m in second["messages"]] == ["human", "ai", "human", "ai"]


def test_empty_closet_ends_early(graph, db, llm):
    state = run(graph, db, "anything")
    assert state["outfits"] == [] and "empty" in state["note"] and llm.prompts["stylist"] == []


def test_deleted_item_is_dropped_before_answering(graph, closet_db, llm, monkeypatch):
    real = og.stylist

    def stylist_then_delete(state, config):
        closet_db.closet_items.delete_one({"_id": state["outfits"][0]["items"]["top"]})
        return real(state, config)

    monkeypatch.setattr(og, "stylist", stylist_then_delete)
    g = build_outfit_graph(checkpointer=InMemorySaver())
    state = run(g, closet_db, "casual")
    deleted = closet_db.closet_items.count_documents({"user_id": "user_1"})
    assert deleted == len(CLOSET) - 1 and len(state["outfits"]) == 2
    assert [o["rank"] for o in state["outfits"]] == [1, 2]


def test_check_grounding_rules():
    outfits = [{"outfit_id": "o1", "items": {"top": "itm_a", "shoes": "itm_b"}}]
    ok = [{"outfit_id": "o1", "summary": "s", "reasons": ["r"], "item_ids": ["itm_a"]}]
    assert check_grounding(ok, outfits) == []
    assert check_grounding([], outfits) == ["no explanations were returned"]
    bad = [{"outfit_id": "o1", "summary": "s", "reasons": ["hides your hips, goes with itm_z"], "item_ids": []}]
    problems = " ".join(check_grounding(bad, outfits))
    assert "itm_z" in problems and "body" in problems
    assert check_grounding([{"outfit_id": "o1", "summary": "Lightweight slim-fit look", "reasons": ["r"]}], outfits) == []


# --- tools -----------------------------------------------------------------------
def test_tools_only_see_the_owner(closet_db):
    assert {i["item_id"] for i in search_closet(closet_db, "user_2")} == {"itm_not_mine"}
    assert get_items(closet_db, "user_1", ["itm_jeans", "itm_not_mine", "itm_nope"])[0]["item_id"] == "itm_jeans"
    assert len(get_items(closet_db, "user_1", ["itm_jeans", "itm_not_mine"])) == 1
    by_name = {t.name: t for t in build_tools(closet_db, "user_1")}
    assert {i["item_id"] for i in by_name["search_closet"].invoke({"category": "footwear"})} == {"itm_loafers", "itm_sneakers"}
    scored = by_name["score_outfits"].invoke({"item_ids": [i["_id"] for i in CLOSET] + ["itm_not_mine"], "limit": 2})
    assert len(scored) == 2 and "itm_not_mine" not in str(scored)


# --- API -------------------------------------------------------------------------
@pytest.fixture
def api(client, closet_db, llm, graph):
    from ai_agent.main import app
    app.dependency_overrides[deps.get_outfit_graph] = lambda: graph
    return client


def test_recommend_and_refine_api(api, closet_db, llm):
    llm.parse.append(OutfitRequest(occasion="dinner", formality="smart casual"))
    r = api.post(f"{API}/recommend", headers=H, json={"message": "Dinner on Friday", "limit": 3})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["thread_id"].startswith("thr_") and len(body["outfits"]) == 3
    o1 = body["outfits"][0]
    assert o1["rank"] == 1 and o1["reasons"] and o1["summary"]
    assert all(i["image_url"].startswith("https://") for i in o1["items"])
    assert o1["swaps"] and {"slot", "item", "score"} <= set(o1["swaps"][0])
    assert body["request"]["formality"] == "smart casual"

    req = closet_db.recommendation_requests.find_one({"_id": body["request_id"]})
    res = closet_db.recommendation_results.find_one({"_id": body["result_id"]})
    assert req["thread_id"] == body["thread_id"] and req["kind"] == "recommend" and req["turn"] == 0
    assert res["reason_source"] == "template" and len(res["outfits"]) == 3 and res["feedback"] == []
    assert llm.prompts["stylist"] == []          # no "why?" asked: no stylist call

    r2 = api.post(f"{API}/{body['thread_id']}/refine", headers=H, json={"message": "more formal"})
    assert r2.status_code == 200, r2.text
    assert r2.json()["thread_id"] == body["thread_id"]
    assert closet_db.recommendation_requests.count_documents({"thread_id": body["thread_id"]}) == 2


def test_refine_other_users_thread_is_404(api, llm):
    r = api.post(f"{API}/recommend", headers=H, json={"occasion": "work"})
    thread = r.json()["thread_id"]
    assert api.post(f"{API}/{thread}/refine", headers={"X-User-Id": "user_2"}, json={"message": "x"}).status_code == 404
    assert api.post(f"{API}/thr_nope/refine", headers=H, json={"message": "x"}).status_code == 404


def test_recommend_needs_message_or_occasion(api):
    assert api.post(f"{API}/recommend", headers=H, json={}).status_code == 422


def test_graph_crash_is_502(api, monkeypatch):
    from ai_agent.api.routes import outfits
    monkeypatch.setattr(outfits, "run_outfit_graph", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    assert api.post(f"{API}/recommend", headers=H, json={"message": "hi"}).status_code == 502
