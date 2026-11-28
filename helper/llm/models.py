"""
LangChain chat models built from helper/llm/config.yml.

Every new LLM call in the app should come from here, so it supports tool
calling / structured output and is traced by Langfuse (see helper/observability.py).

    from helper.llm.models import get_llm, get_vision_llm

    llm = get_llm()                              # Gemini, falls back to Cohere
    parsed = get_llm(structured=MySchema).invoke(messages, config=trace_config("my_flow"))
    vision = get_vision_llm(structured=VisionGarment)   # Gemini only (Cohere has no vision)

The old helper/llm/call_llm.py still works until everything has moved over.
"""
from pathlib import Path
from typing import Any

import yaml
from langchain_core.language_models import BaseChatModel
from langchain_core.runnables import Runnable
from pydantic import BaseModel

from helper.logger import get_logger

logger = get_logger(__name__)

with open(Path(__file__).parent / "config.yml") as f:
    CONFIG: dict[str, Any] = yaml.safe_load(f)

ROLES = {"primary": "primaryLlm", "fallback": "fallbackLlm", "vision": "visionLlm"}


def build_chat_model(cfg: dict[str, Any], **overrides: Any) -> BaseChatModel:
    """Turn one config.yml block into a LangChain chat model. API keys come from the environment."""
    kind = cfg["modelType"].lower()
    params = {
        "model": cfg["modelName"],
        "temperature": cfg.get("temperature"),
        "max_tokens": cfg.get("max_tokens"),
    }
    params.update({k: v for k, v in overrides.items() if v is not None})

    if kind == "gemini":
        from langchain_google_genai import ChatGoogleGenerativeAI  # reads GOOGLE_API_KEY
        return ChatGoogleGenerativeAI(max_retries=2, **params)
    if kind == "cohere":
        from langchain_cohere import ChatCohere  # reads COHERE_API_KEY
        params.pop("max_tokens", None)  # ChatCohere has no max_tokens field
        return ChatCohere(**params)
    raise ValueError(f"Model type '{kind}' is not supported by the LangChain factory yet")


def get_chat_model(role: str = "primary", **overrides: Any) -> BaseChatModel:
    """The raw chat model for a role: 'primary', 'fallback' or 'vision'."""
    if role not in ROLES:
        raise ValueError(f"Unknown LLM role '{role}', expected one of {list(ROLES)}")
    return build_chat_model(CONFIG[ROLES[role]], **overrides)


def _with_schema(model: BaseChatModel, role: str, schema: type[BaseModel] | None) -> Runnable:
    if schema is None:
        return model
    if CONFIG[ROLES[role]]["modelType"].lower() == "gemini":
        # Gemini's native JSON schema mode; more reliable than tool calling for extraction
        return model.with_structured_output(schema, method="json_schema")
    return model.with_structured_output(schema)


def get_llm(
    *,
    structured: type[BaseModel] | None = None,
    with_fallback: bool = True,
    **overrides: Any,
) -> Runnable:
    """
    Main text LLM. Returns a Runnable: call .invoke(messages, config=trace_config(...)).

    structured: a Pydantic model -> .invoke() returns an instance of it.
    with_fallback: if the primary model errors, the fallback model is tried.
    overrides: e.g. temperature=0.2, applied to both models.
    """
    primary = _with_schema(get_chat_model("primary", **overrides), "primary", structured)
    if not with_fallback:
        return primary
    fallback = _with_schema(get_chat_model("fallback", **overrides), "fallback", structured)
    return primary.with_fallbacks([fallback])


def get_vision_llm(*, structured: type[BaseModel] | None = None, **overrides: Any) -> Runnable:
    """Image-capable model (no fallback: the fallback provider has no vision model)."""
    return _with_schema(get_chat_model("vision", **overrides), "vision", structured)
