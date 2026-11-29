"""Phase 3: match a found item (FR-08) and the /chat router, through the real API."""
import requests
import streamlit as st

from common import call, item_form, raw, show_error, show_image, sub_score_bars

st.title("Match & chat")
ss = st.session_state
ss.setdefault("found", None)        # {"found_item_id", "image_ref", "suggestion", "confirmed"}
ss.setdefault("chat_log", [])       # [{"message", "data"}]
ss.setdefault("chat_thread", None)


def render_outfits(rec: dict) -> None:
    if rec.get("note"):
        st.warning(rec["note"])
    st.caption(f"thread `{rec['thread_id']}` · reasons: {rec['reason_source']}")
    for o in rec["outfits"]:
        with st.container(border=True):
            st.markdown(f"**#{o['rank']} · {o.get('summary') or ''}** — score {o['score']:.3f}")
            cols = st.columns(max(len(o["items"]), 1))
            for col, it in zip(cols, o["items"]):
                with col:
                    show_image(it.get("image_url"))
                    badge = "" if it.get("owned", True) else " · :orange[new piece]"
                    st.markdown(f"**{it['slot']}** · {it.get('name') or it['type']}{badge}")
            sub_score_bars(o.get("sub_scores") or {})
            if o.get("reasons"):
                st.markdown("\n".join(f"- {r}" for r in o["reasons"]))


tab_match, tab_chat = st.tabs(["Match a found item", "Chat (router)"])

# ---------------------------------------------------------------------------
with tab_match:
    st.caption("Upload a photo of a piece you're considering → confirm what the AI saw → outfits from your closet built around it.")
    up = st.file_uploader("Photo of the item", type=["jpg", "jpeg", "png", "webp"], key="found_upload")
    if up and st.button("Upload & analyse", type="primary"):
        u = call("POST", "/match/upload-url", json={"content_type": up.type})
        if not u.ok:
            show_error(u, "Upload URL")
        else:
            put = requests.put(u.data["upload_url"], data=up.getvalue(), headers=u.data["required_headers"], timeout=60)
            if put.status_code >= 300:
                st.error(f"S3 upload failed ({put.status_code})")
            else:
                a = call("POST", f"/match/{u.data['item_id']}/analyze", json={"image_ref": u.data["image_ref"]})
                if a.ok:
                    ss.found = {**a.data, "confirmed": None}
                else:
                    show_error(a, "Analyse")

    if ss.found:
        f = ss.found
        st.markdown(f"Found item `{f['found_item_id']}`")
        show_image(f.get("image_url"))
        sug = f.get("suggestion") or {}
        fields = item_form("found_form", sug, sug.get("confidence"), submit_label="Confirm & match")
        message = st.text_input("What for? (optional)", placeholder="Would this work for the office?")
        limit = st.number_input("Outfits", 1, 5, 3, key="found_limit")
        if fields:
            body = {k: fields[k] for k in ("category", "type", "name", "attributes")} | {
                "message": message or None, "limit": int(limit)}
            r = call("POST", f"/match/{f['found_item_id']}/outfits", json=body)
            if r.ok:
                f["confirmed"] = r.data
            else:
                show_error(r, "Match")
        if f.get("confirmed"):
            render_outfits(f["confirmed"])
            refine = st.text_input("Refine this match", placeholder="more formal / swap the shoes")
            if refine and st.button("Refine"):
                r = call("POST", f"/outfits/{f['confirmed']['thread_id']}/refine", json={"message": refine})
                if r.ok:
                    f["confirmed"] = r.data
                    st.rerun()
                show_error(r, "Refine")
        c1, c2 = st.columns(2)
        if c1.button("Use this item in Chat"):
            st.info("Switch to the Chat tab: the found item is attached to your next message.")
        if c2.button("Delete found item"):
            d = call("DELETE", f"/match/{f['found_item_id']}")
            if d.ok:
                ss.found = None
                st.rerun()
            show_error(d, "Delete")

# ---------------------------------------------------------------------------
with tab_chat:
    st.caption("One endpoint (POST /chat): the router picks recommend, refine, match, closet question or help.")
    attach = bool(ss.found and ss.found.get("confirmed")) and st.checkbox(
        "Attach the confirmed found item", value=False, help="Sends found_item_id; starts a match thread.")
    keep_thread = bool(ss.chat_thread) and st.checkbox(f"Continue thread {ss.chat_thread}", value=True)
    msg = st.chat_input("Ask anything: “what should I wear to a wedding?”, “how many jackets do I have?”")
    if msg:
        body = {"message": msg, "thread_id": ss.chat_thread if keep_thread else None,
                "found_item_id": ss.found["found_item_id"] if attach else None}
        r = call("POST", "/chat", json=body)
        if r.ok:
            ss.chat_log.append({"message": msg, "data": r.data})
            rec = r.data.get("recommendation")
            if rec:
                ss.chat_thread = rec["thread_id"]
        else:
            show_error(r, "Chat")
    for turn in reversed(ss.chat_log):
        d = turn["data"]
        with st.chat_message("user"):
            st.write(turn["message"])
        with st.chat_message("assistant"):
            st.caption(f"intent **{d['intent']}** · routed by {d['route_source']}")
            st.write(d["text"])
            if d.get("recommendation"):
                render_outfits(d["recommendation"])
            if d.get("closet") and d["closet"]["items"]:
                cols = st.columns(min(len(d["closet"]["items"]), 6))
                for i, it in enumerate(d["closet"]["items"]):
                    with cols[i % len(cols)]:
                        show_image(it.get("image_url"))
                        st.caption(it.get("name") or it["type"])
            raw(d)
    if ss.chat_log and st.button("Clear chat"):
        ss.chat_log, ss.chat_thread = [], None
        st.rerun()
