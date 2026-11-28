"""Scoring sandbox: run pipelines/outfit_scoring.py directly. No API, no LLM — just the rules."""
import pandas as pd
import streamlit as st

from common import COLORS, FORMALITY, SEASONS, call, csv_list, item_caption, show_error, sub_score_bars

st.title("Scoring sandbox")
st.caption("Calls `score_outfits()` in-process with a structured request, so you can see exactly how the "
           "rules rank outfits — no parser, no stylist, no network.")

try:
    from fake_closet import CLOSET
    from pipelines.outfit_scoring import score_outfits

    from data.schemas import OutfitRequest
except Exception as e:  # noqa: BLE001
    st.error(f"Could not import the scoring engine: {e}. Run Streamlit from the project venv at the repo root.")
    st.stop()

source = st.radio("Closet", ["Fake test closet (test/fake_closet.py)", "This user's closet (via API)"],
                  horizontal=True)
if source.startswith("Fake"):
    items = [dict(it) for it in CLOSET]
else:
    r = call("GET", "/closet/items", params={"limit": 200})
    if not r.ok:
        show_error(r, "Load closet")
        st.stop()
    items = r.data["items"]

iid = lambda it: it.get("item_id") or it["_id"]  # noqa: E731
by_id = {iid(it): it for it in items}
label = lambda i: f"{by_id[i].get('name') or by_id[i]['type']} ({by_id[i]['category']})"  # noqa: E731
st.caption(f"{len(items)} items loaded")

with st.form("ctx"):
    c1, c2, c3, c4 = st.columns(4)
    formality = c1.selectbox("Formality", [""] + FORMALITY, format_func=lambda x: x or "Any")
    season = c2.selectbox("Season", [""] + SEASONS, format_func=lambda x: x or "Any")
    needs_outerwear = c3.checkbox("Needs outerwear")
    limit = c4.number_input("Outfits", 1, 10, 3)
    c5, c6, c7 = st.columns(3)
    preferred = c5.multiselect("Preferred colors", COLORS)
    avoid = c6.multiselect("Avoid colors", COLORS)
    styles = c7.text_input("Style preferences (comma separated)")
    c8, c9 = st.columns(2)
    keep = c8.multiselect("Keep items (must appear)", list(by_id), format_func=label)
    exclude = c9.multiselect("Exclude items", list(by_id), format_func=label)
    run = st.form_submit_button("Score", type="primary")

if not run and "score_result" not in st.session_state:
    st.stop()

if run:
    ctx = OutfitRequest(formality=formality or None, season=season or None, needs_outerwear=needs_outerwear,
                        preferred_colors=preferred, avoid_colors=avoid, style_preferences=csv_list(styles),
                        keep_item_ids=keep, exclude_item_ids=exclude)
    st.session_state.score_result = (ctx, score_outfits(items, ctx, limit=int(limit)), by_id)

ctx, res, by_id = st.session_state.score_result
m1, m2, m3 = st.columns(3)
m1.metric("Eligible items", res.eligible_count)
m2.metric("Ineligible", len(res.ineligible))
m3.metric("Outfits", len(res.outfits))
if res.note:
    st.warning(res.note)

for n, o in enumerate(res.outfits, 1):
    with st.container(border=True):
        h1, h2 = st.columns([3, 1])
        h1.markdown(f"#### #{n}")
        h2.metric("Score", f"{o.score:.3f}")
        rows = [{"slot": s, "item": by_id[i].get("name") or by_id[i]["type"], "details": item_caption(by_id[i]),
                 "item_id": i} for s, i in o.items.items() if i in by_id]
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
        sub_score_bars(o.sub_scores)
        if o.missing_slots:
            st.warning("Missing: " + ", ".join(o.missing_slots))
        if o.swaps:
            st.caption("Swaps: " + " · ".join(
                f"{s['slot']} → {by_id[s['item_id']].get('name') or s['item_id']} ({s['score']:.2f})"
                for s in o.swaps if s["item_id"] in by_id))

if res.ineligible:
    with st.expander(f"Why {len(res.ineligible)} items were left out"):
        st.dataframe(pd.DataFrame([{"item": label(i) if i in by_id else i, "reason": r}
                                   for i, r in res.ineligible.items()]), hide_index=True, width="stretch")
with st.expander("Request sent to the engine"):
    st.json(ctx.model_dump())
