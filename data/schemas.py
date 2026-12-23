"""Pydantic models shared by the API, pipelines and LLM calls."""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from data.taxonomy import (
    Category, normalize_category, normalize_color, normalize_colors, normalize_formality,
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


ImageKind = Literal["photo", "product_screenshot", "drawing", "document", "other"]
# Kinds that are never analysed into an item: drawings aren't a real garment, documents may hold personal data
REJECTED_IMAGE_KINDS = ("drawing", "document", "other")


class GarmentSuggestion(BaseModel):
    """AI-proposed details for one garment photo, after validation/normalization."""
    is_garment: bool = True
    image_kind: ImageKind | None = None   # what the photo is; None for suggestions stored before this field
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
# Outfit recommendations (FR-05, FR-06)
# ---------------------------------------------------------------------------
class OutfitRequest(BaseModel):
    """
    What the user asked for, in taxonomy terms. parse_request fills it from free
    text (and the previous turn on refine); the scoring engine reads it.
    """
    occasion: str | None = None
    formality: str | None = None               # one of taxonomy.FORMALITY
    season: str | None = None                  # one of taxonomy.SEASONS
    weather: str | None = None                 # free text, e.g. "cold and rainy"
    needs_outerwear: bool = False
    style_preferences: list[str] = Field(default_factory=list)
    preferred_colors: list[str] = Field(default_factory=list)
    avoid_colors: list[str] = Field(default_factory=list)
    keep_item_ids: list[str] = Field(default_factory=list)      # every outfit must use these
    exclude_item_ids: list[str] = Field(default_factory=list)   # never use these

    @field_validator("formality", mode="before")
    @classmethod
    def _formality(cls, v):
        return normalize_formality(v)

    @field_validator("season", mode="before")
    @classmethod
    def _season(cls, v):
        seasons = normalize_seasons([v]) if isinstance(v, str) and v.strip() else []
        return seasons[0] if len(seasons) == 1 else None

    @field_validator("preferred_colors", "avoid_colors", mode="before")
    @classmethod
    def _colors(cls, v):
        return normalize_colors(v)

    @field_validator("style_preferences", mode="before")
    @classmethod
    def _styles(cls, v):
        return normalize_labels(v)

    @field_validator("keep_item_ids", "exclude_item_ids", mode="before")
    @classmethod
    def _ids(cls, v):
        return list(dict.fromkeys(i.strip() for i in v or [] if isinstance(i, str) and i.strip()))

    @field_validator("occasion", "weather", mode="before")
    @classmethod
    def _text(cls, v):
        return v.strip() or None if isinstance(v, str) else v


class RecommendRequest(BaseModel):
    message: str | None = Field(default=None, max_length=1000, examples=["Dinner with friends on Friday, smart casual"])
    occasion: str | None = Field(default=None, max_length=120)
    weather_context: str | None = Field(default=None, max_length=200)
    style_preferences: list[str] = Field(default_factory=list, max_length=10)
    formality: str | None = Field(default=None, max_length=40, examples=["smart casual"])   # dress-code chip
    season: str | None = Field(default=None, max_length=20)
    limit: int = Field(default=3, ge=1, le=5)
    explain: bool = False     # True: the stylist LLM writes the reasons; default: template reasons, no LLM

    @model_validator(mode="after")
    def _needs_something(self):
        if not any((v or "").strip() for v in (self.message, self.occasion, self.formality, self.season)):
            raise ValueError("Send a message, an occasion or a dress code")
        return self

    def structured(self) -> dict | None:
        """
        Chips only (no free text): the OutfitRequest built without the parser LLM. None when there is
        a message, which the LLM has to read. Dress code / season / outerwear are also picked up from
        the occasion and weather text with the keyword parser ("smart casual dinner", "rainy").
        """
        if (self.message or "").strip():
            return None
        from ai_agent.agents.outfit_graph import keyword_request   # avoid an import cycle
        words = keyword_request(" ".join(x for x in (self.occasion, self.weather_context) if x))
        return OutfitRequest(
            occasion=self.occasion, weather=self.weather_context, style_preferences=self.style_preferences,
            formality=self.formality or words.formality, season=self.season or words.season,
            needs_outerwear=words.needs_outerwear,
        ).model_dump()

    def as_text(self) -> str:
        """One line for the parser; structured fields are stated explicitly."""
        parts = [self.message.strip()] if self.message and self.message.strip() else []
        if self.occasion:
            parts.append(f"Occasion: {self.occasion}")
        if self.weather_context:
            parts.append(f"Weather: {self.weather_context}")
        if self.style_preferences:
            parts.append(f"Style: {', '.join(self.style_preferences)}")
        if self.formality:
            parts.append(f"Dress code: {self.formality}")
        if self.season:
            parts.append(f"Season: {self.season}")
        return ". ".join(parts)


class RefineRequest(BaseModel):
    message: str = Field(min_length=1, max_length=1000, examples=["swap the shoes", "make it more formal"])
    limit: int | None = Field(default=None, ge=1, le=5)
    explain: bool = False


class OutfitItemOut(BaseModel):
    item_id: str
    slot: str
    category: str
    type: str
    name: str | None = None
    colors: list[str] = Field(default_factory=list)
    image_url: str | None = None
    owned: bool = True          # False for the found item in a match (FR-08)


class SwapOption(BaseModel):
    slot: str
    item: OutfitItemOut
    score: float


class OutfitOut(BaseModel):
    outfit_id: str
    rank: int
    score: float
    sub_scores: dict[str, float]
    items: list[OutfitItemOut]
    summary: str
    reasons: list[str]
    swaps: list[SwapOption] = Field(default_factory=list)
    missing_slots: list[str] = Field(default_factory=list)


class RecommendationOut(BaseModel):
    thread_id: str
    request_id: str
    result_id: str
    request: OutfitRequest
    outfits: list[OutfitOut]
    reason_source: Literal["llm", "template", "none"]
    parse_source: Literal["llm", "keywords", "structured"] | None = None   # how the request was read
    note: str | None = None
    found_item_id: str | None = None   # set on match threads (FR-08)


class ExplanationOut(BaseModel):
    outfit_id: str
    summary: str
    reasons: list[str]


class ExplainOut(BaseModel):
    """POST /outfits/results/{result_id}/explain: the stylist's reasons ("why this outfit?")."""
    result_id: str
    reason_source: Literal["llm", "template", "none"]
    outfits: list[ExplanationOut]


# ---------------------------------------------------------------------------
# Match an item the user found (FR-08, PRD 6.3)
# ---------------------------------------------------------------------------
class FoundItemOut(BaseModel):
    """An item the user is considering. Not part of the closet; kept so a match thread can be refined."""
    found_item_id: str
    image_ref: str
    image_url: str | None = None
    status: Literal["draft", "confirmed"]
    suggestion: GarmentSuggestion | None = None      # what the AI saw (draft)
    category: str | None = None                      # confirmed by the user
    type: str | None = None
    name: str | None = None
    attributes: ItemAttributes = Field(default_factory=ItemAttributes)
    saved_item_id: str | None = None                 # closet item created by POST /match/{id}/save-to-closet
    created_at: datetime


class MatchRequest(_ItemFields):
    """The user's confirmed details for the found item, plus what they want to wear it for."""
    category: Category
    type: str = Field(min_length=1, max_length=60)
    name: str | None = Field(default=None, max_length=120)
    attributes: ItemAttributes = Field(default_factory=ItemAttributes)
    message: str | None = Field(default=None, max_length=1000, examples=["Would this work for the office?"])
    limit: int = Field(default=3, ge=1, le=5)
    explain: bool = False


# ---------------------------------------------------------------------------
# Chat: one entry point, the router picks the flow (Phase 3)
# ---------------------------------------------------------------------------
Intent = Literal["recommend", "refine", "match", "closet_query", "other"]


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=1000)

    @field_validator("message", mode="before")
    @classmethod
    def _strip(cls, v):
        return v.strip() if isinstance(v, str) else v   # whitespace-only -> "" -> 422
    thread_id: str | None = None         # continue an outfit / match conversation
    found_item_id: str | None = None     # a confirmed found item to match against the closet
    limit: int | None = Field(default=None, ge=1, le=5)
    explain: bool = False


class ClosetAnswer(BaseModel):
    text: str
    total: int
    items: list[OutfitItemOut] = Field(default_factory=list)


class ChatResponse(BaseModel):
    intent: Intent
    route_source: Literal["llm", "rules"]
    text: str                                   # what to show in the chat bubble
    recommendation: RecommendationOut | None = None
    closet: ClosetAnswer | None = None


# ---------------------------------------------------------------------------
# Feedback on a recommendation (FR-07, Phase 4)
# ---------------------------------------------------------------------------
FeedbackAction = Literal["like", "dislike", "save", "wear", "skip", "swap"]


class FeedbackRequest(BaseModel):
    """One user action on one outfit of a result. slot / item_id narrow it to a piece.

    swap: the user picked item_id (an item they own) for slot instead of the suggested piece.
    """
    outfit_id: str = Field(min_length=1, max_length=64)
    action: FeedbackAction
    slot: str | None = Field(default=None, min_length=1, max_length=32)
    item_id: str | None = Field(default=None, min_length=1, max_length=64)

    @model_validator(mode="after")
    def _swap_needs_target(self):
        if self.action == "swap" and not (self.slot and self.item_id):
            raise ValueError("swap needs both slot and item_id")
        return self


class FeedbackOut(BaseModel):
    feedback_id: str
    result_id: str
    outfit_id: str
    action: FeedbackAction
    slot: str | None = None
    item_id: str | None = None
    created_at: datetime


# ---------------------------------------------------------------------------
# User preferences (PRD 10 "User preferences"); every field is optional
# ---------------------------------------------------------------------------
Level = Literal["low", "medium", "high"]
TrendAppetite = Literal["classic", "balanced", "trend_forward"]


def _strict_colors(values):
    """Normalise colours with the taxonomy; unknown words are an error, not silently dropped."""
    values = values or []
    if not isinstance(values, list):
        raise ValueError("must be a list of colours")
    unknown = [v for v in values if not isinstance(v, str) or normalize_color(v) is None]
    if unknown:
        raise ValueError(f"unknown colours: {unknown}")
    return normalize_colors(values)


class Preferences(BaseModel):
    preferred_colors: list[str] = Field(default_factory=list, max_length=20)
    avoid_colors: list[str] = Field(default_factory=list, max_length=20)
    preferred_styles: list[str] = Field(default_factory=list, max_length=20)
    avoid_styles: list[str] = Field(default_factory=list, max_length=20)
    comfort: Level | None = None           # how much comfort outweighs looks
    modesty: Level | None = None           # how much coverage the user wants
    trend_appetite: TrendAppetite | None = None
    locale: str | None = Field(default=None, pattern=r"^[a-z]{2,3}(-[A-Z]{2})?$", examples=["en-GB"])

    @field_validator("preferred_colors", "avoid_colors", mode="before")
    @classmethod
    def _colors(cls, v):
        return _strict_colors(v)

    @field_validator("preferred_styles", "avoid_styles", mode="before")
    @classmethod
    def _styles(cls, v):
        if v is None:
            return []
        if not isinstance(v, list) or not all(isinstance(s, str) and len(s) <= 40 for s in v):
            raise ValueError("must be a list of style labels (max 40 characters each)")
        return normalize_labels(v)

    @model_validator(mode="after")
    def _no_overlap(self):
        for kind, pref, avoid in (("colours", self.preferred_colors, self.avoid_colors),
                                  ("styles", self.preferred_styles, self.avoid_styles)):
            both = sorted(set(pref) & set(avoid))
            if both:
                raise ValueError(f"{kind} both preferred and avoided: {both}")
        return self


class PreferencesOut(Preferences):
    updated_at: datetime | None = None
