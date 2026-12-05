from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .config import get_settings
from .db import Base, engine
from .routers import admin, agent, participant


@asynccontextmanager
async def lifespan(_: FastAPI):
    # Dev convenience. Before the pilot, switch to Alembic migrations (see docs/data-model.md).
    Base.metadata.create_all(engine)
    yield


app = FastAPI(
    title="HEC negotiation platform: session service",
    version="0.1.0",
    description="Creates one isolated session per participant, assigns role, agent design and "
    "values, and stores events, turns, model calls, audio files and outcomes.",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origins,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)
app.include_router(participant.router)
app.include_router(agent.router)
app.include_router(admin.router)


@app.get("/healthz", tags=["ops"])
def healthz():
    return {"ok": True}
