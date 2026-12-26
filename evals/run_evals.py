"""
Re-runnable evals for the LLM steps. Each run writes a JSON + Markdown report to
evals/reports/ with accuracy, LLM calls, tokens, estimated cost and every failure.

    python -m evals.run_evals router --mode rules     # no LLM, no keys: the rules alone
    python -m evals.run_evals router --mode full      # rules + LLM for what the rules can't decide
    python -m evals.run_evals parse  --mode keywords  # keyword_request() fallback, no LLM
    python -m evals.run_evals parse  --mode llm       # the real parser prompt

Data (labelled by QA, see evals/README.md):
    evals/data/router.jsonl         {message, has_thread, has_found_item, expected_intent}
    evals/data/parse_request.jsonl  {message, expected: partial OutfitRequest}

LLM modes need GOOGLE_API_KEY (and COHERE_API_KEY for the fallback) in the
environment or .env (THREADLINE_ENV_FILE=/path/to/.env to use another one). Langfuse tracing follows LANGFUSE_ENABLED as in the app.
"""
import argparse
import json
import logging
import os
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from langchain_core.callbacks import BaseCallbackHandler

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
load_dotenv(os.getenv("THREADLINE_ENV_FILE") or ROOT / ".env")   # a worktree can point at the main checkout's .env

from ai_agent.agents import outfit_graph as og  # noqa: E402
from ai_agent.agents.router import route, rule_route  # noqa: E402
from data.schemas import OutfitRequest  # noqa: E402
from data.taxonomy import COLORS, FORMALITY, SEASONS  # noqa: E402
from helper.llm.models import CONFIG, get_llm  # noqa: E402
from helper.llm.prompts import load_prompt, prompt_chain  # noqa: E402
from helper.observability import flush, trace_config  # noqa: E402

DATA = ROOT / "evals" / "data"
REPORTS = ROOT / "evals" / "reports"

# USD per 1M tokens (input, output). Update when the model or its price changes.
PRICES = {"gemini-3.5-flash-lite": (0.30, 2.50), "command-r-plus-08-2024": (2.50, 10.00)}


class Usage(BaseCallbackHandler):
    """Counts LLM calls and tokens from LangChain's usage_metadata."""

    def __init__(self):
        self.calls = 0
        self.tokens: Counter = Counter()   # (model, "in"|"out") -> tokens

    def on_llm_end(self, response, **kwargs):
        self.calls += 1
        for gen in (response.generations or [[]])[0]:
            msg = getattr(gen, "message", None)
            meta = getattr(msg, "usage_metadata", None) or {}
            model = (getattr(msg, "response_metadata", {}) or {}).get("model_name") or CONFIG["primaryLlm"]["modelName"]
            self.tokens[(model, "in")] += meta.get("input_tokens", 0)
            self.tokens[(model, "out")] += meta.get("output_tokens", 0)

    def cost(self) -> float:
        total = 0.0
        for (model, kind), n in self.tokens.items():
            price_in, price_out = next((v for k, v in PRICES.items() if model.startswith(k)), (0.0, 0.0))
            total += n * (price_in if kind == "in" else price_out) / 1e6
        return round(total, 6)

    def summary(self) -> dict:
        return {"llm_calls": self.calls,
                "input_tokens": sum(n for (_, k), n in self.tokens.items() if k == "in"),
                "output_tokens": sum(n for (_, k), n in self.tokens.items() if k == "out"),
                "estimated_cost_usd": self.cost()}


class Pacer:
    """Spaces LLM calls evenly so a run stays under the provider's requests-per-minute limit."""

    def __init__(self, rpm: float):
        self.gap = 60 / rpm if rpm > 0 else 0.0
        self.next_at = 0.0

    def wait(self) -> None:
        delay = self.next_at - time.monotonic()
        if delay > 0:
            time.sleep(delay)
        self.next_at = time.monotonic() + self.gap


def load(name: str) -> list[dict]:
    return [json.loads(line) for line in (DATA / name).read_text().splitlines() if line.strip()]


# ---------------------------------------------------------------------------
# router
# ---------------------------------------------------------------------------
class _Errors(logging.Handler):
    """Keeps the router's 'LLM failed' warnings so the report can say why."""

    def __init__(self):
        super().__init__(logging.WARNING)
        self.last: str | None = None

    def emit(self, record):
        self.last = record.getMessage()[:300]


def eval_router(mode: str, rpm: float = 0) -> dict:
    rows, usage, results, pacer = load("router.jsonl"), Usage(), [], Pacer(rpm)
    errors = _Errors()
    logging.getLogger("ai_agent.agents.router").addHandler(errors)
    for r in rows:
        ctx = {"has_thread": r["has_thread"], "has_found_item": r["has_found_item"]}
        if mode == "full" and rule_route(r["message"], **ctx) is None:   # this row needs the LLM
            pacer.wait()
        t0 = time.perf_counter()
        if mode == "rules":
            d = rule_route(r["message"], **ctx)
            got, source = (d.intent if d else None), "rules" if d else "undecided"
        else:
            config = trace_config("eval_router", tags=["eval"])
            config["callbacks"] = [*config.get("callbacks", []), usage]
            errors.last = None
            d, source = route(r["message"], **ctx, config=config)
            got = d.intent
            if source == "rules" and rule_route(r["message"], **ctx) is None:
                source = "llm_failed"   # the LLM was needed but errored; the rules' fallback answered
                r = {**r, "error": errors.last}
        results.append({**r, "got": got, "source": source, "ok": got == r["expected_intent"],
                        "ms": round((time.perf_counter() - t0) * 1000)})

    decided = [x for x in results if x["got"] is not None]
    per_intent = {}
    for intent in sorted({r["expected_intent"] for r in rows}):
        sub = [x for x in results if x["expected_intent"] == intent]
        per_intent[intent] = {"n": len(sub), "correct": sum(x["ok"] for x in sub)}
    metrics = {
        "rows": len(rows),
        "decided": len(decided),
        "correct": sum(x["ok"] for x in results),
        "accuracy": round(sum(x["ok"] for x in results) / len(rows), 3),
        "accuracy_when_decided": round(sum(x["ok"] for x in decided) / max(len(decided), 1), 3),
        "decided_by_rules": sum(x["source"] == "rules" for x in results),
        "llm_failed": sum(x["source"] == "llm_failed" for x in results),
        "per_intent": per_intent,
        **usage.summary(),
    }
    failures = [x for x in decided if not x["ok"]]
    return {"metrics": metrics, "failures": failures, "results": results}


# ---------------------------------------------------------------------------
# parse_request
# ---------------------------------------------------------------------------
def _words(text: str | None) -> set[str]:
    return {w for w in (text or "").lower().replace(",", " ").split() if len(w) > 2}


def _field_ok(field: str, expected: Any, got: Any) -> bool:
    if field == "occasion":   # free text: enough shared words counts
        e, g = _words(expected), _words(got)
        return bool(e) and len(e & g) / len(e) >= 0.5
    if field == "weather":
        return bool(got)
    if isinstance(expected, list):
        return set(expected) == set(got or [])
    return expected == got


def eval_parse(mode: str, rpm: float = 0) -> dict:
    rows, usage, results, pacer = load("parse_request.jsonl"), Usage(), [], Pacer(rpm)
    defaults = OutfitRequest().model_dump()
    for r in rows:
        if mode == "llm":
            pacer.wait()
        t0 = time.perf_counter()
        error = None
        if mode == "keywords":
            parsed = og.keyword_request(r["message"])
        else:
            prompt = load_prompt(og.PARSE_PROMPT, message=r["message"], previous_request=None, previous_outfits=[],
                                 formality=FORMALITY, seasons=SEASONS, colors=COLORS)
            config = trace_config("eval_parse", tags=["eval"])
            config["callbacks"] = [*config.get("callbacks", []), usage]
            try:
                out = prompt_chain(prompt, get_llm(structured=OutfitRequest, temperature=0)).invoke({}, config=config)
                parsed = out if isinstance(out, OutfitRequest) else OutfitRequest.model_validate(out)
            except Exception as e:   # counted as a failure, the app would fall back to keywords
                error = f"{type(e).__name__}: {e}"[:200]
                parsed = OutfitRequest()
        got = parsed.model_dump()
        expected = r["expected"]
        field_results = {f: _field_ok(f, v, got.get(f)) for f, v in expected.items()}
        # "never invent": a field set that the label leaves empty (occasion/weather wording aside)
        invented = [f for f, v in got.items() if f not in expected and v != defaults[f] and f not in ("occasion", "weather")]
        results.append({"message": r["message"], "expected": expected,
                        "got": {k: v for k, v in got.items() if v != defaults[k]},
                        "fields": field_results, "invented": invented, "error": error,
                        "ok": all(field_results.values()) and not invented and not error,
                        "ms": round((time.perf_counter() - t0) * 1000)})

    per_field: dict[str, dict] = {}
    for x in results:
        for f, ok in x["fields"].items():
            per_field.setdefault(f, {"n": 0, "correct": 0})
            per_field[f]["n"] += 1
            per_field[f]["correct"] += ok
    metrics = {
        "rows": len(rows),
        "exact": sum(x["ok"] for x in results),
        "exact_rate": round(sum(x["ok"] for x in results) / len(rows), 3),
        "field_accuracy": round(sum(v["correct"] for v in per_field.values()) / max(sum(v["n"] for v in per_field.values()), 1), 3),
        "rows_with_invented_fields": sum(bool(x["invented"]) for x in results),
        "errors": sum(bool(x["error"]) for x in results),
        "per_field": per_field,
        **usage.summary(),
    }
    return {"metrics": metrics, "failures": [x for x in results if not x["ok"]], "results": results}


# ---------------------------------------------------------------------------
# report
# ---------------------------------------------------------------------------
def write_report(suite: str, mode: str, out: dict) -> Path:
    REPORTS.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    base = REPORTS / f"{suite}-{mode}-{stamp}"
    meta = {"suite": suite, "mode": mode, "run_at": stamp, "model": CONFIG["primaryLlm"]["modelName"]}
    base.with_suffix(".json").write_text(json.dumps({**meta, **out}, indent=1, default=str))

    m = out["metrics"]
    lines = [f"# Eval: {suite} ({mode})", "", f"Run {stamp}, model `{meta['model']}`.", "", "| Metric | Value |", "| --- | --- |"]
    lines += [f"| {k} | {v} |" for k, v in m.items() if not isinstance(v, dict)]
    for k, v in m.items():
        if isinstance(v, dict):
            lines += ["", f"**{k}**", "", "| | correct / n |", "| --- | --- |"]
            lines += [f"| {name} | {s['correct']} / {s['n']} |" for name, s in v.items()]
    lines += ["", f"## Failures ({len(out['failures'])})", ""]
    for f in out["failures"]:
        if suite == "router":
            ctx = ", ".join(k for k in ("has_thread", "has_found_item") if f[k]) or "no context"
            lines.append(f"- `{f['message']}` ({ctx}): expected **{f['expected_intent']}**, got **{f['got']}** ({f['source']})")
        else:
            wrong = [k for k, ok in f["fields"].items() if not ok]
            lines.append(f"- `{f['message']}`: wrong {wrong or '-'}, invented {f['invented'] or '-'}"
                         f"{', error ' + f['error'] if f['error'] else ''}. expected {f['expected']}, got {f['got']}")
    if suite == "router" and m.get("llm_failed"):
        lines += ["", "## LLM errors (rules fallback answered)", ""]
        lines += [f"- `{x['message']}`: {x.get('error')}" for x in out["results"] if x["source"] == "llm_failed"]
    base.with_suffix(".md").write_text("\n".join(lines) + "\n")
    return base.with_suffix(".md")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("suite", choices=["router", "parse"])
    p.add_argument("--mode", required=True, choices=["rules", "full", "keywords", "llm"])
    p.add_argument("--rpm", type=float, default=12,
                   help="max LLM calls per minute (default 12, under Gemini's free-tier 15; 0 = no limit)")
    a = p.parse_args(argv)
    valid = {"router": {"rules", "full"}, "parse": {"keywords", "llm"}}
    if a.mode not in valid[a.suite]:
        p.error(f"{a.suite} modes: {', '.join(sorted(valid[a.suite]))}")
    out = eval_router(a.mode, a.rpm) if a.suite == "router" else eval_parse(a.mode, a.rpm)
    flush()
    path = write_report(a.suite, a.mode, out)
    print(json.dumps({k: v for k, v in out["metrics"].items() if not isinstance(v, dict)}, indent=1))
    print(f"report: {path.relative_to(ROOT)}")
    failed = out["metrics"].get("llm_failed", 0) + out["metrics"].get("errors", 0)
    if failed:
        print(f"WARNING: {failed} LLM call(s) failed; this run does not measure the LLM. Check keys and network.")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
