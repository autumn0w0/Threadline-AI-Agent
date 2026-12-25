"""
Export the Re-PolyVore eval tags to an Excel workbook (one row per item, with a thumbnail).

    python -m evals.export_tags_xlsx                       # -> $POLYVORE_DIR/polyvore_claude_tags.xlsx
    python -m evals.export_tags_xlsx --out some/file.xlsx

Sheets: Summary (eval results + counts as formulas), Items (Claude's full tags, the pixel colours
beside them), Outfits (each sampled outfit and its score from pipelines/outfit_scoring.py), Legend.
Needs openpyxl and Pillow. Run evals.compat_eval apply-claude first.
"""
import argparse
import io
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from openpyxl import Workbook  # noqa: E402
from openpyxl.drawing.image import Image as XLImage  # noqa: E402
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side  # noqa: E402
from openpyxl.utils import get_column_letter  # noqa: E402
from PIL import Image  # noqa: E402

from data.schemas import OutfitRequest  # noqa: E402
from data.taxonomy import CATEGORIES, FORMALITY  # noqa: E402
from evals import compat_eval as ce  # noqa: E402
from pipelines.outfit_scoring import score_combo  # noqa: E402

FONT = "Arial"
HEAD_FILL = PatternFill("solid", fgColor="1F2937")
HEAD_FONT = Font(name=FONT, bold=True, color="FFFFFF")
BODY = Font(name=FONT, size=10)
BOLD = Font(name=FONT, size=10, bold=True)
TITLE = Font(name=FONT, size=14, bold=True)
THIN = Border(bottom=Side(style="thin", color="E5E7EB"))
WRAP = Alignment(vertical="center", wrap_text=True)
MID = Alignment(vertical="center")
THUMB = 60   # px


def header(ws, row, names, widths):
    for c, (name, w) in enumerate(zip(names, widths), 1):
        cell = ws.cell(row=row, column=c, value=name)
        cell.fill, cell.font, cell.alignment = HEAD_FILL, HEAD_FONT, Alignment(vertical="center", wrap_text=True)
        ws.column_dimensions[get_column_letter(c)].width = w
    ws.row_dimensions[row].height = 30


def thumbnail(path: Path) -> XLImage:
    img = Image.open(path).convert("RGB")
    img.thumbnail((THUMB, THUMB))
    canvas = Image.new("RGB", (THUMB, THUMB), "white")
    canvas.paste(img, ((THUMB - img.width) // 2, (THUMB - img.height) // 2))
    buf = io.BytesIO()
    canvas.save(buf, format="PNG")
    buf.seek(0)
    return XLImage(buf)


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--out", default=str(ce.POLYVORE_DIR / "polyvore_claude_tags.xlsx"))
    p.add_argument("--report", help="compat report JSON for the Summary (default: newest compat-claude-*.json)")
    args = p.parse_args(argv)

    tags = ce.load_tags()
    outfits = ce.read_jsonl(ce.SAMPLE_FILE)
    missing = [it["item_key"] for o in outfits for it in o["items"] if "claude" not in tags.get(it["item_key"], {})]
    if missing:
        print(f"{len(missing)} items have no Claude tags; run compat_eval apply-claude first")
        return 1
    report_path = Path(args.report) if args.report else max(ce.REPORTS.glob("compat-claude-*.json"))
    report = json.loads(report_path.read_text())

    wb = Workbook()
    summary = wb.active
    summary.title = "Summary"
    items_ws = wb.create_sheet("Items")
    outfits_ws = wb.create_sheet("Outfits")
    legend = wb.create_sheet("Legend")

    # ---- Items -------------------------------------------------------------
    cols = ["Photo", "Item key", "Outfit", "Polyvore category", "Category", "Type", "Name", "Colours",
            "Pixel colours", "Material", "Pattern", "Style", "Formality", "Seasons", "Image path"]
    header(items_ws, 1, cols, [10, 13, 11, 11, 11, 18, 34, 16, 16, 14, 11, 22, 13, 26, 52])
    outfit_of = {it["item_key"]: o["outfit_id"] for o in outfits for it in o["items"]}
    rows = sorted((it for o in outfits for it in o["items"]), key=lambda it: (it["category"], it["item_key"]))
    for r, it in enumerate(rows, 2):
        t = tags[it["item_key"]]["claude"]
        seasons = "all" if len(t["seasons"]) == 4 else ", ".join(t["seasons"])
        values = [None, it["item_key"], outfit_of[it["item_key"]], it["polyvore_category"], t["category"],
                  t["type"], t["name"], ", ".join(t["colors"]), ", ".join(tags[it["item_key"]]["pixels"]["colors"]),
                  t["material"] or "", t["pattern"], ", ".join(t["style"]), t["formality"], seasons, it["path"]]
        for c, v in enumerate(values, 1):
            cell = items_ws.cell(row=r, column=c, value=v)
            cell.font, cell.alignment, cell.border = BODY, WRAP if c in (7, 12) else MID, THIN
        items_ws.cell(row=r, column=3).number_format = "@"
        items_ws.row_dimensions[r].height = 48
        items_ws.add_image(thumbnail(ce.POLYVORE_DIR / it["path"]), f"A{r}")
    last_item = len(rows) + 1
    items_ws.freeze_panes = "C2"
    items_ws.auto_filter.ref = f"A1:{get_column_letter(len(cols))}{last_item}"

    # ---- Outfits -----------------------------------------------------------
    ctx = OutfitRequest()
    ocols = ["Outfit", "Template", "Outerwear", "Top", "Bottom", "One-piece", "Shoes", "Bag",
             "Score", "Colour", "Formality", "Pattern", "Style"]
    header(outfits_ws, 1, ocols, [11, 17, 26, 26, 26, 26, 26, 26, 9, 9, 10, 9, 9])
    slot_col = {"outerwear": 3, "top": 4, "bottom": 5, "one_piece": 6, "shoes": 7, "accessory": 8}
    for r, o in enumerate(sorted(outfits, key=lambda o: o["outfit_id"]), 2):
        pieces = []
        for it in o["items"]:
            a = ce.attributes(tags[it["item_key"]], "claude")
            pieces.append({"item_id": it["item_key"], "category": it["category"], "attributes": a})
        score, subs = score_combo(pieces, ctx)
        outfits_ws.cell(row=r, column=1, value=o["outfit_id"]).number_format = "@"
        outfits_ws.cell(row=r, column=2, value=o["template"])
        for it in o["items"]:
            slot = ce.slot_of({"category": it["category"]})
            outfits_ws.cell(row=r, column=slot_col[slot], value=tags[it["item_key"]]["claude"]["name"])
        for c, v in zip(range(9, 14), [score, subs["color"], subs["formality"], subs["pattern"], subs["style"]]):
            outfits_ws.cell(row=r, column=c, value=v).number_format = "0.00"
        for c in range(1, 14):
            cell = outfits_ws.cell(row=r, column=c)
            cell.font, cell.alignment, cell.border = BODY, WRAP, THIN
    last_outfit = len(outfits) + 1
    outfits_ws.freeze_panes = "B2"
    outfits_ws.auto_filter.ref = f"A1:M{last_outfit}"

    # ---- Summary -----------------------------------------------------------
    s = summary
    s.column_dimensions["A"].width = 44
    for col in "BCDEFG":
        s.column_dimensions[col].width = 14
    s["A1"] = "Re-PolyVore outfit compatibility: Claude-tagged items"
    s["A1"].font = TITLE
    s["A2"] = (f"{report['outfits']} outfits, {last_item - 1} items. Tags by Claude from the photos "
               f"(colour from pixels, corrected by hand where wrong). Scores from pipelines/outfit_scoring.py "
               f"with an empty request. Results from {report_path.name}.")
    s["A2"].font, s["A2"].alignment = BODY, Alignment(wrap_text=True, vertical="top")
    s.merge_cells("A2:G2")
    s.row_dimensions[2].height = 45

    r = 4
    for c, name in enumerate(["Measure", "Scorer", "Random"], 1):
        cell = s.cell(row=r, column=c, value=name)
        cell.fill, cell.font = HEAD_FILL, HEAD_FONT
    measures = [("Pairwise: real outfit beats a one-piece swap", report["pairwise"], 0.5),
                ("Fill in the blank: pick the hidden piece from 4", report["fitb"], 0.25),
                ("Pairwise ties (counted half)", report["pairwise_ties"], None)]
    for name, val, rnd in measures:
        r += 1
        s.cell(row=r, column=1, value=name).font = BODY
        s.cell(row=r, column=2, value=val).number_format = "0.0%"
        if rnd is not None:
            s.cell(row=r, column=3, value=rnd).number_format = "0%"
        for c in (2, 3):
            s.cell(row=r, column=c).font = BOLD if c == 2 else BODY

    r += 2
    for c, name in enumerate(["Sub-score alone", "Pairwise", "Ties"], 1):
        cell = s.cell(row=r, column=c, value=name)
        cell.fill, cell.font = HEAD_FILL, HEAD_FONT
    for k, v in report["sub_score_alone"].items():
        r += 1
        s.cell(row=r, column=1, value=k).font = BODY
        s.cell(row=r, column=2, value=v["pairwise"]).number_format = "0.0%"
        s.cell(row=r, column=3, value=v["ties"]).number_format = "0.0%"

    ws_ = report["weight_search"]
    r += 2
    s.cell(row=r, column=1, value="Weight search, held out (tuned vs current)").font = BODY
    s.cell(row=r, column=2, value=ws_["held_out_tuned"]).number_format = "0.0%"
    s.cell(row=r, column=3, value=ws_["held_out_current"]).number_format = "0.0%"
    r += 1
    s.cell(row=r, column=1, value="Current weights").font = BODY
    s.cell(row=r, column=2, value=", ".join(f"{k} {v:.2f}" for k, v in report["weights"].items())).font = BODY
    note_row = r + 1
    s.cell(row=note_row, column=1,
           value="Numbers above are copied from the eval report named in A2 (re-run the eval to update them).").font = Font(name=FONT, size=9, italic=True, color="6B7280")

    # counts: live formulas over the Items / Outfits sheets
    r = note_row + 2
    s.cell(row=r, column=1, value="Items by category and formality (formulas over Items)").font = BOLD
    r += 1
    head = ["Category"] + FORMALITY + ["Total"]
    for c, name in enumerate(head, 1):
        cell = s.cell(row=r, column=c, value=name)
        cell.fill, cell.font, cell.alignment = HEAD_FILL, HEAD_FONT, Alignment(wrap_text=True, vertical="center")
    s.column_dimensions["H"].width = 10
    first = r + 1
    for cat in CATEGORIES:
        r += 1
        s.cell(row=r, column=1, value=cat).font = BODY
        for c, f in enumerate(FORMALITY, 2):
            col = get_column_letter(c)
            s.cell(row=r, column=c,
                   value=f'=COUNTIFS(Items!$E$2:$E${last_item},$A{r},Items!$M$2:$M${last_item},{col}${first - 1})').font = BODY
        s.cell(row=r, column=len(head), value=f"=SUM(B{r}:{get_column_letter(len(head) - 1)}{r})").font = BOLD
    r += 1
    s.cell(row=r, column=1, value="Total").font = BOLD
    for c in range(2, len(head) + 1):
        col = get_column_letter(c)
        s.cell(row=r, column=c, value=f"=SUM({col}{first}:{col}{r - 1})").font = BOLD

    r += 2
    s.cell(row=r, column=1, value="Outfit scores (formulas over Outfits)").font = BOLD
    stats = [("Average score", f"=AVERAGE(Outfits!I2:I{last_outfit})"),
             ("Lowest score", f"=MIN(Outfits!I2:I{last_outfit})"),
             ("Highest score", f"=MAX(Outfits!I2:I{last_outfit})"),
             ("Outfits scoring below 0.70", f"=COUNTIF(Outfits!I2:I{last_outfit},\"<0.7\")")]
    for name, formula in stats:
        r += 1
        s.cell(row=r, column=1, value=name).font = BODY
        cell = s.cell(row=r, column=2, value=formula)
        cell.font, cell.number_format = BODY, "0" if "COUNTIF" in formula else "0.00"

    # ---- Legend ------------------------------------------------------------
    legend.column_dimensions["A"].width = 20
    legend.column_dimensions["B"].width = 100
    lines = [
        ("Field", "Meaning"),
        ("Photo", "Product photo from Re-PolyVore (thumbnail)."),
        ("Item key / Outfit", "Re-PolyVore item id (<outfit>_<index>) and the outfit it came from."),
        ("Category", "Threadline category (data/taxonomy.py). pants and skirt -> bottom; dress and jumpsuit -> dress; outwear -> outerwear; bag -> accessory."),
        ("Type / Name", "Specific garment and a short label, as analyze_garment would give them."),
        ("Colours", "Main colours, most dominant first, from the taxonomy colour list. Pixel colours with Claude's fix where they were wrong."),
        ("Pixel colours", "Colours measured from the photo (white background removed) before any fix."),
        ("Material", "Only when clear from the photo; blank otherwise."),
        ("Pattern / Formality", "From the taxonomy lists (PATTERNS, FORMALITY)."),
        ("Style", "1-3 of: minimalist, classic, streetwear, sporty, bohemian, preppy, edgy, romantic, glam."),
        ("Seasons", "Seasons the piece suits; 'all' = all four."),
        ("Outfits: Score", "score_combo() with an empty request: weighted colour, formality, pattern and style sub-scores (0-1)."),
        ("Method", "Tagged by Claude on 2026-12-16 from contact sheets shuffled across outfits, so the tagger never saw which pieces went together. One tagger, not checked by a second person."),
        ("Source files", "evals/data/polyvore_claude_tags.txt, polyvore_sheet_labels.txt, polyvore_tags.jsonl; rebuild with python -m evals.export_tags_xlsx."),
    ]
    for r, (a, b) in enumerate(lines, 1):
        ca, cb = legend.cell(row=r, column=1, value=a), legend.cell(row=r, column=2, value=b)
        if r == 1:
            for cell in (ca, cb):
                cell.fill, cell.font = HEAD_FILL, HEAD_FONT
        else:
            ca.font, cb.font = BOLD, BODY
            cb.alignment = Alignment(wrap_text=True, vertical="top")

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out)
    print(f"wrote {out} ({last_item - 1} items, {last_outfit - 1} outfits)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
