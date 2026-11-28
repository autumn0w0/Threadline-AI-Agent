# Threadline AI Agent

Backend for Threadline, a fashion assistant built around a digital closet.
Product scope lives in `fashion_product_requirements.docx`; the build order
lives in the "Threadline AI — Execution Plan" doc.

## Status

| Area | State |
| --- | --- |
| Digital closet (FR-01 to FR-04): upload, AI garment analysis, edit, filter, delete | Done |
| AI foundation: LangChain models, Langfuse tracing, prompt versions | Done (Phase 1) |
| Outfit recommendation (FR-05, FR-06) as a LangGraph flow | Next (Phase 2) |
| Router agent + match a found item (FR-08) | Planned (Phase 3) |
| Feedback, evals, metrics (FR-07) | Planned (Phase 4) |
| Shopping + inspiration (FR-09, FR-10) | Later (Phase 5) |

## Project structure

```text
ai_agent/     FastAPI app and HTTP routes (/api/v1/health, /api/v1/closet)
helper/       Settings, logger, DB clients (Mongo, Redis, Weaviate, S3), LLM layer
pipelines/    Multi-step workflows (garment analysis, DB/collection creation)
prompts/      Jinja prompt templates, versioned in Langfuse
data/         Pydantic schemas and the garment taxonomy
scripts/      One-off tools (e.g. sync_prompts.py)
setup/        docker-compose files for Mongo, Redis, Weaviate; Langfuse guide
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

Each service has its own compose file in `setup/`. Pass `--env-file .env` so
Docker reads the ports and passwords from the repo-root `.env`. Without it,
Docker looks for a `.env` file next to the compose file.

```bash
docker compose --env-file .env -f setup/mongo/docker-compose.yml up -d
docker compose --env-file .env -f setup/redis/docker-compose.yml up -d
docker compose --env-file .env -f setup/weaviate/docker-compose.yml up -d
docker ps        # threadline-mongo, threadline-redis, threadline-weaviate should be "Up"
```

| Service | Container | Host port |
| --- | --- | --- |
| MongoDB 8.0 | `threadline-mongo` | `27017` (`MONGODB_PORT`) |
| Redis 7 | `threadline-redis` | `6379` (`REDIS_PORT`) |
| Weaviate 1.30 | `threadline-weaviate` | `8080` HTTP, `50051` gRPC |

> The Mongo root user is created only the **first** time the container starts with an
> empty volume. If you change `MONGODB_USERNAME` or `MONGODB_PASSWORD` later, run
> `docker compose --env-file .env -f setup/mongo/docker-compose.yml down -v`.
> This **deletes local Mongo data**. Then start the container again.

### 5. Create the MongoDB collections

```bash
python pipelines/db_creation.py
```

This creates `users`, `closet_items` and `closet_drafts` with validation rules and
indexes. `closet_drafts` gets a TTL index, so drafts expire on their own. It is safe to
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
docker compose --env-file .env -f setup/mongo/docker-compose.yml down       # stop, keep data
docker compose --env-file .env -f setup/mongo/docker-compose.yml down -v    # stop and DELETE data
```

(Same for `redis` and `weaviate`.)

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
only their keys. Redis is for short-lived cache, Weaviate for vector search later.
