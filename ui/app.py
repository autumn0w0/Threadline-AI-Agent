"""
Threadline test UI.

    pip install -r ui/requirements.txt
    streamlit run ui/app.py

Run it from the repo root, with the API running (uvicorn ai_agent.main:app --port 8000).
"""
import streamlit as st

from common import base_url, init_state, ping

st.set_page_config(page_title="Threadline · Test UI", page_icon=":material/checkroom:", layout="wide")
init_state()

pages = [
    st.Page("views/status.py", title="Status", icon=":material/monitor_heart:", default=True),
    st.Page("views/closet.py", title="Closet", icon=":material/checkroom:"),
    st.Page("views/outfits.py", title="Outfits", icon=":material/style:"),
    st.Page("views/match_chat.py", title="Match & chat", icon=":material/forum:"),
    st.Page("views/scoring.py", title="Scoring sandbox", icon=":material/tune:"),
    st.Page("views/dev_tools.py", title="Dev tools", icon=":material/build:"),
]
nav = st.navigation(pages)

with st.sidebar:
    st.markdown("### Threadline test UI")
    st.text_input("API base URL", key="api_base")
    st.text_input("User ID (X-User-Id)", key="user_id",
                  help="Every API call is sent as this user. 'demo_user' matches the seed script.")
    ok, msg = ping(base_url())
    (st.success if ok else st.error)(f"API {'up' if ok else 'down'} · {msg}", icon=":material/circle:")
    if st.button("Re-check", width="stretch"):
        ping.clear()
        st.rerun()

nav.run()
