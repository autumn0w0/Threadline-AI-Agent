"""Pydantic models shared by the API, pipelines and LLM calls."""
from datetime import datetime

from pydantic import BaseModel, Field, field_validator

from data.taxonomy import (
    Category, normalize_category, normalize_colors, normalize_formality,
    normalize_labels, normalize_pattern, normalize_seasons,
)

# Fields whose edits we track in closet_items.user_edited
TOP_LEVEL_FIELDS = ["category", "type", "name", "description"]
ATTRIBUTE_FIELDS = ["colors", "material", "pattern", "style", "formality", "seasons"]


# ---------------------------------------------------------------------------
# Garment attributes (shape matches closet_items.attributes in MongoDB)
# ---------------------------------------------------------------------------
class ItemAttributes(BaseModel):
    colors: list[str] = Field(default_factory=list)
    material: str | None = None
    pattern: str | None = None
    style: list[str] = Field(default_factory=list)
    formality: str | None = None
    seasons: list[str] = Field(default_factory=list)

    @field_validator("colors", mode="before")
    @classmethod
    def _colors(cls, v):
        return normalize_colors(v)

    @field_validator("pattern", mode="before")
    @classmethod
    def _pattern(cls, v):
        return normalize_pattern(v)

    @field_validator("formality", mode="before")
    @classmethod
    def _formality(cls, v):
        return normalize_formality(v)

    @field_validator("seasons", mode="before")
    @classmethod
    def _seasons(cls, v):
        return normalize_seasons(v)

    @field_validator("style", mode="before")
    @classmethod
    def _style(cls, v):
        return normalize_labels(v)

    @field_validator("material", mode="before")
    @classmethod
    def _material(cls, v):
        return v.strip().lower() or None if isinstance(v, str) else v


class GarmentSuggestion(BaseModel):
    """AI-proposed details for one garment photo, after validation/normalization."""
    is_garment: bool = True
    category: Category | None = None
    type: str | None = None
    name: str | None = None
    description: str | None = None
    attributes: ItemAttributes = Field(default_factory=ItemAttributes)
    confidence: dict[str, float] = Field(default_factory=dict)
    low_confidence_fields: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Closet API
# ---------------------------------------------------------------------------
class UploadUrlRequest(BaseModel):
    content_type: str = Field(examples=["image/jpeg"])


class UploadUrlResponse(BaseModel):
    item_id: str
    image_ref: str
    upload_url: str
    expires_in: int
    required_headers: dict[str, str]


class AnalyzeRequest(BaseModel):
    image_ref: str


class AnalyzeResponse(BaseModel):
    item_id: str
    image_ref: str
    suggestion: GarmentSuggestion


class _ItemFields(BaseModel):
    @field_validator("category", mode="before", check_fields=False)
    @classmethod
    def _category(cls, v):
        return normalize_category(v) or v  # unknown values fall through to the Literal check

    @field_validator("type", mode="before", check_fields=False)
    @classmethod
    def _type(cls, v):
        return v.strip().lower() if isinstance(v, str) else v


class ClosetItemCreate(_ItemFields):
    item_id: str
    image_ref: str
    category: Category
    type: str = Field(min_length=1, max_length=60)
    name: str | None = Field(default=None, max_length=120)
    description: str | None = Field(default=None, max_length=1000)
    attributes: ItemAttributes = Field(default_factory=ItemAttributes)


class ClosetItemUpdate(_ItemFields):
    category: Category | None = None
    type: str | None = Field(default=None, min_length=1, max_length=60)
    name: str | None = Field(default=None, max_length=120)
    description: str | None = Field(default=None, max_length=1000)
    attributes: ItemAttributes | None = None


class ClosetItemOut(BaseModel):
    item_id: str
    user_id: str
    category: str
    type: str
    name: str | None = None
    description: str | None = None
    image_ref: str
    image_url: str | None = None
    attributes: ItemAttributes = Field(default_factory=ItemAttributes)
    confidence: dict[str, float] = Field(default_factory=dict)
    user_edited: list[str] = Field(default_factory=list)
    times_worn: int = 0
    last_worn_at: datetime | None = None
    created_at: datetime
    updated_at: datetime | None = None


class ClosetItemList(BaseModel):
    items: list[ClosetItemOut]
    total: int


# ---------------------------------------------------------------------------
# Recommendations (next step)
# ---------------------------------------------------------------------------
class OutfitRequest(BaseModel):
    occasion: str | None = None
    style_preferences: list[str] = Field(default_factory=list)
    weather_context: str | None = None
    limit: int = Field(default=3, ge=1, le=10)
