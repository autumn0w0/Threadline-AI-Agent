"""
Single place that loads prompt templates from the top-level prompts/ folder.

Usage:
    from helper.llm.prompts import render_prompt
    text = render_prompt("closet/garment_analysis.jinja", categories=[...])

StrictUndefined makes a missing variable raise an error instead of silently
rendering an empty string into the prompt.
"""
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined

PROMPTS_DIR = Path(__file__).resolve().parents[2] / "prompts"

prompt_env = Environment(
    loader=FileSystemLoader(str(PROMPTS_DIR)),
    undefined=StrictUndefined,
    trim_blocks=True,
    lstrip_blocks=True,
    keep_trailing_newline=False,
)


def render_prompt(template_name: str, **variables) -> str:
    """Render prompts/<template_name> with the given variables."""
    return prompt_env.get_template(template_name).render(**variables).strip()
