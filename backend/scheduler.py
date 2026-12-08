from __future__ import annotations

import logging
from zoneinfo import ZoneInfo

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from backend.collectors.etf_collector import collect_etf_flows
from backend.collectors.market_collector import collect_market_data
from backend.collectors.news_collector import collect_news_feeds
from backend.collectors.whale_collector import collect_whale_data
from backend.config import settings
from backend.database import session_scope
from backend.services.briefing_service import generate_morning_briefing

logger = logging.getLogger(__name__)
TEHRAN_TZ = ZoneInfo("Asia/Tehran")

scheduler = AsyncIOScheduler(timezone=TEHRAN_TZ)


async def _job_market() -> None:
    try:
        with session_scope() as db:
            await collect_market_data(db)
    except Exception as exc:
        logger.error("Scheduled market job failed: %s", exc)


async def _job_etf() -> None:
    try:
        with session_scope() as db:
            await collect_etf_flows(db)
    except Exception as exc:
        logger.error("Scheduled ETF job failed: %s", exc)


async def _job_whales() -> None:
    try:
        with session_scope() as db:
            await collect_whale_data(db)
    except Exception as exc:
        logger.error("Scheduled whale job failed: %s", exc)


async def _job_news() -> None:
    try:
        with session_scope() as db:
            await collect_news_feeds(db)
    except Exception as exc:
        logger.error("Scheduled news job failed: %s", exc)


def _job_morning_briefing() -> None:
    try:
        with session_scope() as db:
            generate_morning_briefing(db)
    except Exception as exc:
        logger.error("Scheduled morning briefing job failed: %s", exc)


def start_scheduler() -> None:
    if scheduler.running:
        return

    scheduler.add_job(
        _job_market,
        trigger=IntervalTrigger(minutes=2),
        id="market_collector_job",
        replace_existing=True,
        max_instances=1,
    )
    scheduler.add_job(
        _job_etf,
        trigger=IntervalTrigger(minutes=30),
        id="etf_collector_job",
        replace_existing=True,
        max_instances=1,
    )
    scheduler.add_job(
        _job_whales,
        trigger=IntervalTrigger(minutes=15),
        id="whale_collector_job",
        replace_existing=True,
        max_instances=1,
    )
    scheduler.add_job(
        _job_news,
        trigger=IntervalTrigger(minutes=10),
        id="news_collector_job",
        replace_existing=True,
        max_instances=1,
    )
    scheduler.add_job(
        _job_morning_briefing,
        trigger=CronTrigger(
            hour=settings.briefing_hour_tehran,
            minute=settings.briefing_minute_tehran,
            timezone=TEHRAN_TZ,
        ),
        id="morning_briefing_job",
        replace_existing=True,
        max_instances=1,
    )

    scheduler.start()
    logger.info(
        "Scheduler started (briefing at %02d:%02d Asia/Tehran).",
        settings.briefing_hour_tehran,
        settings.briefing_minute_tehran,
    )


def shutdown_scheduler() -> None:
    if scheduler.running:
        scheduler.shutdown(wait=False)
        logger.info("Scheduler shut down.")
