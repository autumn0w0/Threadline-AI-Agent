"""
Image + prompt -> structured JSON, using Gemini via the google-genai SDK.

The response is constrained to a Pydantic schema, so callers get a validated
object back instead of free text.
"""
import os
from pathlib import Path
from typing import TypeVar

import yaml
from google import genai
from google.genai import types
from pydantic import BaseModel

from helper.logger import get_logger

logger = get_logger(__name__)

with open(Path(__file__).parent / "config.yml") as f:
    VISION_CONFIG = yaml.safe_load(f)["visionLlm"]

T = TypeVar("T", bound=BaseModel)
_client: genai.Client | None = None


def _get_client() -> genai.Client:
    global _client
    if _client is None:
        api_key = os.getenv("GOOGLE_API_KEY")
        if not api_key:
            raise RuntimeError("GOOGLE_API_KEY is not set")
        _client = genai.Client(api_key=api_key)
    return _client


def extract_from_image(image: bytes, mime_type: str, prompt: str, schema: type[T]) -> T:
    """Send one image with instructions and return the reply parsed into `schema`."""
    response = _get_client().models.generate_content(
        model=VISION_CONFIG["modelName"],
        contents=[types.Part.from_bytes(data=image, mime_type=mime_type), prompt],
        config=types.GenerateContentConfig(
            temperature=VISION_CONFIG.get("temperature", 0.2),
            max_output_tokens=VISION_CONFIG.get("max_tokens", 1024),
            response_mime_type="application/json",
            response_schema=schema,
        ),
    )
    if isinstance(response.parsed, schema):
        return response.parsed
    # SDK could not parse it for us; validate the raw JSON ourselves
    return schema.model_validate_json(response.text or "")
