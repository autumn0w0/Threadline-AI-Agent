from data import taxonomy
from pipelines.garment_analysis import VisionGarment, build_prompt, to_suggestion


def test_taxonomy_normalizers():
    assert taxonomy.normalize_category("Sneakers") == "footwear"
    assert taxonomy.normalize_category("spaceship") is None
    assert taxonomy.normalize_colors(["Navy Blue", "dark green", "Gray", "gray", "glitter"]) == ["navy", "green", "grey"]
    assert taxonomy.normalize_seasons(["Fall", "winter"]) == ["autumn", "winter"]
    assert taxonomy.normalize_seasons(["all-season"]) == taxonomy.SEASONS
    assert taxonomy.normalize_pattern("Stripes") == "striped"
    assert taxonomy.normalize_formality("business casual") == "smart casual"


def test_prompt_renders_vocabulary():
    prompt = build_prompt()
    assert "outerwear" in prompt and "smart casual" in prompt and "{{" not in prompt


def test_low_confidence_fields_are_blanked():
    raw = VisionGarment(
        is_garment=True, category="Jacket", type="Denim Jacket", name="Blue denim jacket",
        colors=["Denim"], material="denim", pattern="plain", style=["Casual", "classic"],
        formality="casual", seasons=["fall", "spring"],
        confidence={"category": 0.95, "type": 0.9, "colors": 0.9, "material": 0.3,
                    "pattern": 0.8, "style": 0.6, "formality": 0.7, "seasons": 0.4},
    )
    s = to_suggestion(raw, min_confidence=0.5)
    assert s.category == "outerwear" and s.type == "denim jacket"
    assert s.attributes.colors == ["blue"] and s.attributes.pattern == "solid"
    assert s.attributes.material is None and s.attributes.seasons == []
    assert set(s.low_confidence_fields) == {"material", "seasons"}


def test_not_a_garment():
    s = to_suggestion(VisionGarment(is_garment=False, category="top"))
    assert s.is_garment is False and s.category is None
