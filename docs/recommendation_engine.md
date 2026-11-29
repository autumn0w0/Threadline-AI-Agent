# Recommendation engine: how it works today and where it's going

Written 2026-11-28. Covers the outfit recommendation flow (FR-05, FR-06).

## How it works today

`ai_agent/agents/outfit_graph.py` runs a LangGraph flow:

```text
parse_request -> fetch_closet -> score -> stylist -> grounding_check -> END
```

| Step | LLM? | What it does |
| --- | --- | --- |
| `parse_request` | Yes (temp 0) | Turns free text into an `OutfitRequest`: occasion, formality, season, weather, outerwear, colours, keep/exclude items. Falls back to `keyword_request()` if the call fails. |
| `fetch_closet` | No | Loads the user's own items from Mongo (max 500). Drops parsed IDs the user doesn't own. |
| `score` | No | `pipelines/outfit_scoring.py`. Filters items, builds outfits (top+bottom+shoes or dress+shoes, plus optional outerwear and accessory), scores them, picks the top 3 with little overlap, and adds 2 swaps per slot. |
| `stylist` | Yes (temp 0.4) | Writes a summary and reasons for each outfit, citing item IDs. |
| `grounding_check` | No | Re-checks ownership. Rejects foreign IDs, missing outfits and body-related language. One stylist retry, then template reasons. |

**The scoring engine picks the outfits. The LLM only reads the request and explains.**

How the score is built:

- Four sub-scores: colour harmony, formality match, pattern balance and style fit.
- Weights are 30/30/15/25. For business formality and above they shift to 25/40/15/20.
- Each missing core slot multiplies the score by 0.85.
- Less-worn items get a small boost.

Refines (`POST /api/v1/outfits/{thread_id}/refine`) continue from the state saved in MongoDB (`outfit_checkpoints`).

## Cost today

- 2 LLM calls per request (3 with a stylist retry) on `gemini-3.5-flash-lite` ($0.30 per 1M input tokens, $2.50 per 1M output tokens).
- Estimated ~2,400 input and ~550 output tokens per request, which is about **$0.002 per request**.
- 10,000 requests a day comes to roughly $600 a month.
- These are estimates. Check real token counts in Langfuse.

Garment photo analysis is a separate cost, paid once per uploaded item.

## Plan: call the LLM only when it's needed

### Step 1: LLM on demand (can build now)

- **Parsing:** use structured input from the app (dress code, season and weather chips), then `keyword_request()`. Call the LLM parser only for free text the keyword parser can't handle.
- **Explanations:** return `template_explanations()` by default. Call the stylist only when the user asks "why this outfit?" (new endpoint or flag).
- Expected result: most requests make zero LLM calls, cutting LLM spend by about 70–90%.
- Optional: cache results keyed by closet version + request, since scoring is deterministic. Use Gemini context caching for the fixed prompt parts (taxonomy lists).

### Step 2: Collect feedback (Phase 4, needed before any ML)

- Log per-outfit events: shown, liked, skipped, swapped (which slot and which item), worn.
- Store them with the request, the outfit's items and its sub-scores, so they can be used as training rows later.
- The rule-based engine stays the cold-start default for new users.

### Step 3: Learned ML engine

- **Learned ranker:** e.g. LightGBM or logistic regression on sub-scores, item features and user features, trained on step 2 feedback. It replaces the fixed weights with per-user taste.
- **Visual compatibility:** garment image embeddings (Weaviate is already in the stack) plus a "goes together" model trained on a public outfit dataset such as Polyvore.
- After this, the LLM only handles conversation and optional explanations. Recommendations come from our own models.

**Caution:** don't train ML before real feedback exists. Without it, a model will likely do worse than the current rules.
