"""
Outfit-compatibility eval on Re-PolyVore (Phase 4, FR-05/FR-07).

Every Polyvore outfit was put together by a person, so a good scorer should rank a real
outfit above the same outfit with one piece swapped for a random item of the same slot.
It needs no user feedback, and the `run` step needs no LLM and no keys.

    python -m evals.compat_eval sample --n 300           # pick outfits -> evals/data/polyvore_sample.jsonl
    python -m evals.compat_eval colors                   # colours from pixels -> evals/data/polyvore_tags.jsonl
    python -m evals.compat_eval sheets                   # contact sheets of untagged items, for labelling
    python -m evals.compat_eval apply-labels FILE        # merge sheet labels (formality, pattern, style)
    python -m evals.compat_eval apply-claude FILE        # full tags by Claude (type, name, material, seasons)
    python -m evals.compat_eval gemini --max-calls 80    # optional: tag with the app's vision pipeline
    python -m evals.compat_eval run                      # report -> evals/reports/compat-<source>-<time>.{json,md}

POLYVORE_DIR is the folder holding re_polyvore_items.csv (default: ../Threadline-data next to
this repo). Work files (contact sheets) go to $POLYVORE_DIR/compat_eval_work/.

Two measures (both in evals/README.md):
  - pairwise: real outfit vs the same outfit with one slot swapped (random item, same slot,
    from another sampled outfit). Ties count half. Random = 50%.
  - FITB (fill in the blank): one core piece hidden, pick it back from 4 candidates. Random = 25%.
The scorer is called with an empty OutfitRequest, so this tests "do these pieces go together",
not "does this fit the request".
"""
import argparse
import csv
import json
import os
import random
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from itertools import product
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from data import taxonomy  # noqa: E402
from data.schemas import OutfitRequest  # noqa: E402
from pipelines.outfit_scoring import BASE_WEIGHTS, SUB_SCORES, slot_of  # noqa: E402

DATA = ROOT / "evals" / "data"
REPORTS = ROOT / "evals" / "reports"
SAMPLE_FILE = DATA / "polyvore_sample.jsonl"
TAGS_FILE = DATA / "polyvore_tags.jsonl"
POLYVORE_DIR = Path(os.getenv("POLYVORE_DIR") or ROOT.parent / "Threadline-data")
WORK = POLYVORE_DIR / "compat_eval_work"

# Re-PolyVore folder -> Threadline category. Only the first block is used in outfits;
# the rest are listed so the mapping is complete.
POLYVORE_CATEGORY_MAP = {
    "top": "top", "pants": "bottom", "skirt": "bottom", "dress": "dress", "jumpsuit": "dress",
    "shoes": "footwear", "outwear": "outerwear", "bag": "accessory",
    # not used in the eval (one accessory per outfit keeps tagging small)
    "eyewear": "accessory", "earrings": "accessory", "bracelet": "accessory", "necklace": "accessory",
    "rings": "accessory", "hats": "accessory", "watches": "accessory", "neckwear": "accessory",
    "brooch": "accessory", "hairwear": "accessory", "gloves": "accessory", "legwear": "accessory",
}
CORE_SLOTS = ("top", "bottom", "one_piece", "shoes")


# ---------------------------------------------------------------------------
# files
# ---------------------------------------------------------------------------
def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))


def load_tags() -> dict[str, dict]:
    return {r["item_key"]: r for r in read_jsonl(TAGS_FILE)}


def save_tags(tags: dict[str, dict]) -> None:
    write_jsonl(TAGS_FILE, [tags[k] for k in sorted(tags)])


def sample_items() -> list[dict]:
    return [it for o in read_jsonl(SAMPLE_FILE) for it in o["items"]]


# ---------------------------------------------------------------------------
# 1. sample
# ---------------------------------------------------------------------------
def cmd_sample(args) -> int:
    rows = list(csv.DictReader(open(POLYVORE_DIR / "re_polyvore_items.csv")))
    by_outfit: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_outfit[r["outfit_id"]].append(r)

    eligible = []
    for oid, items in by_outfit.items():
        n = Counter(r["category"] for r in items)
        tops, bottoms, pieces, shoes = n["top"], n["pants"] + n["skirt"], n["dress"] + n["jumpsuit"], n["shoes"]
        if tops == 1 and bottoms == 1 and shoes == 1 and pieces == 0:
            template, keep = "top+bottom+shoes", {"top", "pants", "skirt", "shoes"}
        elif pieces == 1 and shoes == 1 and tops == 0 and bottoms == 0:
            template, keep = "one_piece+shoes", {"dress", "jumpsuit", "shoes"}
        else:
            continue
        if n["outwear"] == 1:
            keep.add("outwear")
        if n["bag"] == 1:
            keep.add("bag")
        chosen = [r for r in items if r["category"] in keep]
        if not all((POLYVORE_DIR / r["path"]).exists() for r in chosen):
            continue
        eligible.append({
            "outfit_id": oid, "template": template,
            "items": [{"item_key": r["item_key"], "polyvore_category": r["category"],
                       "category": POLYVORE_CATEGORY_MAP[r["category"]], "path": r["path"]}
                      for r in sorted(chosen, key=lambda r: int(r["index"]))],
        })

    eligible.sort(key=lambda o: o["outfit_id"])
    random.Random(args.seed).shuffle(eligible)
    picked = sorted(eligible[: args.n], key=lambda o: o["outfit_id"])
    write_jsonl(SAMPLE_FILE, picked)
    n_items = sum(len(o["items"]) for o in picked)
    print(f"{len(eligible)} eligible outfits; wrote {len(picked)} outfits / {n_items} items to {SAMPLE_FILE}")
    print(Counter(o["template"] for o in picked))
    return 0


# ---------------------------------------------------------------------------
# 2. colours from pixels (Polyvore photos are product shots on white)
# ---------------------------------------------------------------------------
PROTOTYPES = [   # sRGB anchors (several per colour) for the taxonomy colours pixels can tell apart
    ("black", (25, 25, 28)), ("white", (246, 246, 246)),
    ("grey", (130, 130, 132)),
    ("beige", (222, 203, 172)), ("cream", (244, 236, 214)), ("brown", (105, 68, 42)), ("tan", (188, 145, 98)),
    ("khaki", (168, 158, 112)), ("navy", (32, 40, 78)), ("blue", (45, 95, 180)), ("blue", (70, 100, 140)),
    ("light blue", (155, 192, 228)), ("light blue", (190, 215, 240)), ("teal", (20, 128, 128)),
    ("green", (45, 140, 65)), ("green", (170, 228, 205)), ("green", (80, 190, 90)),
    ("olive", (105, 105, 50)), ("olive", (125, 120, 72)),
    ("red", (200, 32, 42)), ("red", (170, 20, 30)), ("burgundy", (118, 25, 42)),
    ("pink", (238, 152, 182)), ("pink", (222, 45, 128)), ("pink", (242, 190, 205)),
    ("purple", (118, 62, 150)), ("purple", (182, 165, 218)), ("purple", (200, 170, 210)),
    ("yellow", (240, 210, 55)), ("yellow", (245, 230, 140)), ("orange", (238, 128, 42)), ("orange", (190, 85, 45)),
]
# Shading of one colour often lands on its neighbour: keep only the first of such a pair.
SHADE_PAIRS = {frozenset(p) for p in [
    ("black", "navy"), ("black", "grey"), ("black", "brown"), ("white", "cream"), ("white", "grey"),
    ("cream", "beige"), ("beige", "tan"), ("tan", "brown"), ("navy", "blue"), ("blue", "light blue"),
    ("burgundy", "red"), ("burgundy", "brown"), ("olive", "khaki"), ("khaki", "beige"), ("grey", "light blue"),
]}


def _rgb_to_lab(rgb):
    import numpy as np
    c = rgb / 255.0
    c = np.where(c > 0.04045, ((c + 0.055) / 1.055) ** 2.4, c / 12.92)
    xyz = c @ np.array([[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722], [0.0193, 0.1192, 0.9505]]).T
    xyz /= np.array([0.95047, 1.0, 1.08883])
    f = np.where(xyz > 0.008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    return np.stack([116 * f[:, 1] - 16, 500 * (f[:, 0] - f[:, 1]), 200 * (f[:, 1] - f[:, 2])], axis=1)


def pixel_colors(path: Path) -> tuple[list[str], dict[str, float]]:
    import numpy as np
    from PIL import Image
    img = Image.open(path).convert("RGB")
    img.thumbnail((96, 96))
    a = np.asarray(img).astype(np.float64)
    near_white = a.min(axis=2) > 232
    # background = near-white pixels connected to the border (flood fill by repeated dilation)
    reach = np.zeros_like(near_white)
    reach[0, :], reach[-1, :], reach[:, 0], reach[:, -1] = near_white[0, :], near_white[-1, :], near_white[:, 0], near_white[:, -1]
    while True:
        grown = reach.copy()
        grown[1:, :] |= reach[:-1, :]
        grown[:-1, :] |= reach[1:, :]
        grown[:, 1:] |= reach[:, :-1]
        grown[:, :-1] |= reach[:, 1:]
        grown &= near_white
        if (grown == reach).all():
            break
        reach = grown
    fg = ~reach
    if fg.mean() < 0.03:   # white item on white: nothing but background left
        return ["white"], {"white": 1.0}
    names = list(dict.fromkeys(n for n, _ in PROTOTYPES))
    anchor_name = np.array([names.index(n) for n, _ in PROTOTYPES])
    lab = _rgb_to_lab(a[fg])
    proto = _rgb_to_lab(np.array([rgb for _, rgb in PROTOTYPES], dtype=np.float64))
    idx = anchor_name[((lab[:, None, :] - proto[None, :, :]) ** 2).sum(-1).argmin(1)]
    counts = np.bincount(idx, minlength=len(names)) / len(idx)
    shares = {names[i]: round(float(counts[i]), 3) for i in np.argsort(-counts) if counts[i] >= 0.05}

    accents = [c for c, s in shares.items() if c not in {"black", "white", "grey", "beige", "cream", "brown", "tan", "khaki", "navy"} and s >= 0.12]
    if len(accents) >= 3:
        return ["multicolor"], shares
    kept: list[str] = []
    for c, s in shares.items():
        if not kept or (s >= 0.2 and not any(frozenset((c, k)) in SHADE_PAIRS for k in kept)):
            kept.append(c)
        if len(kept) == 2:
            break
    return kept, shares


def cmd_colors(args) -> int:
    tags = load_tags()
    items = sample_items()
    done = 0
    for it in items:
        rec = tags.setdefault(it["item_key"], {"item_key": it["item_key"], "category": it["category"]})
        if "pixels" in rec and not args.redo:
            continue
        colors, shares = pixel_colors(POLYVORE_DIR / it["path"])
        rec["pixels"] = {"colors": colors, "shares": shares}
        done += 1
    save_tags(tags)
    print(f"pixel colours for {done} items ({len(items)} in sample) -> {TAGS_FILE}")
    return 0


# ---------------------------------------------------------------------------
# 3. contact sheets + labels (formality, pattern, style; colour fixes)
# ---------------------------------------------------------------------------
FORMALITY_CODES = {"A": "athletic", "L": "lounge", "C": "casual", "S": "smart casual", "B": "business", "F": "formal"}
PATTERN_CODES = {"s": "solid", "st": "striped", "ch": "checked", "pl": "plaid", "fl": "floral", "pd": "polka dot",
                 "gr": "graphic", "an": "animal print", "cm": "camouflage", "ge": "geometric", "ab": "abstract", "o": "other"}
STYLE_WORDS = ["minimalist", "classic", "streetwear", "sporty", "bohemian", "preppy", "edgy", "romantic", "glam"]


def cmd_sheets(args) -> int:
    from PIL import Image, ImageDraw, ImageFont
    tags = load_tags()
    items = [it for it in sample_items() if args.all or "labels" not in tags.get(it["item_key"], {})]
    # Shuffled, so the labeller never sees which pieces were worn together.
    items.sort(key=lambda it: it["item_key"])
    random.Random(args.seed).shuffle(items)
    out = WORK / "sheets"
    out.mkdir(parents=True, exist_ok=True)
    try:
        font = ImageFont.truetype("DejaVuSans.ttf", 13)
    except OSError:
        font = ImageFont.load_default()

    cols, rows, cell, strip = 8, 6, 150, 22
    per = cols * rows
    index: dict[str, list[str]] = {}
    for s in range(0, len(items), per):
        chunk = items[s: s + per]
        name = f"{s // per + 1:02d}"
        sheet = Image.new("RGB", (cols * cell, rows * (cell + strip)), "white")
        draw = ImageDraw.Draw(sheet)
        for i, it in enumerate(chunk):
            x, y = (i % cols) * cell, (i // cols) * (cell + strip)
            img = Image.open(POLYVORE_DIR / it["path"]).convert("RGB")
            img.thumbnail((cell - 8, cell - 8))
            sheet.paste(img, (x + (cell - img.width) // 2, y + (cell - img.height) // 2))
            colors = "/".join(tags.get(it["item_key"], {}).get("pixels", {}).get("colors", []))
            draw.rectangle([x, y + cell, x + cell - 1, y + cell + strip - 1], fill=(235, 235, 235))
            draw.text((x + 4, y + cell + 3), f"{i + 1} {colors}", fill="black", font=font)
            draw.rectangle([x, y, x + cell - 1, y + cell + strip - 1], outline=(200, 200, 200))
        sheet.save(out / f"sheet_{name}.jpg", quality=85)
        index[name] = [it["item_key"] for it in chunk]
    (out / "index.json").write_text(json.dumps(index, indent=1))
    print(f"{len(items)} items on {len(index)} sheets -> {out}")
    return 0


def cmd_apply_labels(args) -> int:
    """
    One line per item: sheet,cell,formality,pattern,styles[,colours]
        03,12,C,s,minimalist+classic
        03,13,S,st,preppy,navy+white          <- optional colour fix (overrides pixels)
    Codes: formality A L C S B F; pattern s st ch pl fl pd gr an cm ge ab o.
    """
    tags = load_tags()
    index = json.loads((WORK / "sheets" / "index.json").read_text())
    n, errors = 0, []
    for line_no, line in enumerate(Path(args.file).read_text().splitlines(), 1):
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        parts = [p.strip() for p in line.split(",")]
        try:
            sheet, cell, f, p, styles = parts[:5]
            key = index[f"{int(sheet):02d}"][int(cell) - 1]
            label = {"formality": FORMALITY_CODES[f], "pattern": PATTERN_CODES[p],
                     "style": [s for s in styles.split("+") if s]}
            bad = [s for s in label["style"] if s not in STYLE_WORDS]
            if bad:
                raise KeyError(f"style {bad}")
            if len(parts) > 5 and parts[5]:
                label["colors"] = taxonomy.normalize_colors(parts[5].split("+"))
        except (ValueError, KeyError, IndexError) as e:
            errors.append(f"line {line_no}: {line} ({e})")
            continue
        tags[key]["labels"] = label
        n += 1
    save_tags(tags)
    print(f"applied {n} labels")
    for e in errors:
        print("ERROR", e)
    return 1 if errors else 0


SEASON_CODES = {"sp": "spring", "su": "summer", "au": "autumn", "wi": "winter"}


def cmd_apply_claude(args) -> int:
    """
    Full garment tags in the shape analyze_garment returns, labelled by Claude from the sheets.
    One line per item: sheet,cell,type|name|material|seasons   (seasons: all, or sp+su+au+wi)
    Colours, pattern, formality and style come from the item's sheet labels (apply-labels first).
    """
    tags = load_tags()
    index = json.loads((WORK / "sheets" / "index.json").read_text())
    n, errors = 0, []
    for line_no, line in enumerate(Path(args.file).read_text().splitlines(), 1):
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        try:
            sheet, cell, rest = line.split(",", 2)
            key = index[f"{int(sheet):02d}"][int(cell) - 1]
            item_type, name, material, seasons = (p.strip() for p in rest.split("|"))
            season_list = (list(taxonomy.SEASONS) if seasons == "all"
                           else [SEASON_CODES[s] for s in seasons.split("+")])
            rec = tags[key]
            lab = rec["labels"]
        except (ValueError, KeyError, IndexError) as e:
            errors.append(f"line {line_no}: {line} ({e!r})")
            continue
        rec["claude"] = {
            "category": rec["category"], "type": item_type.lower(), "name": name,
            "colors": lab.get("colors") or rec["pixels"]["colors"],
            "material": material.lower() or None, "pattern": lab["pattern"],
            "style": lab["style"], "formality": lab["formality"], "seasons": season_list,
        }
        n += 1
    save_tags(tags)
    print(f"applied {n} full tags")
    for e in errors:
        print("ERROR", e)
    return 1 if errors else 0


# ---------------------------------------------------------------------------
# 4. optional: the app's own vision pipeline (Gemini; needs keys and quota)
# ---------------------------------------------------------------------------
def cmd_gemini(args) -> int:
    from dotenv import load_dotenv
    load_dotenv(os.getenv("THREADLINE_ENV_FILE") or ROOT / ".env")
    from pipelines.garment_analysis import analyze_garment
    tags = load_tags()
    calls = 0
    for it in sample_items():
        rec = tags.setdefault(it["item_key"], {"item_key": it["item_key"], "category": it["category"]})
        if "gemini" in rec or calls >= args.max_calls:
            continue
        calls += 1
        try:
            s = analyze_garment((POLYVORE_DIR / it["path"]).read_bytes(), "image/jpeg")
        except Exception as e:  # quota, network: stop rather than store a bad answer
            print(f"stopped after {calls - 1} calls: {e}")
            break
        a = s.attributes.model_dump() if s.attributes else {}
        rec["gemini"] = {"colors": a.get("colors") or [], "pattern": a.get("pattern"),
                         "formality": a.get("formality"), "style": a.get("style") or [],
                         "category": s.category}
        save_tags(tags)   # after every call, so a quota stop keeps what was paid for
    print(f"{calls} vision calls; tags in {TAGS_FILE}")
    return 0


# ---------------------------------------------------------------------------
# 5. run
# ---------------------------------------------------------------------------
def attributes(rec: dict, source: str) -> dict | None:
    """Attributes the scorer sees, from one tag source. None if the item isn't tagged."""
    if source in ("gemini", "claude"):
        g = rec.get(source)
        if not g or not g.get("formality"):
            return None
        return {k: g.get(k) for k in ("colors", "pattern", "formality", "style")}
    colors = (rec.get("labels") or {}).get("colors") or (rec.get("pixels") or {}).get("colors") or []
    if source == "pixels":   # colour only: formality / pattern / style unknown
        return {"colors": colors} if colors else None
    lab = rec.get("labels")
    if not lab:
        return None
    return {"colors": colors, "pattern": lab["pattern"], "formality": lab["formality"], "style": lab["style"]}


def _pairwise(real: float, neg: float) -> float:
    return 1.0 if real > neg else 0.5 if real == neg else 0.0


def cmd_run(args) -> int:
    ctx = OutfitRequest()
    tags = load_tags()
    outfits = read_jsonl(SAMPLE_FILE)
    rng = random.Random(args.seed)

    def item(it):
        a = attributes(tags.get(it["item_key"], {}), args.source)
        return None if a is None else {"item_id": it["item_key"], "category": it["category"], "attributes": a}

    usable, skipped = [], 0
    for o in outfits:
        pieces = [item(it) for it in o["items"]]
        if any(p is None for p in pieces):
            skipped += 1
            continue
        usable.append({"outfit_id": o["outfit_id"], "template": o["template"],
                       "slots": {slot_of(p): p for p in pieces}})
    if not usable:
        print(f"no outfit has every item tagged for source={args.source}")
        return 1

    pool: dict[str, list[tuple[str, dict]]] = defaultdict(list)
    for o in usable:
        for slot, p in o["slots"].items():
            pool[slot].append((o["outfit_id"], p))

    def subs(pieces):
        return {name: fn(pieces, ctx) for name, fn in SUB_SCORES.items()}

    def total(sub, w):
        return sum(w[k] * sub[k] for k in w)

    def negatives(o, slot, k):
        cands = [p for oid, p in pool[slot] if oid != o["outfit_id"]]
        return rng.sample(cands, min(k, len(cands)))

    # pairwise: every non-accessory slot, k random swaps each
    pairs = []   # (outfit_id, template, slot, real_subs, neg_subs)
    for o in usable:
        real_sub = subs(list(o["slots"].values()))
        for slot in o["slots"]:
            if slot == "accessory":
                continue
            for neg in negatives(o, slot, args.negatives):
                swapped = [neg if s == slot else p for s, p in o["slots"].items()]
                pairs.append((o["outfit_id"], o["template"], slot, real_sub, subs(swapped)))

    # FITB: one hidden core piece per outfit, 3 decoys
    fitb = []    # (template, slot, [subs of candidates], true index 0)
    for o in usable:
        slot = rng.choice([s for s in o["slots"] if s in CORE_SLOTS])
        cands = [o["slots"][slot]] + negatives(o, slot, 3)
        rows = [subs([c if s == slot else p for s, p in o["slots"].items()]) for c in cands]
        fitb.append((o["template"], slot, rows))

    def pair_acc(w, subset=None):
        sel = [p for p in pairs if subset is None or p[0] in subset]
        return sum(_pairwise(total(p[3], w), total(p[4], w)) for p in sel) / max(1, len(sel))

    def fitb_acc(w):
        got = 0.0
        for _, _, rows in fitb:
            scores = [total(r, w) for r in rows]
            top = max(scores)
            winners = [i for i, s in enumerate(scores) if s == top]
            got += (1 / len(winners)) if 0 in winners else 0
        return got / len(fitb)

    weights = dict(BASE_WEIGHTS)
    groups = lambda key: sorted({key(p) for p in pairs})   # noqa: E731
    result = {
        "source": args.source, "seed": args.seed, "outfits": len(usable), "skipped_untagged": skipped,
        "pairs": len(pairs), "fitb_questions": len(fitb), "weights": weights,
        "pairwise": round(pair_acc(weights), 4),
        "pairwise_ties": round(sum(total(p[3], weights) == total(p[4], weights) for p in pairs) / len(pairs), 4),
        "fitb": round(fitb_acc(weights), 4),
        "by_slot": {s: {"pairs": sum(p[2] == s for p in pairs),
                        "pairwise": round(sum(_pairwise(total(p[3], weights), total(p[4], weights)) for p in pairs if p[2] == s)
                                          / sum(p[2] == s for p in pairs), 4)} for s in groups(lambda p: p[2])},
        "by_template": {t: {"pairs": sum(p[1] == t for p in pairs),
                            "pairwise": round(sum(_pairwise(total(p[3], weights), total(p[4], weights)) for p in pairs if p[1] == t)
                                              / sum(p[1] == t for p in pairs), 4)} for t in groups(lambda p: p[1])},
        "sub_score_alone": {k: {"pairwise": round(pair_acc({k: 1.0}), 4),
                                "ties": round(sum(p[3][k] == p[4][k] for p in pairs) / len(pairs), 4)}
                            for k in SUB_SCORES},
    }

    # weight search on a 0.05 grid, 2-fold by outfit, so the tuned number is out-of-sample
    grid = [dict(zip(SUB_SCORES, (a / 20, b / 20, c / 20, (20 - a - b - c) / 20)))
            for a, b, c in product(range(21), repeat=3) if a + b + c <= 20]
    ids = sorted({o["outfit_id"] for o in usable})
    random.Random(args.seed + 1).shuffle(ids)
    folds = [set(ids[::2]), set(ids[1::2])]
    held_out = []
    for i in (0, 1):
        best = max(grid, key=lambda w: (pair_acc(w, folds[i]), -sum(abs(w[k] - weights[k]) for k in w)))
        held_out.append((best, pair_acc(best, folds[1 - i]), pair_acc(weights, folds[1 - i])))
    best_all = max(grid, key=lambda w: (pair_acc(w), -sum(abs(w[k] - weights[k]) for k in w)))
    result["weight_search"] = {
        "held_out_tuned": round(sum(h[1] for h in held_out) / 2, 4),
        "held_out_current": round(sum(h[2] for h in held_out) / 2, 4),
        "fold_best": [h[0] for h in held_out],
        "best_on_all": best_all, "best_on_all_pairwise": round(pair_acc(best_all), 4),
        "best_on_all_fitb": round(fitb_acc(best_all), 4),
    }

    REPORTS.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    base = REPORTS / f"compat-{args.source}-{stamp}"
    base.with_suffix(".json").write_text(json.dumps(result, indent=2))
    base.with_suffix(".md").write_text(render(result))
    print(render(result))
    print(f"report: {base}.md")
    return 0


def render(r: dict) -> str:
    pct = lambda x: f"{100 * x:.1f}%"   # noqa: E731
    ws = r["weight_search"]
    fmt_w = lambda w: ", ".join(f"{k} {v:.2f}" for k, v in w.items())   # noqa: E731
    lines = [
        f"# Outfit compatibility on Re-PolyVore (tags: {r['source']})", "",
        f"{r['outfits']} outfits ({r['skipped_untagged']} skipped: untagged items), {r['pairs']} swap pairs, "
        f"{r['fitb_questions']} FITB questions, seed {r['seed']}. Empty request (no occasion or formality asked).", "",
        "| Measure | Scorer | Random |", "| --- | --- | --- |",
        f"| Pairwise: real beats one-piece swap | **{pct(r['pairwise'])}** (ties {pct(r['pairwise_ties'])}, counted half) | 50% |",
        f"| FITB: pick the hidden piece from 4 | **{pct(r['fitb'])}** | 25% |", "",
        f"Current weights: {fmt_w(r['weights'])}", "",
        "## Each sub-score alone", "", "| Sub-score | Pairwise | Ties |", "| --- | --- | --- |",
        *[f"| {k} | {pct(v['pairwise'])} | {pct(v['ties'])} |" for k, v in r["sub_score_alone"].items()], "",
        "## By swapped slot", "", "| Slot | Pairs | Pairwise |", "| --- | --- | --- |",
        *[f"| {k} | {v['pairs']} | {pct(v['pairwise'])} |" for k, v in r["by_slot"].items()], "",
        "## By template", "", "| Template | Pairs | Pairwise |", "| --- | --- | --- |",
        *[f"| {k} | {v['pairs']} | {pct(v['pairwise'])} |" for k, v in r["by_template"].items()], "",
        "## Weight search (0.05 grid, 2-fold by outfit)", "",
        f"- Held-out pairwise with tuned weights: **{pct(ws['held_out_tuned'])}** vs current weights {pct(ws['held_out_current'])}",
        f"- Best per fold: {' | '.join(fmt_w(w) for w in ws['fold_best'])}",
        f"- Best on all outfits: {fmt_w(ws['best_on_all'])} -> pairwise {pct(ws['best_on_all_pairwise'])}, "
        f"FITB {pct(ws['best_on_all_fitb'])} (in-sample; trust the held-out line above)", "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("sample"); s.add_argument("--n", type=int, default=300); s.add_argument("--seed", type=int, default=7)  # noqa: E702
    s = sub.add_parser("colors"); s.add_argument("--redo", action="store_true")  # noqa: E702
    s = sub.add_parser("sheets"); s.add_argument("--all", action="store_true"); s.add_argument("--seed", type=int, default=7)  # noqa: E702
    s = sub.add_parser("apply-labels"); s.add_argument("file")  # noqa: E702
    s = sub.add_parser("apply-claude"); s.add_argument("file")  # noqa: E702
    s = sub.add_parser("gemini"); s.add_argument("--max-calls", type=int, default=80)  # noqa: E702
    s = sub.add_parser("run")
    s.add_argument("--source", choices=["labels", "pixels", "claude", "gemini"], default="labels",
                   help="labels = sheet labels + pixel colours; pixels = colour only; "
                        "claude = full tags by Claude; gemini = the app's vision pipeline")
    s.add_argument("--negatives", type=int, default=3)
    s.add_argument("--seed", type=int, default=7)
    args = p.parse_args(argv)
    return {"sample": cmd_sample, "colors": cmd_colors, "sheets": cmd_sheets, "apply-labels": cmd_apply_labels,
            "apply-claude": cmd_apply_claude, "gemini": cmd_gemini, "run": cmd_run}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
