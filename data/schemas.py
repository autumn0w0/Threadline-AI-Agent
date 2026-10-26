from pydantic import BaseModel, Field


class GarmentAttributes(BaseModel):
    category: str | None = None
    colors: list[str] = Field(default_factory=list)
    pattern: str | None = None
    style: str | None = None
    formality: str | None = None
    season: list[str] = Field(default_factory=list)
    confidence: dict[str, float] = Field(default_factory=dict)


class OutfitRequest(BaseModel):
    occasion: str | None = None
    style_preferences: list[str] = Field(default_factory=list)
    weather_context: str | None = None
    limit: int = Field(default=3, ge=1, le=10)

