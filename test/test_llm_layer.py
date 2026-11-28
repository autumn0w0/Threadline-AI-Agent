"""Phase 1: LLM factory, fallback, tracing config, prompt loading, garment analysis chain."""
import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.runnables import RunnableLambda

from helper import observability
from helper.llm import models
from helper.llm.prompts import load_prompt, render_prompt
from pipelines import garment_analysis
from pipelines.garment_analysis import VisionGarment


class BrokenModel(GenericFakeChatModel):
    def _generate(self, *args, **kwargs):
        raise RuntimeError("primary is down")


def fake_reply(text):
    return GenericFakeChatModel(messages=iter([AIMessage(content=text)]))


# --- factory -----------------------------------------------------------------
def test_factory_builds_configured_providers():
    from langchain_cohere import ChatCohere
    from langchain_google_genai import ChatGoogleGenerativeAI

    primary = models.get_chat_model("primary")
    assert isinstance(primary, ChatGoogleGenerativeAI)
    assert primary.model.endswith(models.CONFIG["primaryLlm"]["modelName"])
    assert isinstance(models.get_chat_model("fallback"), ChatCohere)
    assert models.get_chat_model("primary", temperature=0.1).temperature == 0.1


def test_unknown_role_is_rejected():
    with pytest.raises(ValueError):
        models.get_chat_model("nope")


def test_fallback_fires_when_primary_fails(monkeypatch):
    def fake_build(cfg, **_):
        return BrokenModel(messages=iter([])) if cfg is models.CONFIG["primaryLlm"] else fake_reply("from fallback")

    monkeypatch.setattr(models, "build_chat_model", fake_build)
    out = models.get_llm().invoke([HumanMessage(content="hi")])
    assert out.content == "from fallback"


def test_no_fallback_raises(monkeypatch):
    monkeypatch.setattr(models, "build_chat_model", lambda cfg, **_: BrokenModel(messages=iter([])))
    with pytest.raises(RuntimeError):
        models.get_llm(with_fallback=False).invoke([HumanMessage(content="hi")])


# --- tracing -----------------------------------------------------------------
def test_trace_config_carries_user_session_and_tags():
    cfg = observability.trace_config("closet_analyze", user_id="u1", session_id="s1", tags=["closet"])
    md = cfg["metadata"]
    assert md["langfuse_user_id"] == "u1" and md["langfuse_session_id"] == "s1"
    assert md["langfuse_trace_name"] == "closet_analyze"
    assert "flow:closet_analyze" in md["langfuse_tags"] and "closet" in md["langfuse_tags"]
    assert "callbacks" not in cfg  # tracing is off in tests


# --- prompts -----------------------------------------------------------------
def test_load_prompt_uses_local_file_when_tracing_off():
    vars_ = dict(categories=["top"], colors=["red"], patterns=["solid"], formality=["casual"], seasons=["summer"])
    p = load_prompt("closet/garment_analysis.jinja", **vars_)
    assert p.version is None and p.link_metadata == {}
    assert p.text == render_prompt("closet/garment_analysis.jinja", **vars_)


# --- garment analysis chain --------------------------------------------------
def test_analyze_garment_sends_image_and_prompt(monkeypatch):
    seen = {}

    def fake_vision(messages):
        seen["messages"] = messages
        return VisionGarment(is_garment=True, category="top", type="t-shirt", colors=["red"],
                             confidence={"category": 0.9, "type": 0.9, "colors": 0.9})

    monkeypatch.setattr(garment_analysis, "get_vision_llm", lambda **_: RunnableLambda(fake_vision))
    s = garment_analysis.analyze_garment(b"\x89PNG fake", "image/png", user_id="u1")

    assert s.is_garment and s.category == "top" and s.attributes.colors == ["red"]
    blocks = seen["messages"][0].content
    assert blocks[0]["type"] == "image" and blocks[0]["mime_type"] == "image/png"
    assert "outerwear" in blocks[1]["text"]
