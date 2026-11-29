"""
Controlled vocabulary for closet items, plus helpers that map free-form
labels (from the vision model or the user) onto it.

Keep CATEGORIES in sync with the MongoDB validator in pipelines/db_creation.py.
"""
from typing import Iterable, Literal

CATEGORIES = ["top", "bottom", "outerwear", "footwear", "dress", "accessory"]
Category = Literal["top", "bottom", "outerwear", "footwear", "dress", "accessory"]

CATEGORY_ALIASES = {
    "dress shoes": "footwear", "dress shoe": "footwear", "dress boots": "footwear", "dress shirt": "top",
    "dress pants": "bottom", "dress trousers": "bottom",
    "shirt": "top", "t-shirt": "top", "tshirt": "top", "tee": "top", "blouse": "top",
    "sweater": "top", "jumper": "top", "hoodie": "top", "sweatshirt": "top",
    "polo": "top", "tank top": "top", "cardigan": "top", "tops": "top",
    "pants": "bottom", "trousers": "bottom", "jeans": "bottom", "shorts": "bottom",
    "skirt": "bottom", "leggings": "bottom", "bottoms": "bottom", "joggers": "bottom",
    "jacket": "outerwear", "coat": "outerwear", "blazer": "outerwear", "parka": "outerwear",
    "vest": "outerwear", "gilet": "outerwear",
    "shoes": "footwear", "shoe": "footwear", "sneakers": "footwear", "boots": "footwear",
    "sandals": "footwear", "heels": "footwear", "loafers": "footwear", "trainers": "footwear",
    "dresses": "dress", "gown": "dress", "jumpsuit": "dress", "romper": "dress",
    "bag": "accessory", "hat": "accessory", "cap": "accessory", "belt": "accessory",
    "scarf": "accessory", "watch": "accessory", "jewelry": "accessory", "jewellery": "accessory",
    "sunglasses": "accessory", "tie": "accessory", "accessories": "accessory",
}

COLORS = [
    "black", "white", "grey", "beige", "cream", "brown", "tan", "khaki", "navy",
    "blue", "light blue", "teal", "green", "olive", "red", "burgundy", "pink",
    "purple", "yellow", "orange", "gold", "silver", "multicolor",
]

COLOR_ALIASES = {
    "gray": "grey", "charcoal": "grey", "silver grey": "grey", "heather grey": "grey",
    "off-white": "cream", "off white": "cream", "ivory": "cream", "ecru": "cream",
    "camel": "tan", "sand": "beige", "nude": "beige", "taupe": "beige", "stone": "beige",
    "chocolate": "brown", "rust": "orange", "coral": "orange", "mustard": "yellow",
    "navy blue": "navy", "dark blue": "navy", "denim": "blue", "royal blue": "blue",
    "cobalt": "blue", "sky blue": "light blue", "baby blue": "light blue",
    "turquoise": "teal", "mint": "green", "emerald": "green", "forest green": "green",
    "sage": "olive", "army green": "olive", "khaki green": "olive",
    "maroon": "burgundy", "wine": "burgundy", "oxblood": "burgundy",
    "crimson": "red", "scarlet": "red", "blush": "pink", "fuchsia": "pink", "magenta": "pink",
    "lavender": "purple", "lilac": "purple", "violet": "purple", "plum": "purple",
    "multi": "multicolor", "multicolour": "multicolor", "multi-color": "multicolor",
}

PATTERNS = [
    "solid", "striped", "checked", "plaid", "floral", "polka dot", "graphic",
    "animal print", "camouflage", "geometric", "abstract", "other",
]
PATTERN_ALIASES = {
    "plain": "solid", "none": "solid", "stripes": "striped", "stripe": "striped",
    "check": "checked", "gingham": "checked", "houndstooth": "checked", "tartan": "plaid",
    "polka dots": "polka dot", "dots": "polka dot", "print": "graphic", "logo": "graphic",
    "leopard": "animal print", "zebra": "animal print", "snake": "animal print", "camo": "camouflage",
}

FORMALITY = ["athletic", "lounge", "casual", "smart casual", "business", "formal"]
FORMALITY_ALIASES = {
    "sporty": "athletic", "sportswear": "athletic", "activewear": "athletic",
    "loungewear": "lounge", "smart-casual": "smart casual", "business casual": "smart casual",
    "office": "business", "black tie": "formal", "evening": "formal",
}

SEASONS = ["spring", "summer", "autumn", "winter"]
SEASON_ALIASES = {"fall": "autumn"}
ALL_SEASONS_WORDS = {"all", "all season", "all-season", "all seasons", "year-round", "year round"}


def _clean(value: str | None) -> str:
    return " ".join((value or "").strip().lower().replace("_", " ").split())


def normalize_category(value: str | None) -> str | None:
    v = _clean(value)
    if v in CATEGORIES:
        return v
    return CATEGORY_ALIASES.get(v)


def normalize_color(value: str | None) -> str | None:
    v = _clean(value)
    if not v:
        return None
    if v in COLORS:
        return v
    if v in COLOR_ALIASES:
        return COLOR_ALIASES[v]
    # "dark green" -> "green", "pale pink" -> "pink"
    last = v.split()[-1]
    if last in COLORS:
        return last
    return COLOR_ALIASES.get(last)


def normalize_colors(values: Iterable[str] | None) -> list[str]:
    return _dedupe(normalize_color(v) for v in values or [])


def normalize_pattern(value: str | None) -> str | None:
    v = _clean(value)
    if not v:
        return None
    if v in PATTERNS:
        return v
    return PATTERN_ALIASES.get(v, "other")


def normalize_formality(value: str | None) -> str | None:
    v = _clean(value)
    if v in FORMALITY:
        return v
    return FORMALITY_ALIASES.get(v)


def normalize_seasons(values: Iterable[str] | None) -> list[str]:
    out: list[str] = []
    for raw in values or []:
        v = _clean(raw)
        if v in ALL_SEASONS_WORDS:
            return list(SEASONS)
        out.append(v if v in SEASONS else SEASON_ALIASES.get(v))
    return _dedupe(out)


def normalize_labels(values: Iterable[str] | None) -> list[str]:
    """Free-form tags such as style ("minimalist", "streetwear"): lowercase + dedupe."""
    return _dedupe(_clean(v) or None for v in values or [])


def _dedupe(values: Iterable[str | None]) -> list[str]:
    seen: list[str] = []
    for v in values:
        if v and v not in seen:
            seen.append(v)
    return seen
