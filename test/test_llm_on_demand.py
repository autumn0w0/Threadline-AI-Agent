"""LLM on demand (docs/recommendation_engine.md step 1): template reasons by default, stylist on request,
chips skip the parser."""
from test_outfit_graph import API, H, ScriptedLLM, api, closet_db, graph, llm, run  # noqa: F401  (fixtures)
from ai_agent.agents.outfit_graph import StylistOutput, run_outfit_graph
from data.schemas import OutfitRequest, RecommendRequest


def test_default_recommend_makes_one_parser_call_and_no_stylist_call(api, closet_db, llm):
    llm.parse.append(OutfitRequest(occasion="dinner", formality="smart casual"))
    body = api.post(f"{API}/recommend", headers=H, json={"message": "Dinner on Friday"}).json()
    assert body["reason_source"] == "template" and body["parse_source"] == "llm"
    assert all(o["summary"] and o["reasons"] for o in body["outfits"])
    assert len(llm.prompts["parse"]) == 1 and llm.prompts["stylist"] == []
    res = closet_db.recommendation_results.find_one({"_id": body["result_id"]})
    assert res["explain"] is False and res["parse_source"] == "llm"


def test_chips_only_make_no_llm_call(api, closet_db, llm):
    r = api.post(f"{API}/recommend", headers=H,
                 json={"occasion": "office", "formality": "smart casual", "weather_context": "rainy"})
    body = r.json()
    assert r.status_code == 200, r.text
    assert body["parse_source"] == "structured" and body["reason_source"] == "template"
    assert body["request"]["formality"] == "smart casual" and body["request"]["needs_outerwear"] is True
    assert body["request"]["occasion"] == "office" and body["outfits"]
    assert llm.prompts == {"parse": [], "stylist": []}


def test_structured_reads_dress_code_from_occasion_and_ignores_it_with_a_message():
    assert RecommendRequest(occasion="smart casual dinner").structured()["formality"] == "smart casual"
    assert RecommendRequest(season="winter").structured()["season"] == "winter"
    assert RecommendRequest(message="dinner", formality="formal").structured() is None


def test_explain_true_runs_the_stylist(api, llm):
    body = api.post(f"{API}/recommend", headers=H, json={"occasion": "work", "explain": True}).json()
    assert body["reason_source"] == "llm" and len(llm.prompts["stylist"]) == 1 and llm.prompts["parse"] == []


def test_refine_defaults_to_template_reasons(api, llm):
    thread = api.post(f"{API}/recommend", headers=H, json={"occasion": "work"}).json()["thread_id"]
    r = api.post(f"{API}/{thread}/refine", headers=H, json={"message": "more formal"}).json()
    assert r["reason_source"] == "template" and r["parse_source"] == "llm" and llm.prompts["stylist"] == []


def test_explain_endpoint_calls_the_stylist_once_and_stores_it(api, closet_db, llm):
    body = api.post(f"{API}/recommend", headers=H, json={"occasion": "work"}).json()
    url = f"{API}/results/{body['result_id']}/explain"
    r = api.post(url, headers=H)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["reason_source"] == "llm" and len(out["outfits"]) == len(body["outfits"])
    assert out["outfits"][0]["summary"] == "Easy smart look"
    res = closet_db.recommendation_results.find_one({"_id": body["result_id"]})
    assert res["reason_source"] == "llm" and res["outfits"][0]["summary"] == "Easy smart look"
    # asked again: stored answer, no new call
    assert api.post(url, headers=H).json() == out and len(llm.prompts["stylist"]) == 1


def test_explain_endpoint_falls_back_to_template_and_is_owner_only(api, closet_db, llm):
    body = api.post(f"{API}/recommend", headers=H, json={"occasion": "work"}).json()
    url = f"{API}/results/{body['result_id']}/explain"
    assert api.post(url, headers={"X-User-Id": "user_2"}).status_code == 404
    assert api.post(f"{API}/results/res_nope/explain", headers=H).status_code == 404
    llm.stylist += [RuntimeError("quota"), RuntimeError("quota")]
    out = api.post(url, headers=H).json()
    assert out["reason_source"] == "template" and all(o["reasons"] for o in out["outfits"])
    res = closet_db.recommendation_results.find_one({"_id": body["result_id"]})
    assert res["reason_source"] == "template" and res["grounding_errors"]


def test_explain_skips_outfits_with_deleted_items(api, closet_db, llm):
    body = api.post(f"{API}/recommend", headers=H, json={"occasion": "work"}).json()
    gone = body["outfits"][0]["items"][0]["item_id"]
    closet_db.closet_items.delete_one({"_id": gone})
    out = api.post(f"{API}/results/{body['result_id']}/explain", headers=H).json()
    assert out["reason_source"] == "template"            # not every outfit could be explained
    assert gone not in llm.prompts["stylist"][0]


def test_graph_explain_false_skips_stylist(graph, closet_db, llm):
    state = run_outfit_graph(graph, db=closet_db, user_id="user_1", thread_id="thr_x", message="casual",
                             explain=False)
    assert state["reason_source"] == "template" and state["outfits"] and llm.prompts["stylist"] == []
    # the flag is per turn: the next turn on the thread can ask for the stylist
    state = run_outfit_graph(graph, db=closet_db, user_id="user_1", thread_id="thr_x", message="more formal",
                             refine=True, explain=True)
    assert state["reason_source"] == "llm" and len(llm.prompts["stylist"]) == 1
