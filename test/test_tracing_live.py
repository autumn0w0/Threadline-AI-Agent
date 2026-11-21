"""Tracing with a real Langfuse callback handler (no server: nothing is exported)."""
import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda
from langfuse._client.span import LangfuseObservationWrapper

from helper import observability
from helper.settings import settings


class FakePrompt:
    """Stands in for a Langfuse TextPromptClient."""
    name, version, is_fallback = "closet/garment_analysis", 7, False


@pytest.fixture
def tracing_on(monkeypatch):
    monkeypatch.setattr(settings, "langfuse_enabled", True)
    monkeypatch.setattr(settings, "langfuse_public_key", "pk-lf-test")
    monkeypatch.setattr(settings, "langfuse_secret_key", "sk-lf-test")
    monkeypatch.setattr(settings, "langfuse_host", "http://127.0.0.1:9")  # nothing listens here
    monkeypatch.setattr(observability, "_client", None)
    yield
    if observability._client is not None:
        observability._client.shutdown()
    observability._client = None


def test_generation_is_linked_to_prompt_version(tracing_on, monkeypatch):
    """The prompt set on the build_messages step must reach the LLM generation (same shape as analyze_garment)."""
    seen = []
    original = LangfuseObservationWrapper.start_observation

    def spy(self, *args, **kwargs):
        if kwargs.get("as_type") == "generation":
            seen.append(kwargs.get("prompt"))
        return original(self, *args, **kwargs)

    monkeypatch.setattr(LangfuseObservationWrapper, "start_observation", spy)

    prompt = FakePrompt()
    chain = RunnableLambda(lambda _: "hi").with_config(
        run_name="build_messages", metadata={"langfuse_prompt": prompt}
    ) | GenericFakeChatModel(messages=iter([AIMessage(content="ok")]))

    config = observability.trace_config("closet_analyze", user_id="u1")
    assert config["callbacks"], "tracing should be on"
    assert chain.invoke({}, config=config).content == "ok"
    assert seen == [prompt]
