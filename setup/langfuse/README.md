# Langfuse (self-hosted, local)

Langfuse records every LLM / LangGraph run: traces, tokens, cost, latency,
prompt versions, scores and evals. Our code talks to it through
`helper/observability.py`; without keys the app runs normally with tracing off.

We use Langfuse's official `docker-compose.yml` instead of copying it here,
because it changes between releases (web, worker, Postgres, ClickHouse, Redis,
MinIO). Keep the checkout outside this repo.

## 1. Start Langfuse

```bash
cd ~/Projects
git clone https://github.com/langfuse/langfuse.git
cd langfuse
# Edit docker-compose.yml: replace every value marked `# CHANGEME`
docker compose up -d --pull always
```

The UI is at http://localhost:3000. MinIO uses host port 9090.
Our Mongo (27017), Redis and Weaviate run from separate compose files and do not clash,
as long as nothing else of ours is on 3000 or 9090.

## 2. Create keys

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

## Upgrade / stop

```bash
docker compose down            # stop, keep data
docker compose up -d --pull always   # upgrade
```
