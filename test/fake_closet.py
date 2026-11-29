"""A small fake closet shared by the outfit tests."""
from datetime import datetime, timezone


def item(item_id, category, type_, colors, formality, *, pattern="solid", style=(), seasons=(), name=None,
         user_id="user_1", times_worn=0):
    return {
        "_id": item_id, "user_id": user_id, "category": category, "type": type_,
        "name": name or f"{colors[0]} {type_}", "description": None,
        "image_ref": f"closet/{user_id}/{item_id}.png",
        "attributes": {"colors": list(colors), "material": None, "pattern": pattern, "style": list(style),
                       "formality": formality, "seasons": list(seasons)},
        "confidence": {}, "user_edited": [], "times_worn": times_worn, "last_worn_at": None,
        "created_at": datetime(2026, 11, 1, tzinfo=timezone.utc), "updated_at": None,
    }


CLOSET = [
    item("itm_white_oxford", "top", "oxford shirt", ["white"], "smart casual", style=["classic"]),
    item("itm_navy_tee", "top", "t-shirt", ["navy"], "casual", style=["minimalist"]),
    item("itm_red_floral", "top", "blouse", ["red"], "smart casual", pattern="floral", style=["romantic"]),
    item("itm_hoodie", "top", "hoodie", ["grey"], "lounge", style=["sporty"], seasons=["autumn", "winter"]),
    item("itm_chinos", "bottom", "chinos", ["beige"], "smart casual", style=["classic"]),
    item("itm_jeans", "bottom", "jeans", ["blue"], "casual", style=["minimalist", "classic"]),
    item("itm_joggers", "bottom", "joggers", ["black"], "athletic", style=["sporty"]),
    item("itm_pink_skirt", "bottom", "skirt", ["pink"], "smart casual", pattern="checked", style=["romantic"]),
    item("itm_loafers", "footwear", "loafers", ["brown"], "smart casual", style=["classic"]),
    item("itm_sneakers", "footwear", "sneakers", ["white"], "casual", style=["minimalist"]),
    item("itm_black_dress", "dress", "slip dress", ["black"], "formal", style=["minimalist"]),
    item("itm_blazer", "outerwear", "blazer", ["navy"], "business", style=["classic"]),
    item("itm_parka", "outerwear", "parka", ["olive"], "casual", style=["sporty"], seasons=["winter"]),
    item("itm_belt", "accessory", "belt", ["brown"], "smart casual", style=["classic"]),
]
