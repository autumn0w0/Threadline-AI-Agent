"""
Langfuse tracing for LangChain / LangGraph runs.

    from helper.observability import trace_config
    llm.invoke(messages, config=trace_config("closet_analyze", user_id=user_id, tags=["closet"]))

Each call with trace_config() becomes one trace in Langfuse with tokens, cost,
latency, the user, the session and the prompt version.

Tracing is off when LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY are missing or
LANGFUSE_ENABLED=false (tests). The app works the same either way.

Photos are never sent to Langfuse: mask_images() replaces image data in every traced
input/output with a short placeholder (a user may upload anything, e.g. an ID document).
"""
import re
from typing import Any

from langchain_core.runnables import RunnableConfig

from helper.logger import get_logger
from helper.settings import settings

logger = get_logger(__name__)

_client = None

IMAGE_KEYS = {"base64", "image_base64"}
DATA_URI = re.compile(r"^data:[\w.+-]+/[\w.+-]+;base64,", re.IGNORECASE)
BASE64_BLOB = re.compile(r"^[A-Za-z0-9+/=\s]{1000,}$")


def _placeholder(value: str) -> str:
    return f"[image removed, {len(value)} chars]"


def mask_images(*, data: Any, **_: Any) -> Any:
    """Langfuse mask: image payloads (base64 fields, data: URIs, long base64 strings) -> placeholder."""
    if isinstance(data, dict):
        return {k: _placeholder(v) if k in IMAGE_KEYS and isinstance(v, str) and len(v) > 100
                else mask_images(data=v) for k, v in data.items()}
    if isinstance(data, (list, tuple)):
        return [mask_images(data=v) for v in data]
    if isinstance(data, str) and (DATA_URI.match(data) or BASE64_BLOB.match(data)):
        return _placeholder(data)
    if isinstance(data, bytes):
        return f"[binary removed, {len(data)} bytes]"
    return data


def tracing_enabled() -> bool:
    return bool(settings.langfuse_enabled and settings.langfuse_public_key and settings.langfuse_secret_key)


def get_langfuse():
    """The shared Langfuse client, or None when tracing is off."""
    global _client
    if not tracing_enabled():
        return None
    if _client is None:
        import os

        from langfuse import Langfuse

        # Langfuse would otherwise upload images it finds in traces as media files *before*
        # mask_images runs; off, so photos never leave our side (read when the client is built).
        os.environ["LANGFUSE_MEDIA_UPLOAD_ENABLED"] = "false"

        _client = Langfuse(
            public_key=settings.langfuse_public_key,
            secret_key=settings.langfuse_secret_key,
            host=settings.langfuse_host,
            environment=settings.app_env,
            mask=mask_images,
        )
        logger.info(f"Langfuse tracing on ({settings.langfuse_host})")
    return _client


def trace_config(
    name: str,
    *,
    user_id: str | None = None,
    session_id: str | None = None,
    tags: list[str] | None = None,
    metadata: dict[str, Any] | None = None,
) -> RunnableConfig:
    """
    RunnableConfig for one traced run.

    name: the flow, e.g. "closet_analyze", "outfit_recommend" (shown as the trace name)
    user_id / session_id: let you filter traces per user and per conversation
    """
    md: dict[str, Any] = dict(metadata or {})
    md["langfuse_trace_name"] = name
    if user_id:
        md["langfuse_user_id"] = user_id
    if session_id:
        md["langfuse_session_id"] = session_id
    all_tags = sorted({f"flow:{name}", f"env:{settings.app_env}", *(tags or [])})
    md["langfuse_tags"] = all_tags

    config: RunnableConfig = {"run_name": name, "metadata": md, "tags": all_tags}
    if get_langfuse() is not None:
        from langfuse.langchain import CallbackHandler

        config["callbacks"] = [CallbackHandler(public_key=settings.langfuse_public_key)]
    return config


def flush() -> None:
    """Send buffered traces. Called on app shutdown; also useful at the end of scripts."""
    if _client is not None:
        _client.flush()
