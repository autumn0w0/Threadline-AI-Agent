# Phase 3 QA report: metagross-phase3

**Verdict: PASS**

| | |
| --- | --- |
| Branch tested | `metagross-phase3` |
| Commit tested | `cfa2853` (includes `322781c`, the BUG-1..7 fixes, and `3e37a7a`, the BUG-8/9 fixes) |
| Target | `autmn_dev` |
| Tester | Gengar (QA), 2026-11-29 |
| Scope | Router at `/chat`, match a found item at `/match` (FR-08), refine on match threads |

## 1. Test plan

1. **Automated suite (mocked LLM)**: full `pytest`, including the Phase 3 edge-case file `test/test_phase3_edge_cases.py`, which covers:
   - owner isolation on `/match`, `/chat` and refine
   - a found item in each slot: dress, shoes, outerwear, accessory
   - a found item whose formality is far from the request
   - refine trying to exclude the found item
   - router misroutes: mixed closet and outfit questions, short refines with no thread, non-English text, empty, whitespace-only and too-long messages
   - the grounding check against body language and foreign IDs, including `fnd_` IDs
2. **Live API smoke test** (`scripts/qa_smoke_phase3.py`) against local Mongo, Redis, Weaviate and S3 with the real Gemini LLM. It runs as test user `qa_user` and walks recommend, refine, match (analyze, outfits, refine), every `/chat` intent, the whitespace message, the other-user 404 and delete.
3. **Browser check**: the Streamlit test UI's *Match & chat* page, driven in a browser. It covers upload and analyse, confirm and match, and a chat closet question.

## 2. Results

| Check | Result |
| --- | --- |
| pytest, all files | **128 passed**, 0 failed, 0 expected failures |
| Edge-case tests | 55 pass. The 14 tests that were expected to fail on 1dedb81 now pass, and their assertions were not changed. |
| Live smoke test | **15/15 pass** (about 15 LLM calls). A second run with the added BUG-8/9 checks gave **21/21 pass** |
| Browser: upload and analyse | Pass: the green t-shirt was read as top / t-shirt (screenshot 1) |
| Browser: confirm and match | Pass: 3 outfits, each with the found item marked *new piece* (screenshot 2) |
| Browser: chat closet question | Pass: "how many dress shoes do I have?" was routed by rules to closet_query and answered "You have 2 pairs of shoes." (screenshot 3) |

Live results, in order:

| Step | Status | Notes |
| --- | --- | --- |
| recommend "Dinner with friends, smart casual" | 200 | 3 outfits, LLM reasons |
| refine "swap the shoes for something more casual" | 200 | loafers swapped for sneakers |
| match analyze (drawn green tee) | 200 | top / t-shirt |
| match outfits "weekend brunch" | 200 | 3 outfits, found item in each, `owned=false` |
| match refine "make it a bit dressier" | 200 | found item kept, blazer added |
| /chat "How many tops do I have?" | 200 | closet_query, rules, "You have 2 tops." |
| /chat interview | 200 | recommend, rules |
| /chat "swap the shoes" (3rd turn) | 200 | refine. **BUG-8 fixed**: shoes are back, with the note "You've now seen all your shoes for this request, so earlier picks are back in." |
| /chat match "Would this work for the office?" | 200 | match, rules |
| /chat "hello, what can you do?" | 200 | other, LLM |
| /chat Spanish wedding request | 200 | recommend, LLM. **BUG-9 fixed**: the note is "None of your shoes can be used here (they don't fit this request)." |
| /chat `"   "` | 422 | **BUG-1 fixed** |
| refine as another user | 404 | |
| delete found item | 204 | |

Second run (script commit 116ab3d, API on cfa2853):

| Check | Result |
| --- | --- |
| Double swap: recommend, then "swap the shoes", then "swap the shoes" again on a new thread | All 3 outfits have shoes, with the note "You've now seen all your shoes for this request, so earlier picks are back in." |
| Formal wedding: "Black tie wedding, formal" (qa_user owns only smart-casual and casual shoes) | The note is "None of your shoes can be used here (they don't fit this request)." with no "Add shoes" |

## 3. Bugs

All 9 bugs found during this QA cycle are fixed and verified.

| ID | Severity | Summary | Status |
| --- | --- | --- | --- |
| BUG-1 | Medium | A whitespace-only `/chat` message got past validation and reached the routing LLM | Fixed, verified with a test and live |
| BUG-2 | Medium | The words "date", "work" and "look" sent non-outfit questions to `recommend`, costing 2 LLM calls | Fixed, verified with a test |
| BUG-3 | Low | "dress shoes" was read as category dress | Fixed, verified with a test and in the browser |
| BUG-4 | Low | The closet answer said "You have 1 dresses." | Fixed, verified with a test |
| BUG-5 | Low | Upper-case `FND_`/`ITM_` IDs got past the grounding check | Fixed, verified with a test |
| BUG-6 | Medium | Body comments without the listed words ("petite", "elongates", "hourglass") passed the grounding check (PRD 11) | Fixed, verified with a test |
| BUG-7 | Low | Garment terms "hip-length" and "mid-weight" were flagged as body comments | Fixed, verified with a test |
| BUG-8 | Medium | Refine exclusions piled up across turns, so a second "swap the shoes" removed all shoes | Fixed, verified live |
| BUG-9 | Low | The note "Add shoes to your closet" appeared when the user owns shoes that don't fit the request | Fixed, verified live |

Also fixed: the closet count is no longer capped at 500, and running analyse again on a confirmed found item now returns 409.

## 4. Known issues (not blocking)

- **Refine silently ignores an exclusion of the found item.** This is by design: the found item stays in every outfit. The owner has logged a note to the user for Phase 4 UX.
- **New body-language words can cause false positives.** `taller` and `slimmer` are now flagged even in garment phrases such as "a taller heel" or "a slimmer fit". The cost is only a stylist retry and then template reasons. Low priority.
- **A rate limit falls back gracefully.** During the browser run Gemini returned a rate-limit error. The graph fell back to the keyword parse and template reasons and still returned 3 valid outfits (`reason_source=template`). This is the intended fallback, not a bug.
- **One browser run did not show outfits.** The first "Confirm & match" click, made straight after typing in the "What for?" box, did not display the outfits, although the API returned 200. A second click displayed them. This could not be reproduced, and it is limited to the Streamlit test UI.

## 5. Screenshots

1. Found item uploaded and analysed: `phase3-qa/01-match-analyse.png`
2. Outfits built around the found item, badged *new piece*: `phase3-qa/02-match-outfits.png`
3. Chat closet question routed by rules: `phase3-qa/03-chat-closet-query.png`

## 6. Environment

- Local only: Docker `threadline-mongo`, `threadline-redis` and `threadline-weaviate`, `pipelines/db_creation.py` re-run, `uvicorn` on :8765, Streamlit on :8599.
- Test user: `qa_user`, whose 9 hand-entered closet items were left for future runs. No other user's data was read or changed. Found items created during testing were deleted.
- Reproduce: `.venv/bin/python -m pytest`, then `python scripts/qa_smoke_phase3.py report.json` with the API on :8765.
