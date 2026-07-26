from pathlib import Path
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from services.db import get_db, run

from routers.twilio_webhook import router as webhook_router
from routers.twilio_stream import router as stream_router
from routers.demo_stream import router as demo_router
from routers.demo_knowledge import router as demo_knowledge_router, sweep_expired_ephemerals
from routers.knowledge import router as knowledge_router
from routers.conversations import router as conversations_router
from routers.stats import router as stats_router
from routers.settings_router import router as settings_router

app = FastAPI(title="Aria Voice AI")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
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


@app.on_event("startup")
async def _startup_cleanup():
    # Remove any ephemeral demo businesses left over from previous runs
    await sweep_expired_ephemerals()


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/keep-warm")
async def keep_warm():
    """Touch Supabase (and wake this Railway container) so the free-tier ~7-day
    idle timer never pauses the DB. Hit by a scheduled GitHub Action every few hours."""
    try:
        db = get_db()
        await run(lambda: db.table("businesses").select("id").limit(1).execute())
        return {"ok": True, "supabase": "touched"}
    except Exception as e:
        return JSONResponse({"ok": False, "error": str(e)[:200]}, status_code=503)


# Serve the browser demo test page at /demo
_static = Path(__file__).parent / "static"
app.mount("/demo", StaticFiles(directory=str(_static), html=True), name="demo")
