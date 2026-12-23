"""
Single place that loads prompt templates.

The .jinja files in prompts/ are the source of truth. scripts/sync_prompts.py
pushes them to Langfuse as versioned prompts. At runtime load_prompt() takes the
version labelled `production` from Langfuse (so each trace shows which prompt
version ran) and falls back to the local file when Langfuse is off or unreachable.

    from helper.llm.prompts import load_prompt, render_prompt

    p = load_prompt("closet/garment_analysis.jinja", categories=[...])
    p.text            # rendered prompt
    p.link_metadata   # pass as run metadata so Langfuse links the generation to the prompt version

    render_prompt("closet/garment_analysis.jinja", ...)  # local file only, returns str
    prompt_chain(p, llm).invoke({}, config=...)          # prompt -> llm, prompt version linked in the trace

StrictUndefined makes a missing variable raise an error instead of silently
rendering an empty string into the prompt.
"""
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, StrictUndefined
from langchain_core.messages import BaseMessage, HumanMessage
from langchain_core.runnables import Runnable, RunnableLambda

from helper.logger import get_logger

logger = get_logger(__name__)

PROMPTS_DIR = Path(__file__).resolve().parents[2] / "prompts"
PROMPT_CACHE_SECONDS = 300

prompt_env = Environment(
    loader=FileSystemLoader(str(PROMPTS_DIR)),
    undefined=StrictUndefined,
    trim_blocks=True,
    lstrip_blocks=True,
    keep_trailing_newline=False,
)


def langfuse_name(template_name: str) -> str:
    """'closet/garment_analysis.jinja' -> 'closet/garment_analysis'"""
    return template_name.removesuffix(".jinja")


def local_source(template_name: str) -> str:
    return (PROMPTS_DIR / template_name).read_text(encoding="utf-8")


def render_prompt(template_name: str, **variables) -> str:
    """Render prompts/<template_name> from the local file."""
    return prompt_env.get_template(template_name).render(**variables).strip()


@dataclass
class LoadedPrompt:
    text: str
    version: int | None = None          # Langfuse version, None = local file
    link_metadata: dict[str, Any] = field(default_factory=dict)


def load_prompt(template_name: str, **variables) -> LoadedPrompt:
    """Render a prompt, preferring the Langfuse `production` version."""
    from helper.observability import get_langfuse
    from helper.settings import settings

    client = get_langfuse()
    if client is None:
        return LoadedPrompt(text=render_prompt(template_name, **variables))

    try:
        lf_prompt = client.get_prompt(
            langfuse_name(template_name),
            type="text",
            label=settings.langfuse_prompt_label,
            cache_ttl_seconds=PROMPT_CACHE_SECONDS,
            fallback=local_source(template_name),
        )
        text = prompt_env.from_string(lf_prompt.prompt).render(**variables).strip()
        if lf_prompt.is_fallback:
            return LoadedPrompt(text=text)
        return LoadedPrompt(text=text, version=lf_prompt.version, link_metadata={"langfuse_prompt": lf_prompt})
    except Exception as e:  # never let prompt management take the feature down
        logger.warning(f"Langfuse prompt '{template_name}' unavailable, using local file: {e}")
        return LoadedPrompt(text=render_prompt(template_name, **variables))


def prompt_chain(prompt: LoadedPrompt, llm: Runnable,
                 messages: Callable[[], list[BaseMessage]] | None = None) -> Runnable:
    """
    prompt -> llm. The "build_messages" step carries the Langfuse prompt reference, so the
    generation after it is linked to that prompt version in the trace. By default the prompt
    text is sent as one user message; pass `messages` to build them yourself (e.g. with a photo).
    """
    build = messages or (lambda: [HumanMessage(content=prompt.text)])
    return RunnableLambda(lambda _: build()).with_config(run_name="build_messages", metadata=prompt.link_metadata) | llm
