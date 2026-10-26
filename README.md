# Threadline AI Agent

Backend foundation for Threadline, a fashion assistant built around a digital
closet. The initial structure supports three product workflows: outfit
recommendations from owned clothes, matching a found item to the closet, and
fashion discovery/inspiration.

## Project structure

```text
ai_agent/     FastAPI application and HTTP routes
helper/       Shared settings and MongoDB, Redis, Weaviate, and LLM clients
pipelines/    Multi-step product and AI workflows
data/         Schemas and reference or seed data
setup/        Dockerfile and local service definitions
test/         Automated tests
```

## Run locally

1. Create a virtual environment and install `requirements.txt`.
2. Copy `.env.example` to `.env` and add an LLM API key when needed.
3. Start the databases and API with `docker compose -f setup/docker-compose.yml up --build`.
4. Open `http://localhost:8000/docs` for the FastAPI interface or
   `http://localhost:8000/api/v1/health` for the health endpoint.

The app currently provides a health endpoint and reusable connection helpers.
The recommendation and garment processing workflows are the next implementation
step. MongoDB stores closet records, Redis is available for caching and short
lived state, and Weaviate is available for vector search. Keep original garment
images in object storage when that is added; store their references in MongoDB.
