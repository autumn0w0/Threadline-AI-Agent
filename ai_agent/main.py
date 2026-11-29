from contextlib import asynccontextmanager

from fastapi import FastAPI

from ai_agent.api.routes import chat, closet, health, match, outfits
from helper import observability
from helper.settings import settings


@asynccontextmanager
async def lifespan(_: FastAPI):
    yield
    observability.flush()  # send any traces still buffered


app = FastAPI(title=settings.app_name, version="0.1.0", debug=settings.debug, lifespan=lifespan)
app.include_router(health.router, prefix=settings.api_prefix)
app.include_router(closet.router, prefix=settings.api_prefix)
app.include_router(outfits.router, prefix=settings.api_prefix)
app.include_router(match.router, prefix=settings.api_prefix)
app.include_router(chat.router, prefix=settings.api_prefix)


@app.get("/")
def root() -> dict[str, str]:
    return {"name": settings.app_name, "status": "running"}
