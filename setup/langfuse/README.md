# Langfuse (self-hosted, local)

## Why we use it

Threadline makes LLM calls in several places: garment analysis, the outfit
parser and stylist, and the `/chat` router. Langfuse lets us see what those calls do:

- **Traces:** every LLM / LangGraph run with its input, output, user id and flow tag,
  so you can find out why a user got a bad outfit.
- **Cost and latency:** tokens, cost and time per call and per flow.
- **Prompt versions:** the templates in `prompts/` are pushed to Langfuse and the app
  loads the `production` version. If Langfuse is down, the app uses the local file.
- **Scores and evals:** feedback and eval results are attached to the trace they came from.

We self-host it so traces and user data stay on our machines, and there is no usage limit.

Our code talks to it through `helper/observability.py`. Langfuse is **optional**:
without keys in `.env`, the app runs normally with tracing turned off.

## 1. Clone and start Langfuse

Langfuse is not part of this repo. We use Langfuse's official `docker-compose.yml`
instead of copying it here, because it changes between releases (web, worker,
Postgres, ClickHouse, Redis, MinIO).

Clone it **next to** this repo, not inside it:

```bash
cd ~/Projects            # or the folder that holds Threadline-AI-Agent
git clone https://github.com/langfuse/langfuse.git
cd langfuse
```

Open `docker-compose.yml` and replace every value marked `# CHANGEME` (secrets and
passwords). Then start it:

```bash
docker compose up -d --pull always
```

The first start takes a few minutes. The UI is at http://localhost:3000.

### Ports

| What | Port |
| --- | --- |
| Langfuse UI | 3000 |
| Langfuse MinIO | 9090 |
| Our API | 8000 |
| Threadline-FE app | 3001 (`CORS_ALLOWED_ORIGINS`) |
| Our Mongo / Redis / Weaviate (`setup/docker-compose.yml`) | `MONGODB_PORT`, `REDIS_PORT`, 8080 + 50051 |

If `docker compose up` fails with `port is already allocated`, a Langfuse service is using
a port we already use (for example Redis on 6379). In Langfuse's `docker-compose.yml`,
change the **left** number of that port mapping (e.g. `6380:6379`). Langfuse's
containers talk to each other inside Docker, so this doesn't break anything.

## 2. Create API keys

In the UI: sign up, create an organisation and a project named `threadline`,
then Settings -> API Keys -> Create. Put them in this repo's `.env`:

```
LANGFUSE_ENABLED=true
LANGFUSE_PUBLIC_KEY="pk-lf-..."
LANGFUSE_SECRET_KEY="sk-lf-..."
LANGFUSE_HOST="http://localhost:3000"
LANGFUSE_PROMPT_LABEL="production"
```

## 3. Push prompts

From the repo root:

```bash
python -m scripts.sync_prompts --dry-run   # see what would change
python -m scripts.sync_prompts             # create versions, label `production`
```

Re-run it whenever a file in `prompts/` changes. At runtime the app loads the
`production` version and falls back to the local file if Langfuse is down.

## 4. Check it works

Start the API, upload a garment and call `POST /api/v1/closet/items/{id}/analyze`.
In Langfuse -> Traces you should see `closet_analyze` with the user id, the
`flow:closet_analyze` tag, the Gemini generation (tokens, cost, latency) and the
linked prompt version.

## Stop / upgrade

Run these in the `langfuse` folder:

```bash
docker compose down                  # stop, keep data
docker compose up -d --pull always   # upgrade to the latest release
```
