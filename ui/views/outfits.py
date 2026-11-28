"""Outfits: recommend + refine on a thread (FR-05, FR-06), through the real API and LangGraph flow."""
import streamlit as st

from common import call, csv_list, show_error, show_image, sub_score_bars

st.title("Outfits")
ss = st.session_state
ss.setdefault("outfit_thread", None)   # {"thread_id": str, "turns": [{"kind", "message", "data"}]}


def render_outfit(o: dict) -> None:
    with st.container(border=True):
        h1, h2 = st.columns([3, 1])
        h1.markdown(f"#### #{o['rank']} · {o.get('summary') or ''}")
        h2.metric("Score", f"{o['score']:.3f}")
        cols = st.columns(max(len(o["items"]), 1))
        for col, it in zip(cols, o["items"]):
            with col:
                show_image(it.get("image_url"))
                st.markdown(f"**{it['slot']}** · {it.get('name') or it['type']}")
                st.caption(f"{', '.join(it.get('colors') or [])}  \n`{it['item_id']}`")
        sub_score_bars(o.get("sub_scores") or {})
        if o.get("reasons"):
            st.markdown("\n".join(f"- {r}" for r in o["reasons"]))
        if o.get("missing_slots"):
            st.warning("Missing: " + ", ".join(o["missing_slots"]))
        if o.get("swaps"):
            st.caption("Swaps: " + " · ".join(
                f"{s['slot']} → {s['item'].get('name') or s['item']['type']} ({s['score']:.2f})" for s in o["swaps"]))


def render_turn(turn: dict, expanded: bool) -> None:
    d = turn["data"]
    title = f"{turn['kind']}: “{turn['message']}”  —  {len(d['outfits'])} outfits · reasons: {d['reason_source']}"
    with st.expander(title, expanded=expanded):
        if d["reason_source"] == "template":
            st.info("Stylist LLM failed or was rejected by grounding twice — these are template reasons.")
        if d.get("note"):
            st.warning(d["note"])
        parsed = {k: v for k, v in d["request"].items() if v not in (None, [], False)}
        st.caption("Parsed request: " + (", ".join(f"**{k}**={v}" for k, v in parsed.items()) or "nothing"))
        for o in d["outfits"]:
            render_outfit(o)
        st.caption(f"request_id `{d['request_id']}` · result_id `{d['result_id']}`")
        with st.popover("Raw response"):
            st.json(d, expanded=False)


# ---------------------------------------------------------------------------
# New conversation
# ---------------------------------------------------------------------------
with st.form("recommend"):
    st.markdown("**New request**")
    message = st.text_area("Message", placeholder="Dinner with friends on Friday, smart casual", height=70)
    c1, c2, c3, c4 = st.columns([2, 2, 2, 1])
    occasion = c1.text_input("Occasion (optional)")
    weather = c2.text_input("Weather (optional)", placeholder="cold and rainy")
    styles = c3.text_input("Style preferences (comma separated)")
    limit = c4.number_input("Outfits", 1, 5, 3)
    go = st.form_submit_button("Recommend", type="primary")

examples = ["Office meeting tomorrow, business", "Casual weekend brunch", "Winter walk, it's freezing",
            "Wedding guest, formal", "Gym session"]
ex_cols = st.columns(len(examples))
for col, ex in zip(ex_cols, examples):
    if col.button(ex, width="stretch"):
        message, occasion, weather, styles, go = ex, "", "", "", True

if go:
    if not message.strip() and not occasion.strip():
        st.error("Type a message or an occasion")
    else:
        body = {"message": message or None, "occasion": occasion or None, "weather_context": weather or None,
                "style_preferences": csv_list(styles), "limit": int(limit)}
        with st.spinner("Running the outfit graph…"):
            r = call("POST", "/outfits/recommend", json=body)
        if r.ok:
            ss.outfit_thread = {"thread_id": r.data["thread_id"],
                                "turns": [{"kind": "recommend", "message": message or occasion, "data": r.data}]}
        else:
            show_error(r, "Recommend")

# ---------------------------------------------------------------------------
# Current thread + refine
# ---------------------------------------------------------------------------
thread = ss.outfit_thread
if thread:
    st.divider()
    top = st.columns([4, 1])
    top[0].markdown(f"**Thread** `{thread['thread_id']}` · {len(thread['turns'])} turn(s)")
    if top[1].button("Clear thread", width="stretch"):
        ss.outfit_thread = None
        st.rerun()

    for i, turn in enumerate(reversed(thread["turns"])):
        render_turn(turn, expanded=(i == 0))

    st.markdown("**Refine**")
    quick = ["swap the shoes", "make it more formal", "more casual", "no black", "add a jacket"]
    q_cols = st.columns(len(quick))
    refine_msg = None
    for col, q in zip(q_cols, quick):
        if col.button(q, width="stretch", key=f"q_{q}"):
            refine_msg = q
    with st.form("refine", clear_on_submit=True):
        c1, c2 = st.columns([5, 1])
        typed = c1.text_input("Follow-up", placeholder="keep the blazer, different trousers", label_visibility="collapsed")
        sent = c2.form_submit_button("Refine", width="stretch")
    if sent and typed.strip():
        refine_msg = typed.strip()

    if refine_msg:
        with st.spinner(f"Refining: {refine_msg}"):
            r = call("POST", f"/outfits/{thread['thread_id']}/refine", json={"message": refine_msg})
        if r.ok:
            thread["turns"].append({"kind": "refine", "message": refine_msg, "data": r.data})
            st.rerun()
        else:
            show_error(r, "Refine")
