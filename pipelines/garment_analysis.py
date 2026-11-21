"""
Garment photo -> GarmentSuggestion.

1. Ask the vision model for structured attributes (VisionGarment schema).
2. Normalize labels onto the taxonomy in data/taxonomy.py.
3. Blank out anything the model was not confident about, so the user fills it
   in instead of trusting a guess (PRD 6.1 step 3).
"""
import base64

from langchain_core.messages import HumanMessage
from langchain_core.runnables import RunnableLambda
from pydantic import BaseModel, Field

from data import taxonomy
from data.schemas import ATTRIBUTE_FIELDS, GarmentSuggestion, ItemAttributes
from helper.llm.models import get_vision_llm
from helper.llm.prompts import LoadedPrompt, load_prompt
from helper.logger import get_logger
from helper.observability import trace_config
from helper.settings import settings

logger = get_logger(__name__)

GARMENT_PROMPT = "closet/garment_analysis.jinja"


# Schema the model must answer in. Kept flat and simple so it works as a
# Gemini response_schema (no dict[str, float]).
class FieldConfidence(BaseModel):
    category: float = 0
    type: float = 0
    colors: float = 0
    material: float = 0
    pattern: float = 0
    style: float = 0
    formality: float = 0
    seasons: float = 0


class VisionGarment(BaseModel):
    is_garment: bool
    category: str | None = None
    type: str | None = None
    name: str | None = None
    description: str | None = None
    colors: list[str] = Field(default_factory=list)
    material: str | None = None
    pattern: str | None = None
    style: list[str] = Field(default_factory=list)
    formality: str | None = None
    seasons: list[str] = Field(default_factory=list)
    confidence: FieldConfidence = Field(default_factory=FieldConfidence)


def load_garment_prompt() -> LoadedPrompt:
    return load_prompt(
        GARMENT_PROMPT,
        categories=taxonomy.CATEGORIES,
        colors=taxonomy.COLORS,
        patterns=taxonomy.PATTERNS,
        formality=taxonomy.FORMALITY,
        seasons=taxonomy.SEASONS,
    )


def build_prompt() -> str:
    return load_garment_prompt().text


def build_messages(image: bytes, mime_type: str, prompt: str) -> list[HumanMessage]:
    """One user message: the photo plus the instructions."""
    return [HumanMessage(content=[
        {"type": "image", "base64": base64.b64encode(image).decode(), "mime_type": mime_type},
        {"type": "text", "text": prompt},
    ])]


def to_suggestion(raw: VisionGarment, min_confidence: float | None = None) -> GarmentSuggestion:
    """Normalize the model's answer and drop low-confidence fields."""
    threshold = settings.min_attribute_confidence if min_confidence is None else min_confidence

    if not raw.is_garment:
        return GarmentSuggestion(is_garment=False)

    confidence = {k: round(max(0.0, min(1.0, v)), 2) for k, v in raw.confidence.model_dump().items()}
    attributes = ItemAttributes(**{f: getattr(raw, f) for f in ATTRIBUTE_FIELDS})
    category = taxonomy.normalize_category(raw.category)
    item_type = (raw.type or "").strip().lower() or None

    low: list[str] = []
    if category is None or confidence["category"] < threshold:
        low.append("category")
        category = None
    if item_type is None or confidence["type"] < threshold:
        low.append("type")
        item_type = None
    for field in ATTRIBUTE_FIELDS:
        if confidence[field] < threshold:
            low.append(field)
            empty = [] if isinstance(getattr(attributes, field), list) else None
            setattr(attributes, field, empty)

    return GarmentSuggestion(
        is_garment=True,
        category=category,
        type=item_type,
        name=(raw.name or "").strip() or None,
        description=(raw.description or "").strip() or None,
        attributes=attributes,
        confidence=confidence,
        low_confidence_fields=low,
    )


def analyze_garment(image: bytes, mime_type: str, *, user_id: str | None = None) -> GarmentSuggestion:
    prompt = load_garment_prompt()
    # The prompt step carries the Langfuse prompt reference, so the generation
    # after it is linked to that prompt version in the trace.
    chain = RunnableLambda(lambda _: build_messages(image, mime_type, prompt.text)).with_config(
        run_name="build_messages", metadata=prompt.link_metadata
    ) | get_vision_llm(structured=VisionGarment)
    raw = chain.invoke(
        {},
        config=trace_config(
            "closet_analyze", user_id=user_id, tags=["closet"],
            metadata={"mime_type": mime_type, "image_bytes": len(image), "prompt_version": prompt.version},
        ),
    )
    suggestion = to_suggestion(raw)
    logger.info(
        f"Garment analysed: is_garment={suggestion.is_garment} category={suggestion.category} "
        f"low_confidence={suggestion.low_confidence_fields}"
    )
    return suggestion
