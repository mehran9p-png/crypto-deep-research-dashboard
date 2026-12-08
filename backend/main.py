from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import logging
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from backend.api.routes import router as api_router
from backend.collectors.etf_collector import collect_etf_flows
from backend.collectors.market_collector import collect_market_data
from backend.collectors.news_collector import collect_news_feeds
from backend.collectors.whale_collector import collect_whale_data
from backend.config import BASE_DIR
from backend.database import init_db, session_scope
from backend.scheduler import shutdown_scheduler, start_scheduler
from backend.services.briefing_service import generate_morning_briefing

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

FRONTEND_DIR = BASE_DIR / "frontend"


async def _initial_seed_sync() -> None:
    await asyncio.sleep(1.0)
    with session_scope() as db:
        try:
            await collect_market_data(db)
        except Exception as exc:
            logger.warning("Initial market sync failed: %s", exc)
        try:
            await collect_etf_flows(db)
        except Exception as exc:
            logger.warning("Initial ETF sync failed: %s", exc)
        try:
            await collect_whale_data(db)
        except Exception as exc:
            logger.warning("Initial whale sync failed: %s", exc)
        try:
            await collect_news_feeds(db)
        except Exception as exc:
            logger.warning("Initial news sync failed: %s", exc)
        try:
            generate_morning_briefing(db)
        except Exception as exc:
            logger.warning("Initial briefing generation failed: %s", exc)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    start_scheduler()
    seed_task = asyncio.create_task(_initial_seed_sync())
    try:
        yield
    finally:
        seed_task.cancel()
        shutdown_scheduler()


app = FastAPI(
    title="Crypto Intelligence Dashboard API",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router)

if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


@app.get("/", include_in_schema=False)
def serve_index() -> FileResponse:
    index_file = FRONTEND_DIR / "index.html"
    if not index_file.exists():
        return FileResponse(path=str(BASE_DIR / "README.md"))
    return FileResponse(path=str(index_file))
