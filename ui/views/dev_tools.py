"""Dev tools: run pytest, seed data, run setup scripts, poke any endpoint, see the request log."""
import json
import subprocess
import sys

import pandas as pd
import streamlit as st

from common import ROOT, call

st.title("Dev tools")
tests_tab, data_tab, explorer_tab, log_tab = st.tabs(["Tests", "Data & setup", "API explorer", "Request log"])


def run(cmd: list[str], timeout: int = 900) -> None:
    """Run a command from the repo root with this Python and show the output."""
    st.code(" ".join(cmd).replace(sys.executable, "python"), language="bash")
    with st.spinner("Running…"):
        try:
            p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            st.error(f"Timed out after {timeout}s")
            return
    (st.success if p.returncode == 0 else st.error)(f"Exit code {p.returncode}")
    out = (p.stdout + ("\n" + p.stderr if p.stderr.strip() else "")).strip()
    st.code(out[-20000:] or "(no output)", language="text")


# ---------------------------------------------------------------------------
with tests_tab:
    st.caption("Runs the pytest suite. It needs no services or API keys (Mongo, S3 and LLMs are mocked).")
    files = sorted(p.name for p in (ROOT / "test").glob("test_*.py"))
    c1, c2 = st.columns([3, 2])
    chosen = c1.multiselect("Test files (empty = all)", files)
    k = c2.text_input("-k expression", placeholder="grounding or swap")
    o1, o2, o3 = st.columns(3)
    verbose = o1.checkbox("Verbose (-v)")
    stop_first = o2.checkbox("Stop at first failure (-x)")
    last_failed = o3.checkbox("Only last failed (--lf)")
    if st.button("Run tests", type="primary"):
        cmd = [sys.executable, "-m", "pytest", "-v" if verbose else "-q", "--color=no"]
        cmd += [f"test/{f}" for f in chosen]
        if k:
            cmd += ["-k", k]
        if stop_first:
            cmd.append("-x")
        if last_failed:
            cmd.append("--lf")
        run(cmd)

# ---------------------------------------------------------------------------
with data_tab:
    st.markdown("**Demo closet** — 14 sample items from `test/fake_closet.py` (images will show as blank).")
    c1, c2, c3 = st.columns([2, 1, 1])
    demo_user = c1.text_input("For user", value=st.session_state.user_id)
    if c2.button("Seed demo closet", width="stretch"):
        run([sys.executable, "-m", "scripts.seed_demo_closet", "--user", demo_user])
    if c3.button("Remove demo items", width="stretch"):
        run([sys.executable, "-m", "scripts.seed_demo_closet", "--user", demo_user, "--clear"])

    st.divider()
    st.markdown("**Setup scripts**")
    s1, s2, s3 = st.columns(3)
    if s1.button("Create / update Mongo collections", width="stretch"):
        run([sys.executable, "pipelines/db_creation.py"])
    if s2.button("Sync prompts to Langfuse", width="stretch"):
        run([sys.executable, "-m", "scripts.sync_prompts"])
    if s3.button("S3 round-trip check (real bucket)", width="stretch"):
        run([sys.executable, "test/s3_check.py"])

# ---------------------------------------------------------------------------
with explorer_tab:
    st.caption("Send any request to the API as the sidebar user. Paths are relative to the base URL.")
    c1, c2 = st.columns([1, 5])
    method = c1.selectbox("Method", ["GET", "POST", "PATCH", "DELETE"])
    path = c2.text_input("Path", "/api/v1/closet/items?limit=5")
    body_text = st.text_area("JSON body", "", height=120, placeholder='{"message": "smart casual dinner"}')
    if st.button("Send", type="primary"):
        try:
            body = json.loads(body_text) if body_text.strip() else None
        except json.JSONDecodeError as e:
            st.error(f"Body is not valid JSON: {e}")
        else:
            res = call(method, path if path.startswith("/") else "/" + path, json=body, prefix=False)
            st.markdown(f"**{res.status or 'ERR'}** · {res.elapsed * 1000:.0f} ms")
            if res.error:
                st.error(res.error)
            elif isinstance(res.data, (dict, list)):
                st.json(res.data)
            else:
                st.code(str(res.data or "(empty)"))

# ---------------------------------------------------------------------------
with log_tab:
    log = st.session_state.request_log
    if not log:
        st.caption("No requests yet.")
    else:
        if st.button("Clear log"):
            log.clear()
            st.rerun()
        st.dataframe(pd.DataFrame([{k: e[k] for k in ("time", "method", "path", "status", "ms")} for e in log]),
                     hide_index=True, width="stretch")
        idx = st.number_input("Show entry #", 0, len(log) - 1, 0)
        e = log[idx]
        st.markdown("Request body")
        st.json(e["body"] or {}, expanded=False)
        st.markdown("Response")
        st.json(e["response"] if isinstance(e["response"], (dict, list)) else {"text": e["response"]}, expanded=False)
