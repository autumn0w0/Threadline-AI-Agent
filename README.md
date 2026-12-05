# Threadline AI Agent

Backend for Threadline, a fashion assistant built around a digital closet.
Product scope lives in `fashion_product_requirements.docx`; the build order
lives in the "Threadline AI — Execution Plan" doc.

## Status

| Area | State |
| --- | --- |
| Digital closet (FR-01 to FR-04): upload, AI garment analysis, edit, filter, delete | Done |
| AI foundation: LangChain models, Langfuse tracing, prompt versions | Done (Phase 1) |
| Outfit recommendation (FR-05, FR-06) as a LangGraph flow | Done (Phase 2) |
| Router agent (`/chat`) + match a found item (FR-08) | Done (Phase 3) |
| Feedback, evals, metrics (FR-07) | In progress (Phase 4): feedback API, preferences, personal ranking, router eval done |
| Shopping + inspiration (FR-09, FR-10) | Later (Phase 5) |

## Project structure

```text
ai_agent/     FastAPI app and HTTP routes (/api/v1/health, closet, outfits, match, chat)
  agents/     LangGraph flows, the router and their closet tools (outfit_graph.py, router.py)
helper/       Settings, logger, DB clients (Mongo, S3), LLM layer (LangChain models, prompts)
pipelines/    Multi-step workflows (garment analysis, outfit scoring, DB/collection creation)
prompts/      Jinja prompt templates, versioned in Langfuse
data/         Pydantic schemas and the garment taxonomy
docs/         Design notes (recommendation_engine.md: how recommendations work + ML roadmap)
scripts/      One-off tools (e.g. sync_prompts.py)
setup/        docker-compose.yml (Mongo, Redis, Weaviate), Langfuse and S3 guides
test/         pytest suite (Mongo, S3 and LLMs are mocked)
```

## Setup from scratch

Run every command from the repo root (`Threadline-AI-Agent/`).

### 1. Prerequisites

- Python 3.10+
- Docker Desktop (includes `docker compose`)
- An AWS S3 bucket for closet images, plus an IAM user with access to it
- A Google AI (Gemini) API key and a Cohere API key

### 2. Python environment

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### 3. Environment file

```bash
cp .env.example .env
```

Fill in `.env`:

| Section | Keys | Notes |
| --- | --- | --- |
| MongoDB | `MONGODB_USERNAME`, `MONGODB_PASSWORD`, `MONGODB_PORT`, `MONGODB_DATABASE` | The Mongo container creates this root user on its first start |
| Redis | `REDIS_PORT`, `REDIS_PASSWORD` | The password is applied to the container |
| Weaviate | `WEAVIATE_PORT`, `WEAVIATE_GRPC_PORT` | Defaults are fine locally |
| AWS S3 | `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_REGION`, `S3_BUCKET_NAME` | Never commit `.env` or `*accessKeys*.csv` |
| LLMs | `GOOGLE_API_KEY`, `COHERE_API_KEY` | Gemini is primary, Cohere is the fallback |
| Langfuse | `LANGFUSE_*` | Optional; filled in at step 7 |

### 4. Start the databases (Docker)

Mongo, Redis and Weaviate run together from one compose file, `setup/docker-compose.yml`
(project `threadline`). Pass `--env-file .env` so Docker reads the ports and passwords
from the repo-root `.env`.

> **Always use `--env-file .env`.** Without it, Docker can't see the repo-root `.env`, so
> Mongo starts on the default port **27017** instead of `MONGODB_PORT`, and with **no
> username or password**. Redis starts without its password too. The app then fails with
> `ServerSelectionTimeoutError ... Connection refused`.
>
> To skip typing it, run this once per terminal (or add it to `~/.zshrc`):
>
> ```bash
> export COMPOSE_ENV_FILES=.env
> ```

```bash
docker compose --env-file .env -f setup/docker-compose.yml up -d
docker ps --format "table {{.Names}}\t{{.Ports}}"
# threadline-mongo must show 0.0.0.0:<MONGODB_PORT>->27017 (e.g. 27018->27017)
```

**Started them without `--env-file` by mistake?** Remove and start them again
(`-v` wipes the data so the Mongo user from `.env` gets created):

```bash
docker compose -f setup/docker-compose.yml down -v
docker compose --env-file .env -f setup/docker-compose.yml up -d
python pipelines/db_creation.py
```

**Coming from the old per-service files** (`setup/mongo`, `setup/redis`, `setup/weaviate`)?
Remove the old containers once; the new file reuses the same volumes, so data is kept:

```bash
docker rm -f threadline-mongo threadline-redis threadline-weaviate
docker compose --env-file .env -f setup/docker-compose.yml up -d
```

| Service | Container | Host port |
| --- | --- | --- |
| MongoDB 8.0 | `threadline-mongo` | `27017` (`MONGODB_PORT`) |
| Redis 7 | `threadline-redis` | `6379` (`REDIS_PORT`) |
| Weaviate 1.30 | `threadline-weaviate` | `8080` HTTP, `50051` gRPC |

> The Mongo root user is created only the **first** time the container starts with an
> empty volume. If you change `MONGODB_USERNAME` or `MONGODB_PASSWORD` later, run
> `docker compose -f setup/docker-compose.yml rm -sf mongo && docker volume rm mongo_mongo_data`.
> This **deletes local Mongo data**. Then start the stack again.

### 5. Create the MongoDB collections

```bash
python pipelines/db_creation.py
```

This creates `users`, `closet_items`, `closet_drafts`, `recommendation_requests` and
`recommendation_results` with validation rules and indexes. `closet_drafts` gets a TTL index, so drafts expire on their own. It is safe to
re-run: existing collections keep their data, and only validators and missing indexes are updated.

### 6. Check S3 (optional)

```bash
python test/s3_check.py   # upload -> exists -> presigned URL -> delete on the real bucket
```

### 7. Langfuse tracing (optional, recommended)

Follow [`setup/langfuse/README.md`](setup/langfuse/README.md): start Langfuse, create
API keys, put them in `.env`, then push the prompts:

```bash
python -m scripts.sync_prompts
```

Without Langfuse keys, the app runs normally with tracing off.

### 8. Run the API

```bash
uvicorn ai_agent.main:app --reload --port 8000
```

- Swagger UI: http://localhost:8000/docs
- Health check: http://localhost:8000/api/v1/health → `{"status": "ok"}`
- Closet endpoints are under `/api/v1/closet`. For now, every call needs an `X-User-Id`
  header, until real auth replaces it.

### Stop / reset

```bash
docker compose --env-file .env -f setup/docker-compose.yml down       # stop, keep data
docker compose --env-file .env -f setup/docker-compose.yml down -v    # stop and DELETE all data
```

## Photos that are not clothing

Every uploaded photo (closet and match) goes through the vision model, which first says what
kind of image it is (`image_kind`: `photo`, `product_screenshot`, `drawing`, `document`, `other`).

- `drawing`, `document` (ID, passport, card, receipt, anything with personal details) and
  `other` are rejected: the photo is **deleted from S3 at once**, nothing else the model said is
  kept, and `/analyze` returns 422 with a message saying why. Screenshots of real products are fine.
- A rejected closet photo can't then be saved by hand: `POST /closet/items` returns 409.
- Images are never sent to Langfuse: `helper/observability.py` turns off Langfuse's media upload
  and masks image data in every trace.
- Closet photos that were uploaded but never saved (the user gave up halfway) are removed by
  `python -m scripts.cleanup_photos --delete` (dry run without `--delete`; photos younger than 24 h
  are kept). Run it daily once there are real users. Found-item photos expire through the S3
  lifecycle rule instead (`setup/s3/README.md`).

After pulling this, run `python -m scripts.sync_prompts`: the app reads the `production` prompt
from Langfuse, so the new `image_kind` instructions only take effect once they are pushed.

## Outfit recommendations (Phase 2)

```text
parse_request -> fetch_closet -> score -> stylist -> grounding_check -> done
                                             ^              |
                                             +--- retry ----+   once, then template reasons
```

- `pipelines/outfit_scoring.py` picks the outfits with plain rules (eligibility, slots,
  colour / formality / pattern / style sub-scores, swaps). No LLM, so results are repeatable.
- The LLM only parses the request (`prompts/outfits/parse_request.jinja`) and writes
  the reasons (`prompts/outfits/stylist.jinja`). `grounding_check` rejects any item ID
  that is not in that outfit or not owned by the user, and any comment on the body.
- If the parser fails, a keyword fallback reads the dress code, season and "cold/rain".
  If the stylist fails twice, the user gets template reasons built from the sub-scores.
- Conversation state is saved per `thread_id` by the LangGraph MongoDB checkpointer
  (`outfit_checkpoints`, `outfit_checkpoint_writes`), so refine continues the last answer.

```bash
# new conversation
curl -X POST localhost:8000/api/v1/outfits/recommend -H "X-User-Id: user_1" \
  -H "Content-Type: application/json" -d '{"message": "Dinner with friends, smart casual"}'

# follow-up on the same thread
curl -X POST localhost:8000/api/v1/outfits/<thread_id>/refine -H "X-User-Id: user_1" \
  -H "Content-Type: application/json" -d '{"message": "swap the shoes"}'
```

After pulling Phase 2, re-run `python pipelines/db_creation.py` (new collections) and
`python -m scripts.sync_prompts` (new prompts).

## Match a found item + router (Phase 3)

**Match (FR-08):** show how a piece the user found works with their closet. The found
item is never added to the closet; it lives in `found_items` (deleted after 30 days) and
in the thread's saved state.

```text
POST /match/upload-url        -> found_item_id (fnd_...) + S3 upload URL; the app PUTs the photo
POST /match/{id}/analyze      -> AI-suggested attributes for the user to confirm
POST /match/{id}/outfits      -> confirmed details (+ optional message) -> outfits, each built around it
POST /outfits/{thread_id}/refine  -> "more formal", "swap the shoes" on that match thread
GET / DELETE /match/{id}      -> view / delete the found item and its photo
```

It reuses the outfit graph: the found item joins the candidates as a kept item, the
grounding check allows its ID, the stylist is told the user doesn't own it, and
response items carry `owned: false`. Product links are not supported yet; they need an
approved product source (FR-09, Phase 5).

**Router (`POST /chat`):** one entry point for the app. Clear messages are routed by
rules (no LLM); only unclear ones go to the LLM (`prompts/router/route.jinja`), and if
that fails the rules' best guess is used. `route_source` in the response says which.

| Intent | Example | Runs |
| --- | --- | --- |
| `recommend` | "what should I wear to a wedding?" | outfit graph, new thread |
| `refine` | "swap the shoes" + `thread_id` | outfit graph, same thread |
| `match` | any message + a confirmed `found_item_id` | outfit graph around the found item |
| `closet_query` | "how many black tops do I have?" | closet search; answer built from results, no LLM |
| `other` | "hi" | what the assistant can do |

After pulling Phase 3, re-run `python pipelines/db_creation.py` (new `found_items`
collection, `match` request kind) and `python -m scripts.sync_prompts` (new router prompt).

## Feedback + preferences (Phase 4, backend)

```bash
# feedback on one outfit of a result (owner only; 404 otherwise)
curl -X POST localhost:8000/api/v1/outfits/results/<result_id>/feedback -H "X-User-Id: user_1" \
  -H "Content-Type: application/json" -d '{"outfit_id": "<outfit_id>", "action": "like"}'

# preferences: every field optional; PUT replaces the whole set
curl -X PUT localhost:8000/api/v1/me/preferences -H "X-User-Id: user_1" -H "Content-Type: application/json" \
  -d '{"preferred_colors": ["navy"], "avoid_styles": ["boho"], "comfort": "high", "locale": "en-GB"}'
```

- `action` is one of `like`, `dislike`, `save`, `wear`, `skip`, `swap`. `slot` / `item_id` narrow it
  to one piece and must belong to that outfit. `swap` needs both, and `item_id` must be one of the
  user's own closet items. The event's `offered` is `true` when that piece was one of the swaps
  we showed for that slot, and `false` when the user picked it themselves.
- Each call stores one document in `feedback_events` and adds a short entry to
  `recommendation_results.feedback`. `wear` also increments `times_worn` and sets `last_worn_at`
  on the outfit's owned items; a second `wear` on the same outfit within 12 hours returns the first
  event with 200 and is not counted again.
- Preferences live in `users.preferences`: `preferred_colors`, `avoid_colors` (normalised with
  `data/taxonomy.py`; unknown colours are a 422), `preferred_styles`, `avoid_styles`,
  `comfort` / `modesty` (`low|medium|high`), `trend_appetite` (`classic|balanced|trend_forward`),
  `locale` (e.g. `en-GB`). A value can't be both preferred and avoided.
- CORS: browser origins allowed to call the API come from `CORS_ALLOWED_ORIGINS` in `.env`
  (comma-separated; default `http://localhost:3001`, the port the Threadline-FE app runs on,
  since Langfuse uses 3000).

After pulling, re-run `python pipelines/db_creation.py` (new `feedback_events` collection,
updated `users` validator).

Found-item photos now live under `found/{user_id}/` and closet photos under `closet/{user_id}/`.
`POST /api/v1/match/{id}/save-to-closet` turns a confirmed found item into a closet item and
copies its photo, so deleting one never deletes the other. Found photos expire through an
S3 lifecycle rule: see [`setup/s3/README.md`](setup/s3/README.md). It is not applied automatically.

## LLM on demand (Phase 4)

Most outfit requests now make no or one LLM call (docs/recommendation_engine.md, step 1):

| Request | Parser LLM | Stylist LLM |
| --- | --- | --- |
| `POST /outfits/recommend` with chips only (`occasion`, `formality`, `season`, `weather_context`, `style_preferences`, no `message`) | no (`parse_source: structured`) | no |
| any request with free text (`message`, refine, chat, match) | yes (keyword fallback if it fails) | no |
| any of the above with `"explain": true` | as above | yes (`reason_source: llm`) |
| `POST /outfits/results/{result_id}/explain` ("why this outfit?") | no | yes, once; later calls return the stored reasons |

By default the reasons are templates built from the sub-scores (`reason_source: template`). The
`/explain` endpoint grounding-checks the stylist's answer (one retry, then templates), stores the
reasons on the result and skips outfits whose items were deleted since.

## Personal ranking (Phase 4, FR-07)

`pipelines/personalization.py` turns each user's feedback (`feedback_events`: wear, save,
like, skip, dislike, swap) and saved preferences (`users.preferences`) into an **affinity**
per closet item, from -1 to 1. Older events count less: an event loses half its weight every
30 days.

- The scorer adds a `personal` sub-score (weight 0.25, the rule weights share the other 0.75).
  One disliked piece pulls an outfit down in full; liked pieces count on average.
- Saved `avoid_colors` become hard filters, and saved colours and styles fill in what a
  request leaves open. What the user asks for now always wins.
- A user with no feedback and no preferences gets exactly the rule ranking.
- The 0.25 weight is a starting value: enough for 2–3 consistent signals to reorder close
  outfits, not enough to override a clear rule gap (both cases are in
  `test/test_personalization.py`). Tune it with a replay eval once real feedback exists.
- Results now store each outfit's offered swaps (`recommendation_results.outfits[].swaps`).

## Tests

```bash
pytest
```

Tests need no running services or API keys: Mongo uses `mongomock`, S3 uses
`moto`, LLM calls are mocked, and Langfuse is disabled. `test/s3_check.py` is a
manual check against real S3 and is not collected by pytest.

## Storage

MongoDB holds closet records and (soon) recommendation requests/results and
LangGraph conversation state. Original garment images live in S3; Mongo stores
only their keys. Redis (cache) and Weaviate (vector search) run in docker-compose for later
phases; the app has no client code for them yet.
