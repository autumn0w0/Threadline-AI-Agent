from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from ai_agent.api.routes import chat, closet, feedback, health, match, me, outfits
from helper import observability
from helper.settings import settings


@asynccontextmanager
async def lifespan(_: FastAPI):
    yield
    observability.flush()  # send any traces still buffered


app = FastAPI(title=settings.app_name, version="0.1.0", debug=settings.debug, lifespan=lifespan)
if settings.cors_origins:
    # Only the listed origins; X-User-Id is the temporary identity header until real auth lands
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Content-Type", "X-User-Id"],
    )
app.include_router(health.router, prefix=settings.api_prefix)
app.include_router(closet.router, prefix=settings.api_prefix)
app.include_router(outfits.router, prefix=settings.api_prefix)
app.include_router(match.router, prefix=settings.api_prefix)
app.include_router(chat.router, prefix=settings.api_prefix)
app.include_router(feedback.router, prefix=settings.api_prefix)
app.include_router(me.router, prefix=settings.api_prefix)


@app.get("/")
def root() -> dict[str, str]:
    return {"name": settings.app_name, "status": "running"}
