# Evals

Re-runnable checks for the LLM steps. Each run writes `evals/reports/<suite>-<mode>-<time>.{json,md}`
with accuracy, LLM calls, tokens, estimated cost and every failure case.

```bash
python -m evals.run_evals router --mode rules     # rules only: no LLM, no keys, free
python -m evals.run_evals router --mode full      # rules, then the LLM for what they can't decide
python -m evals.run_evals parse  --mode keywords  # keyword_request() fallback: no LLM
python -m evals.run_evals parse  --mode llm       # the real parse_request prompt
```

LLM modes read keys from `.env` (or `THREADLINE_ENV_FILE=/path/to/.env`). A run where any
LLM call failed exits with code 2 and lists the errors, so a quota or network problem can't
pass as a model result.

## Data (labelled by QA, Gengar)

| File | Rows | Format |
| --- | --- | --- |
| `data/router.jsonl` | 105 | `{message, has_thread, has_found_item, expected_intent}`; all 5 intents, non-English, typos, emoji, prompt injection, mixed closet + outfit questions |
| `data/parse_request.jsonl` | 50 | `{message, expected}`: only the fields the message states or clearly implies; body/age/gender messages must add nothing |

Scoring: router = exact intent. Parser = every expected field right (occasion: half its words
shared; lists: same set) and no invented field.

## Results, 2026-11-29 (gemini-3.5-flash-lite)

| Suite | Mode | Result | LLM calls | Cost |
| --- | --- | --- | --- | --- |
| router | rules | decides 54 / 105, **54 / 54 correct**; the other 51 go to the LLM | 0 | $0 |
| router | full | **103 / 105 correct (98%)** | 43 | ~$0.008 |
| parse | keywords | 5 / 50 exact, 19% of fields (fallback only, as expected) | 0 | $0 |
| parse | llm | not run yet: Gemini quota exhausted | | |

Router full-run notes: the report file of that run was lost when re-running; the numbers above
are from its console output. In that run 8 LLM calls failed and the rules fallback happened to
answer all 8 correctly. The 2 real misses: `eh` with a thread open (LLM said other, label
refine) and `it's going to rain now` with a thread open (LLM said recommend, label refine).
A second run hit `429 RESOURCE_EXHAUSTED` (quota) on 24 calls and was discarded.

**Cost per routed message:** about $0.0002 when the LLM is needed, $0 when rules decide
(about half of this set; real traffic is mostly plain outfit requests, so likely more).

## Open

- Gemini free-tier quota runs out within ~100 calls. The Cohere fallback did not save those
  calls: on 2026-11-29 one direct call to it returned `401 UnauthorizedError`, so the
  `COHERE_API_KEY` in `.env` is rejected (invalid or revoked). Until it is replaced the app has no
  working LLM fallback; the parser falls back to keywords and the reasons to templates.
- Run `parse --mode llm` once the quota resets.
