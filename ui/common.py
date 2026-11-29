"""Shared helpers for the Streamlit test UI: settings, API calls, rendering."""
import sys
import time
from pathlib import Path

import requests
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT, ROOT / "test"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from data.taxonomy import CATEGORIES, COLORS, FORMALITY, PATTERNS, SEASONS  # noqa: E402,F401

API_PREFIX = "/api/v1"
DEFAULTS = {"api_base": "http://localhost:8000", "user_id": "demo_user", "request_log": []}


def init_state() -> None:
    for k, v in DEFAULTS.items():
        st.session_state.setdefault(k, v if not isinstance(v, list) else list(v))


def base_url() -> str:
    return st.session_state.api_base.rstrip("/")


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------
class ApiResult:
    def __init__(self, method, url, status=None, data=None, error=None, elapsed=0.0):
        self.method, self.url, self.status, self.data, self.error, self.elapsed = (
            method, url, status, data, error, elapsed)

    @property
    def ok(self) -> bool:
        return self.status is not None and 200 <= self.status < 300

    def detail(self) -> str:
        if self.error:
            return self.error
        d = self.data.get("detail") if isinstance(self.data, dict) else self.data
        if isinstance(d, list):  # FastAPI validation errors
            return "; ".join(f"{'.'.join(str(x) for x in e.get('loc', []))}: {e.get('msg')}" for e in d)
        return str(d)


def call(method: str, path: str, *, json=None, params=None, prefix: bool = True,
         timeout: float = 180, user_id: str | None = None) -> ApiResult:
    """Call the Threadline API as the sidebar user. Every call is added to the request log."""
    url = f"{base_url()}{API_PREFIX if prefix else ''}{path}"
    headers = {"X-User-Id": user_id or st.session_state.user_id}
    params = {k: v for k, v in (params or {}).items() if v not in (None, "", [])}
    t0 = time.perf_counter()
    try:
        r = requests.request(method, url, json=json, params=params, headers=headers, timeout=timeout)
        try:
            data = r.json() if r.content else None
        except ValueError:
            data = r.text
        res = ApiResult(method, url, r.status_code, data, elapsed=time.perf_counter() - t0)
    except requests.RequestException as e:
        res = ApiResult(method, url, error=f"Could not reach the API: {e.__class__.__name__}",
                        elapsed=time.perf_counter() - t0)
    log = st.session_state.request_log
    log.insert(0, {"time": time.strftime("%H:%M:%S"), "method": method, "path": url.replace(base_url(), ""),
                   "status": res.status or "ERR", "ms": round(res.elapsed * 1000), "body": json,
                   "response": res.data if res.data is not None else res.error})
    del log[50:]
    return res


def show_error(res: ApiResult, what: str = "Request") -> None:
    st.error(f"{what} failed ({res.status or 'no response'}): {res.detail()}")


def raw(res_or_data, label: str = "Raw JSON") -> None:
    data = res_or_data.data if isinstance(res_or_data, ApiResult) else res_or_data
    with st.expander(label):
        st.json(data, expanded=False)


@st.cache_data(ttl=10, show_spinner=False)
def ping(base: str) -> tuple[bool, str]:
    try:
        r = requests.get(f"{base}{API_PREFIX}/health", timeout=2)
        return r.ok, f"{r.status_code} {r.json()}"
    except Exception as e:  # noqa: BLE001
        return False, e.__class__.__name__


# ---------------------------------------------------------------------------
# Small parsing / rendering helpers
# ---------------------------------------------------------------------------
def csv_list(text: str) -> list[str]:
    return [s.strip() for s in (text or "").split(",") if s.strip()]


def only(values, options) -> list:
    return [v for v in values or [] if v in options]


def show_image(url: str | None, height_hint: str = "") -> None:
    if url:
        st.markdown(f'<img src="{url}" style="width:100%;border-radius:8px;object-fit:cover;'
                    f'aspect-ratio:1/1;background:#f2f2f2" onerror="this.style.opacity=0.15">',
                    unsafe_allow_html=True)
    else:
        st.markdown('<div style="aspect-ratio:1/1;background:#f2f2f2;border-radius:8px;display:flex;'
                    'align-items:center;justify-content:center;color:#999">no image</div>',
                    unsafe_allow_html=True)


def sub_score_bars(sub_scores: dict[str, float]) -> None:
    cols = st.columns(max(len(sub_scores), 1))
    for col, (k, v) in zip(cols, sub_scores.items()):
        col.caption(f"{k} · {v:.2f}")
        col.progress(min(max(float(v), 0.0), 1.0))


def item_form(key: str, initial: dict | None = None, confidence: dict | None = None,
              submit_label: str = "Save") -> dict | None:
    """Form for closet item fields. Returns the fields dict on submit, else None."""
    initial = initial or {}
    attrs = initial.get("attributes") or {}
    conf = confidence or {}

    def lbl(name: str) -> str:
        c = conf.get(name)
        return f"{name} ({c:.2f})" if isinstance(c, (int, float)) else name

    with st.form(key):
        c1, c2 = st.columns(2)
        cat = initial.get("category")
        category = c1.selectbox(lbl("category"), CATEGORIES,
                                index=CATEGORIES.index(cat) if cat in CATEGORIES else 0)
        type_ = c2.text_input(lbl("type"), initial.get("type") or "")
        name = c1.text_input(lbl("name"), initial.get("name") or "")
        material = c2.text_input(lbl("material"), attrs.get("material") or "")
        description = st.text_area(lbl("description"), initial.get("description") or "", height=70)
        c3, c4 = st.columns(2)
        colors = c3.multiselect(lbl("colors"), COLORS, default=only(attrs.get("colors"), COLORS))
        seasons = c4.multiselect(lbl("seasons"), SEASONS, default=only(attrs.get("seasons"), SEASONS))
        pat_opts = [""] + PATTERNS
        form_opts = [""] + FORMALITY
        pattern = c3.selectbox(lbl("pattern"), pat_opts,
                               index=pat_opts.index(attrs.get("pattern")) if attrs.get("pattern") in pat_opts else 0)
        formality = c4.selectbox(lbl("formality"), form_opts,
                                 index=form_opts.index(attrs.get("formality")) if attrs.get("formality") in form_opts else 0)
        style = st.text_input(lbl("style") + " — comma separated", ", ".join(attrs.get("style") or []))
        if not st.form_submit_button(submit_label, type="primary"):
            return None
    return {
        "category": category, "type": type_.strip(), "name": name.strip() or None,
        "description": description.strip() or None,
        "attributes": {"colors": colors, "material": material.strip() or None, "pattern": pattern or None,
                       "style": csv_list(style), "formality": formality or None, "seasons": seasons},
    }


def item_caption(it: dict) -> str:
    a = it.get("attributes") or {}
    bits = [it.get("category"), ", ".join(a.get("colors") or []), a.get("formality")]
    return " · ".join(b for b in bits if b)
