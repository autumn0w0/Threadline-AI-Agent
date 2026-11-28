import streamlit as st

from common import base_url, call, raw

st.title("Status")
st.caption("Quick checks that the API and its databases answer. Use the sidebar to switch API URL or user.")

c1, c2, c3 = st.columns(3)
root = call("GET", "/", prefix=False, timeout=5)
health = call("GET", "/health", timeout=5)
closet = call("GET", "/closet/items", params={"limit": 1}, timeout=10)

c1.metric("API root", root.status or "down", help=base_url())
c2.metric("/health", (health.data or {}).get("status", health.status or "down") if health.ok else health.status or "down")
c3.metric("Closet items (this user)", closet.data["total"] if closet.ok else "—",
          help="Also proves Mongo is reachable")

if not root.ok:
    st.error(f"Can't reach the API at {base_url()}. Start it with:")
    st.code("uvicorn ai_agent.main:app --reload --port 8000", language="bash")
elif not closet.ok:
    st.warning(f"API is up, but the closet call failed: {closet.detail()}  \n"
               "Check that Mongo is running (`docker ps`) and collections exist (Dev tools → Setup).")
else:
    st.success("API and Mongo look good.")
    if closet.data["total"] == 0:
        st.info("This user's closet is empty. Add items on the Closet page, or seed demo data in Dev tools.")

st.divider()
st.markdown(f"Swagger: [{base_url()}/docs]({base_url()}/docs)")
raw(root, "Root response")
