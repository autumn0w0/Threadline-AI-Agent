"""Polyvore compatibility eval (evals/compat_eval.py): colour tagger, tag sources, label parsing, run."""
import json

import pytest

pytest.importorskip("numpy")
PIL = pytest.importorskip("PIL")
from PIL import Image  # noqa: E402

from evals import compat_eval as ce  # noqa: E402


def _product_shot(path, rgb, box=(20, 20, 80, 90)):
    img = Image.new("RGB", (100, 110), (255, 255, 255))
    img.paste(Image.new("RGB", (box[2] - box[0], box[3] - box[1]), rgb), box[:2])
    img.save(path)
    return path


def test_pixel_colors_reads_the_garment_not_the_white_background(tmp_path):
    assert ce.pixel_colors(_product_shot(tmp_path / "red.jpg", (200, 30, 40)))[0] == ["red"]
    assert ce.pixel_colors(_product_shot(tmp_path / "navy.jpg", (30, 40, 80)))[0] == ["navy"]
    assert ce.pixel_colors(_product_shot(tmp_path / "pink.jpg", (225, 45, 128)))[0] == ["pink"]


def test_white_item_on_white_is_white(tmp_path):
    path = tmp_path / "blank.jpg"
    Image.new("RGB", (100, 100), (252, 252, 252)).save(path)
    assert ce.pixel_colors(path)[0] == ["white"]


def test_attributes_by_source():
    rec = {"pixels": {"colors": ["grey"]},
           "labels": {"formality": "casual", "pattern": "solid", "style": ["minimalist"], "colors": ["navy"]}}
    assert ce.attributes(rec, "labels") == {"colors": ["navy"], "pattern": "solid",
                                            "formality": "casual", "style": ["minimalist"]}
    assert ce.attributes(rec, "pixels") == {"colors": ["navy"]}      # a hand colour fix wins
    assert ce.attributes({"pixels": {"colors": ["red"]}}, "labels") is None   # untagged
    assert ce.attributes(rec, "gemini") is None


@pytest.fixture
def tiny_eval(tmp_path, monkeypatch):
    """Four outfits in a temp data dir: the evals' files are never touched."""
    monkeypatch.setattr(ce, "SAMPLE_FILE", tmp_path / "sample.jsonl")
    monkeypatch.setattr(ce, "TAGS_FILE", tmp_path / "tags.jsonl")
    monkeypatch.setattr(ce, "REPORTS", tmp_path / "reports")
    monkeypatch.setattr(ce, "WORK", tmp_path / "work")
    looks = [("formal", "black", "glam"), ("casual", "white", "streetwear"),
             ("business", "grey", "classic"), ("athletic", "blue", "sporty")]
    outfits, tags = [], {}
    for n, (formality, color, style) in enumerate(looks):
        items = []
        for cat in ("top", "bottom", "footwear"):
            key = f"{n}_{cat}"
            items.append({"item_key": key, "category": cat, "polyvore_category": cat, "path": ""})
            tags[key] = {"item_key": key, "category": cat, "pixels": {"colors": [color]},
                         "labels": {"formality": formality, "pattern": "solid", "style": [style]}}
        outfits.append({"outfit_id": str(n), "template": "top+bottom+shoes", "items": items})
    ce.write_jsonl(ce.SAMPLE_FILE, outfits)
    ce.save_tags(tags)
    return tmp_path


def test_run_ranks_consistent_outfits_above_swaps(tiny_eval):
    args = type("A", (), {"source": "labels", "negatives": 3, "seed": 7})()
    assert ce.cmd_run(args) == 0
    report = json.loads(next((tiny_eval / "reports").glob("compat-labels-*.json")).read_text())
    assert report["outfits"] == 4
    # every swap brings in a piece of another formality and style: the real outfit must win
    assert report["pairwise"] == 1.0
    assert report["fitb"] == 1.0


def test_apply_labels_parses_codes_and_reports_bad_lines(tiny_eval, tmp_path):
    sheets = ce.WORK / "sheets"
    sheets.mkdir(parents=True)
    (sheets / "index.json").write_text(json.dumps({"01": ["0_top", "0_bottom"]}))
    labels = tmp_path / "labels.txt"
    labels.write_text("# comment\n1,1,S,st,preppy+classic,navy+white\n1,2,X,s,classic\n")
    args = type("A", (), {"file": str(labels)})()
    assert ce.cmd_apply_labels(args) == 1          # the second line has a bad formality code
    tag = ce.load_tags()["0_top"]["labels"]
    assert tag == {"formality": "smart casual", "pattern": "striped",
                   "style": ["preppy", "classic"], "colors": ["navy", "white"]}
