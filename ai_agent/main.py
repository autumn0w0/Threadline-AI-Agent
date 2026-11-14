from fastapi import FastAPI

from ai_agent.api.routes import closet, health
from helper.settings import settings

app = FastAPI(title=settings.app_name, version="0.1.0", debug=settings.debug)
app.include_router(health.router, prefix=settings.api_prefix)
app.include_router(closet.router, prefix=settings.api_prefix)


@app.get("/")
def root() -> dict[str, str]:
    return {"name": settings.app_name, "status": "running"}
