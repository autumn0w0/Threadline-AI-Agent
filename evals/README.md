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
pass as a model result. LLM calls are paced at 12 per minute, under Gemini's free-tier limit of
15 (`router --mode full` takes about 6 minutes); on a paid key use `--rpm 0` to turn pacing off.

## Data (labelled by QA, Gengar)

| File | Rows | Format |
| --- | --- | --- |
| `data/router.jsonl` | 119 | `{message, has_thread, has_found_item, expected_intent}`; all 5 intents, non-English, typos, emoji, prompt injection, mixed closet + outfit questions |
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

**Router, 2026-12-26 (107 rows, no failed LLM calls): 101 / 107 correct (94.4%)**: rules 54 / 54,
LLM 47 / 53. This is the baseline before the "more than one" rules in `prompts/router/route.jinja`
and the last 12 rows of `router.jsonl` (new wordings, to check those rules generalise) were added.

**After those changes, same day (119 rows, no failed LLM calls): 118 / 119 correct (99.2%)**: rules
55 / 55, LLM 63 / 64, all 12 new rows right. One run. The only miss is `eh` with a thread open, which
is ambiguous. Report: `reports/router-full-20261226T113310Z.md`.

## Outfit compatibility on Re-PolyVore (Phase 4, scorer quality)

Polyvore outfits were put together by people, so the rule scorer (`pipelines/outfit_scoring.py`)
should rank a real outfit above the same outfit with one piece swapped for a random item of the
same slot. This measures the scorer without user feedback. `run` needs no LLM and no keys.

```bash
python -m evals.compat_eval run                   # sheet labels + pixel colours (default)
python -m evals.compat_eval run --source pixels   # colour only
python -m evals.compat_eval run --source claude   # full tags by Claude (after `apply-claude`)
python -m evals.compat_eval run --source gemini   # tags from the app's vision pipeline (after `gemini`)
python -m evals.export_tags_xlsx                  # Excel: every item with photo + tags, outfit scores
```

Rebuilding the data (needs `POLYVORE_DIR`, default `../Threadline-data`, with `re_polyvore_items.csv`):
`sample --n 300` -> `colors` -> `sheets` -> label the sheets -> `apply-labels FILE`.
`gemini --max-calls N` tags the same items with `analyze_garment` (saves after every call, so a
quota stop keeps what was paid for). The contact sheets go to `$POLYVORE_DIR/compat_eval_work/`.

| File | Rows | What |
| --- | --- | --- |
| `data/polyvore_sample.jsonl` | 300 outfits / 1,098 items | seed 7; 181 top+bottom+shoes, 119 one_piece+shoes; outerwear and one bag when the outfit has exactly one |
| `data/polyvore_tags.jsonl` | 1,098 | `pixels` (colour from the image, white background removed) and `labels` per item |
| `data/polyvore_claude_tags.txt` | 1,098 | `sheet,cell,type\|name\|material\|seasons`: the rest of the fields `analyze_garment` returns, by Claude on 2026-12-16 from the same sheets; `apply-claude` merges them with the sheet labels into `claude` tags. Same scores as `labels` (the scorer reads colour, pattern, formality, style; seasons only matter when a request names one) |
| `data/polyvore_sheet_labels.txt` | 1,098 | `sheet,cell,formality,pattern,styles[,colour fix]`, labelled by Claude on 2026-12-16 from contact sheets shuffled across outfits, so the labeller never saw which pieces were worn together |

Category map: top -> top; pants, skirt -> bottom; dress, jumpsuit -> dress; shoes -> footwear;
outwear -> outerwear; bag -> accessory. Jewellery, eyewear, hats etc. are not used.

Measures: **pairwise** = real outfit vs one-slot swap, 3 swaps per non-accessory slot, ties count
half (random 50%). **FITB** = one hidden core piece, pick it from 4 candidates (random 25%). The
scorer gets an empty `OutfitRequest`, so this tests "do these pieces go together", not "does this
fit the request". The weight search tries every weight set on a 0.05 grid, tuned on half the
outfits and scored on the other half.

### Results, 2026-12-16 (current weights: colour 0.30, formality 0.30, pattern 0.15, style 0.25)

| Tags | Pairwise | FITB | Notes |
| --- | --- | --- | --- |
| labels | **64.1%** (seeds 1-5: 62.6-64.1%) | **38.8%** (33.7-39.6%) | ties 14-16% |
| pixels (colour only) | 53.8% | 28.4% | ties 72% |

Each sub-score alone (labels, seed 7): style 59.1%, formality 57.2%, colour 53.8%, pattern 51.9%.
Colour and pattern tie in about 70% of pairs: most Polyvore pieces are neutrals or solids, and the
colour rules score any outfit with at most one accent colour at 1.0.

Weight search: tuned weights score 62.0-64.6% held out vs 62.5-64.1% for the current ones,
within noise on every seed. **The current weights are fine. The limit is what the sub-scores can
tell apart.** The best candidates to improve next are colour (judge neutral combinations, e.g.
black + brown, and tone/saturation instead of only accent pairs) and pattern (which pattern
pairs work).

Limits: one labeller (Claude), not the app's Gemini tags, so the numbers measure the scorer on
clean tags; run `gemini` + `run --source gemini` to measure the full pipeline. Polyvore is
mostly women's fashion from 2007-2018 product photos. A random swap is an easy negative, so these
numbers are an upper bound on how well the scorer separates close outfits.

## Open

- Gemini free-tier quota runs out within ~100 calls. The Cohere fallback did not save those
  calls: on 2026-11-29 one direct call to it returned `401 UnauthorizedError`, so the
  `COHERE_API_KEY` in `.env` is rejected (invalid or revoked). Until it is replaced the app has no
  working LLM fallback; the parser falls back to keywords and the reasons to templates.
- Run `parse --mode llm` once the quota resets.
