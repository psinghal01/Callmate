import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from config import settings
from services.db import close_http_client, close_pool, fetch_val
from services.embeddings import close_client as close_embeddings_client
from services.llm_client import close_clients

from routers.twilio_webhook import router as webhook_router
from routers.twilio_stream import router as stream_router
from routers.demo_stream import router as demo_router
from routers.demo_knowledge import router as demo_knowledge_router, sweep_expired_ephemerals
from routers.knowledge import router as knowledge_router
from routers.conversations import router as conversations_router
from routers.stats import router as stats_router
from routers.settings_router import router as settings_router


async def _periodic_ephemeral_sweep() -> None:
    while True:
        await asyncio.sleep(900)
        try:
            await sweep_expired_ephemerals()
        except Exception as exc:
            print(f"[Main] ephemeral sweep error: {exc}")


@asynccontextmanager
async def lifespan(_: FastAPI):
    try:
        await sweep_expired_ephemerals()
    except Exception as exc:
        print(f"[Main] startup sweep skipped: {exc}")
    sweep_task = asyncio.create_task(_periodic_ephemeral_sweep())
    try:
        yield
    finally:
        sweep_task.cancel()
        try:
            await sweep_task
        except asyncio.CancelledError:
            pass
        await close_clients()
        await close_embeddings_client()
        await close_http_client()
        await close_pool()


app = FastAPI(title="Callmate Voice AI", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(webhook_router)
app.include_router(stream_router)
app.include_router(demo_router)
app.include_router(demo_knowledge_router)
app.include_router(knowledge_router)
app.include_router(conversations_router)
app.include_router(stats_router)
app.include_router(settings_router)


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/keep-warm")
async def keep_warm():
    """Verify PostgreSQL connectivity."""
    try:
        await fetch_val("SELECT 1")
        return {"ok": True, "db": "connected"}
    except Exception as e:
        return JSONResponse({"ok": False, "error": str(e)[:200]}, status_code=503)


_static = Path(__file__).parent / "static"
app.mount("/demo", StaticFiles(directory=str(_static), html=True), name="demo")
