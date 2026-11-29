# Threadline test UI

A small Streamlit app for testing the backend by hand.

```bash
# from the repo root, inside the project venv
pip install -r ui/requirements.txt
uvicorn ai_agent.main:app --reload --port 8000     # terminal 1
streamlit run ui/app.py                           # terminal 2 -> http://localhost:8501
```

Install it into the **project venv**: the Scoring sandbox imports the repo's code, and
Dev tools runs pytest and the scripts with the same Python.

## Pages

| Page | What it tests |
| --- | --- |
| Status | API up, `/health`, Mongo reachable, closet size for the current user |
| Closet | Full add flow (upload-url → S3 PUT → analyze → review → save), browse with every filter, edit (PATCH) and delete |
| Outfits | `/outfits/recommend` and `/refine` on one thread: parsed request, ranked outfits, sub-scores, reasons, swaps, template fallback |
| Match & chat | Phase 3: upload a found item → analyse → confirm → outfits built around it (new piece is badged), refine the match; `/chat` with the router's intent and source shown per message |
| Scoring sandbox | `pipelines/outfit_scoring.score_outfits` run in-process on the fake closet or your real one: no LLM, shows why items were dropped |
| Dev tools | Run pytest (pick files, `-k`, `-x`, `--lf`), seed / clear the demo closet, `db_creation`, `sync_prompts`, S3 check, a raw API explorer, and a log of every request the UI made |

The sidebar sets the API URL and the `X-User-Id` every call uses (default `demo_user`,
which matches `scripts/seed_demo_closet.py`). Fastest start: Dev tools → Seed demo closet,
then Outfits.
