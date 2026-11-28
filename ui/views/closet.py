"""Closet: upload -> analyze -> review -> save, plus browse / filter / edit / delete (FR-01..FR-04)."""
import requests
import streamlit as st

from common import (
    CATEGORIES, COLORS, FORMALITY, SEASONS, call, item_caption, item_form, raw, show_error, show_image,
)

st.title("Closet")
ss = st.session_state
add_tab, browse_tab = st.tabs(["Add item", "Browse & edit"])

# ---------------------------------------------------------------------------
# Add item
# ---------------------------------------------------------------------------
with add_tab:
    draft = ss.get("closet_draft")

    if not draft:
        st.caption("Runs the real flow: upload-url → PUT to S3 → analyze (vision LLM) → you review → save.")
        up = st.file_uploader("Garment photo", type=["jpg", "jpeg", "png", "webp", "heic"])
        skip = st.checkbox("Skip AI analysis (fill everything by hand)")
        if up and st.button("Upload" + ("" if skip else " and analyze"), type="primary"):
            content_type = "image/jpeg" if up.type == "image/jpg" else up.type
            with st.status("Working…", expanded=True) as status:
                st.write("1. Asking for an upload URL")
                r1 = call("POST", "/closet/items/upload-url", json={"content_type": content_type})
                if not r1.ok:
                    status.update(label="Failed", state="error")
                    show_error(r1, "upload-url")
                    st.stop()
                u = r1.data
                st.write(f"2. Uploading to S3 as `{u['image_ref']}`")
                try:
                    put = requests.put(u["upload_url"], data=up.getvalue(), headers=u["required_headers"], timeout=60)
                    put.raise_for_status()
                except requests.RequestException as e:
                    status.update(label="Failed", state="error")
                    st.error(f"S3 upload failed: {e}")
                    st.stop()
                suggestion, conf = {}, {}
                if not skip:
                    st.write("3. Analysing the photo (this calls the vision model)")
                    r3 = call("POST", f"/closet/items/{u['item_id']}/analyze", json={"image_ref": u["image_ref"]})
                    if not r3.ok:
                        status.update(label="Analysis failed — you can still fill it in by hand", state="error")
                        show_error(r3, "analyze")
                    else:
                        suggestion = r3.data["suggestion"]
                        conf = suggestion.get("confidence") or {}
                status.update(label="Ready for review", state="complete", expanded=False)
            ss.closet_draft = {"item_id": u["item_id"], "image_ref": u["image_ref"], "image": up.getvalue(),
                               "suggestion": suggestion, "confidence": conf}
            st.rerun()
    else:
        sug = draft["suggestion"]
        left, right = st.columns([1, 2])
        with left:
            st.image(draft["image"], width="stretch")
            st.caption(f"`{draft['item_id']}`")
            if sug.get("low_confidence_fields"):
                st.warning("Low confidence: " + ", ".join(sug["low_confidence_fields"]))
            if sug:
                raw(sug, "AI suggestion (raw)")
            if st.button("Discard draft"):
                del ss.closet_draft
                st.rerun()
        with right:
            st.subheader("Review and save")
            st.caption("Numbers in brackets are the model's confidence. Edited fields are tracked in `user_edited`.")
            fields = item_form("create_form", sug, draft["confidence"], "Save to closet")
            if fields:
                if not fields["type"]:
                    st.error("Type is required")
                else:
                    r = call("POST", "/closet/items",
                             json={"item_id": draft["item_id"], "image_ref": draft["image_ref"], **fields})
                    if r.ok:
                        del ss.closet_draft
                        st.success(f"Saved. user_edited = {r.data.get('user_edited')}")
                        raw(r, "Saved item")
                    else:
                        show_error(r, "Save")

# ---------------------------------------------------------------------------
# Browse & edit
# ---------------------------------------------------------------------------
with browse_tab:
    f = st.columns(7)
    category = f[0].selectbox("Category", [""] + CATEGORIES, format_func=lambda x: x or "Any")
    color = f[1].selectbox("Color", [""] + COLORS, format_func=lambda x: x or "Any")
    season = f[2].selectbox("Season", [""] + SEASONS, format_func=lambda x: x or "Any")
    formality = f[3].selectbox("Formality", [""] + FORMALITY, format_func=lambda x: x or "Any")
    type_ = f[4].text_input("Type")
    style = f[5].text_input("Style")
    limit = f[6].number_input("Limit", 1, 200, 50)

    r = call("GET", "/closet/items", params={"category": category, "color": color, "season": season,
                                             "formality": formality, "type": type_, "style": style, "limit": limit})
    if not r.ok:
        show_error(r, "List items")
        st.stop()

    items = r.data["items"]
    st.caption(f"{len(items)} shown of {r.data['total']} matching")
    per_row = 6
    for i in range(0, len(items), per_row):
        cols = st.columns(per_row)
        for col, it in zip(cols, items[i:i + per_row]):
            with col:
                show_image(it.get("image_url"))
                st.markdown(f"**{it.get('name') or it['type']}**")
                st.caption(item_caption(it))

    if not items:
        st.stop()
    st.divider()
    st.subheader("Edit or delete an item")
    labels = {it["item_id"]: f"{it.get('name') or it['type']}  ·  {it['item_id']}" for it in items}
    sel = st.selectbox("Item", list(labels), format_func=labels.get)
    it = next(x for x in items if x["item_id"] == sel)
    left, right = st.columns([1, 2])
    with left:
        show_image(it.get("image_url"))
        st.caption(f"user_edited: {', '.join(it.get('user_edited') or []) or '—'}")
        st.caption(f"times_worn: {it.get('times_worn')} · created {it.get('created_at', '')[:19]}")
        raw(it, "Item JSON")
        confirm = st.checkbox("Yes, delete this item and its image", key=f"del_ok_{sel}")
        if st.button("Delete", disabled=not confirm, type="secondary"):
            d = call("DELETE", f"/closet/items/{sel}")
            if d.ok:
                st.success("Deleted")
                st.rerun()
            else:
                show_error(d, "Delete")
    with right:
        fields = item_form(f"edit_{sel}", it, it.get("confidence"), "Save changes")
        if fields:
            p = call("PATCH", f"/closet/items/{sel}", json=fields)
            if p.ok:
                st.success(f"Updated. user_edited = {p.data.get('user_edited')}")
                st.rerun()
            else:
                show_error(p, "Update")
