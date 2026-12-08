from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.collectors.etf_collector import collect_etf_flows
from backend.collectors.market_collector import collect_market_data
from backend.collectors.news_collector import collect_news_feeds
from backend.collectors.whale_collector import collect_whale_data
from backend.config import settings
from backend.database import get_db, session_scope
from backend.models import EtfFlow, MarketSnapshot, MorningBriefing, NewsItem, WhaleTransaction, WhaleWallet
from backend.services.briefing_service import generate_morning_briefing

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1", tags=["dashboard"])

_last_manual_refresh_utc: Optional[datetime] = None


class RefreshResponse(BaseModel):
    status: str
    jobs: List[str]
    triggered_at: datetime


def _latest_market_row(db: Session, symbol: str) -> Optional[MarketSnapshot]:
    stmt = (
        select(MarketSnapshot)
        .where(MarketSnapshot.symbol == symbol)
        .order_by(MarketSnapshot.fetched_at.desc())
        .limit(1)
    )
    return db.execute(stmt).scalar_one_or_none()


@router.get("/dashboard/overview")
def get_dashboard_overview(db: Session = Depends(get_db)) -> Dict[str, Any]:
    btc = _latest_market_row(db, "BTC")
    eth = _latest_market_row(db, "ETH")

    now_utc = datetime.now(timezone.utc)
    stale_threshold = now_utc - timedelta(minutes=10)

    def _serialize_coin(snap: Optional[MarketSnapshot]) -> Optional[Dict[str, Any]]:
        if not snap:
            return None
        fetched = snap.fetched_at if snap.fetched_at.tzinfo else snap.fetched_at.replace(tzinfo=timezone.utc)
        return {
            "price_usd": float(snap.price_usd),
            "change_24h_pct": float(snap.change_24h_pct),
            "volume_24h_usd": float(snap.volume_24h_usd),
            "market_cap_usd": float(snap.market_cap_usd),
            "source": snap.source,
            "fetched_at": fetched.isoformat(),
            "stale": fetched < stale_threshold,
        }

    btc_data = _serialize_coin(btc)
    eth_data = _serialize_coin(eth)

    btc_dom: Optional[float] = None
    if btc and btc.btc_dominance_pct is not None:
        btc_dom = float(btc.btc_dominance_pct)
    elif eth and eth.btc_dominance_pct is not None:
        btc_dom = float(eth.btc_dominance_pct)

    btc_total = db.execute(
        select(EtfFlow)
        .where(EtfFlow.asset == "BTC", EtfFlow.ticker == "TOTAL")
        .order_by(EtfFlow.flow_date.desc())
        .limit(1)
    ).scalar_one_or_none()

    eth_total = db.execute(
        select(EtfFlow)
        .where(EtfFlow.asset == "ETH", EtfFlow.ticker == "TOTAL")
        .order_by(EtfFlow.flow_date.desc())
        .limit(1)
    ).scalar_one_or_none()

    latest_etf_date = None
    if btc_total and eth_total:
        latest_etf_date = max(btc_total.flow_date, eth_total.flow_date).isoformat()
    elif btc_total:
        latest_etf_date = btc_total.flow_date.isoformat()
    elif eth_total:
        latest_etf_date = eth_total.flow_date.isoformat()

    etf_status = "final"
    for row in (btc_total, eth_total):
        if row and row.status != "final":
            etf_status = row.status

    timestamps: List[datetime] = []
    for snap in (btc, eth):
        if snap and snap.fetched_at:
            dt = snap.fetched_at if snap.fetched_at.tzinfo else snap.fetched_at.replace(tzinfo=timezone.utc)
            timestamps.append(dt)
    for row in (btc_total, eth_total):
        if row and row.updated_at:
            dt = row.updated_at if row.updated_at.tzinfo else row.updated_at.replace(tzinfo=timezone.utc)
            timestamps.append(dt)

    last_sync = max(timestamps).isoformat() if timestamps else None

    return {
        "market": {
            "btc": btc_data,
            "eth": eth_data,
            "btc_dominance_pct": btc_dom,
            "source": btc.source if btc else (eth.source if eth else None),
            "stale": bool((btc_data and btc_data["stale"]) or (eth_data and eth_data["stale"])),
        },
        "etf_summary": {
            "date": latest_etf_date,
            "btc_net_flow_usd": float(btc_total.net_flow_usd) if btc_total else None,
            "btc_net_flow_m": round(float(Decimal(str(btc_total.net_flow_usd)) / Decimal("1000000")), 2) if btc_total else None,
            "eth_net_flow_usd": float(eth_total.net_flow_usd) if eth_total else None,
            "eth_net_flow_m": round(float(Decimal(str(eth_total.net_flow_usd)) / Decimal("1000000")), 2) if eth_total else None,
            "status": etf_status,
        },
        "last_sync": last_sync,
    }


@router.get("/etf/flows")
def get_etf_flows(
    asset: str = Query(default="BTC", pattern="^(BTC|ETH)$"),
    days: int = Query(default=7, ge=1, le=60),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    asset_upper = asset.upper()

    total_rows = list(
        db.execute(
            select(EtfFlow)
            .where(EtfFlow.asset == asset_upper, EtfFlow.ticker == "TOTAL")
            .order_by(EtfFlow.flow_date.desc())
            .limit(days)
        )
        .scalars()
        .all()
    )

    if not total_rows:
        return {
            "asset": asset_upper,
            "latest_date": None,
            "total_net_flow_usd": 0.0,
            "total_net_flow_m": 0.0,
            "status": "provisional",
            "source": None,
            "funds": [],
            "history": [],
        }

    latest_total = total_rows[0]
    latest_dt = latest_total.flow_date

    fund_rows = list(
        db.execute(
            select(EtfFlow)
            .where(
                EtfFlow.asset == asset_upper,
                EtfFlow.flow_date == latest_dt,
                EtfFlow.ticker != "TOTAL",
            )
            .order_by(EtfFlow.net_flow_usd.desc())
        )
        .scalars()
        .all()
    )

    funds = [
        {
            "ticker": f.ticker,
            "net_flow_usd": float(f.net_flow_usd),
            "net_flow_m": round(float(Decimal(str(f.net_flow_usd)) / Decimal("1000000")), 2),
            "aum_usd": float(f.aum_usd) if f.aum_usd is not None else None,
            "status": f.status,
            "source": f.source,
        }
        for f in fund_rows
    ]

    history = [
        {
            "date": row.flow_date.isoformat(),
            "total_net_flow_usd": float(row.net_flow_usd),
            "total_net_flow_m": round(float(Decimal(str(row.net_flow_usd)) / Decimal("1000000")), 2),
            "status": row.status,
            "source": row.source,
        }
        for row in reversed(total_rows)
    ]

    return {
        "asset": asset_upper,
        "latest_date": latest_dt.isoformat(),
        "total_net_flow_usd": float(latest_total.net_flow_usd),
        "total_net_flow_m": round(float(Decimal(str(latest_total.net_flow_usd)) / Decimal("1000000")), 2),
        "status": latest_total.status,
        "source": latest_total.source,
        "funds": funds,
        "history": history,
    }


def _explorer_url(chain: str, address: str) -> str:
    if chain.upper() == "BTC":
        return f"https://mempool.space/address/{address}"
    return f"https://etherscan.io/address/{address}"


@router.get("/whales")
def get_whales(db: Session = Depends(get_db)) -> Dict[str, Any]:
    wallets = list(
        db.execute(select(WhaleWallet).order_by(WhaleWallet.balance_usd.desc(), WhaleWallet.id.asc()))
        .scalars()
        .all()
    )

    result_wallets: List[Dict[str, Any]] = []
    for w in wallets:
        tx_rows = list(
            db.execute(
                select(WhaleTransaction)
                .where(WhaleTransaction.wallet_id == w.id)
                .order_by(WhaleTransaction.tx_timestamp.desc())
                .limit(3)
            )
            .scalars()
            .all()
        )
        recent_txs = [
            {
                "tx_hash": tx.tx_hash,
                "direction": tx.direction,
                "amount_native": float(tx.amount_native),
                "amount_usd": float(tx.amount_usd),
                "counterparty_tag": tx.counterparty_tag,
                "timestamp": (
                    tx.tx_timestamp if tx.tx_timestamp.tzinfo else tx.tx_timestamp.replace(tzinfo=timezone.utc)
                ).isoformat(),
            }
            for tx in tx_rows
        ]

        checked_dt = (
            w.last_checked_at if w.last_checked_at.tzinfo else w.last_checked_at.replace(tzinfo=timezone.utc)
        )
        result_wallets.append(
            {
                "id": w.id,
                "chain": w.chain,
                "label": w.label,
                "category": w.category,
                "address": w.address,
                "balance_native": float(w.balance_native),
                "balance_usd": float(w.balance_usd),
                "last_checked_at": checked_dt.isoformat(),
                "explorer_url": _explorer_url(w.chain, w.address),
                "recent_txs": recent_txs,
            }
        )

    return {"wallets": result_wallets}


@router.get("/news")
def get_news(
    limit: int = Query(default=15, ge=1, le=100),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    stmt = (
        select(NewsItem)
        .order_by(NewsItem.importance_score.desc(), NewsItem.published_at.desc())
        .limit(limit)
    )
    rows = list(db.execute(stmt).scalars().all())
    items = [
        {
            "id": row.id,
            "title": row.title,
            "source": row.source,
            "url": row.url,
            "summary_raw": row.summary_raw,
            "importance_score": row.importance_score,
            "published_at": (
                row.published_at if row.published_at.tzinfo else row.published_at.replace(tzinfo=timezone.utc)
            ).isoformat(),
        }
        for row in rows
    ]
    return {"items": items}


@router.get("/briefing/today")
def get_today_briefing(db: Session = Depends(get_db)) -> Dict[str, Any]:
    briefing = db.execute(
        select(MorningBriefing).order_by(MorningBriefing.briefing_date.desc()).limit(1)
    ).scalar_one_or_none()

    if briefing is None:
        briefing = generate_morning_briefing(db)

    gen_dt = (
        briefing.generated_at if briefing.generated_at.tzinfo else briefing.generated_at.replace(tzinfo=timezone.utc)
    )
    return {
        "briefing_date": briefing.briefing_date.isoformat(),
        "market_pulse_fa": briefing.market_pulse_fa,
        "etf_pulse_fa": briefing.etf_pulse_fa,
        "whale_watch_fa": briefing.whale_watch_fa,
        "top_headlines": briefing.top_headlines_json,
        "generated_at": gen_dt.isoformat(),
    }


@router.post("/jobs/refresh", response_model=RefreshResponse)
async def trigger_manual_refresh() -> RefreshResponse:
    global _last_manual_refresh_utc

    now_utc = datetime.now(timezone.utc)
    if _last_manual_refresh_utc is not None:
        elapsed = (now_utc - _last_manual_refresh_utc).total_seconds()
        if elapsed < settings.refresh_cooldown_seconds:
            remaining = int(settings.refresh_cooldown_seconds - elapsed)
            raise HTTPException(
                status_code=429,
                detail=f"لطفاً {remaining} ثانیه دیگر دوباره تلاش کنید (محدودیت بروزرسانی دستی).",
            )

    _last_manual_refresh_utc = now_utc

    with session_scope() as db:
        try:
            await collect_market_data(db)
        except Exception as exc:
            logger.warning("Manual refresh market job failed: %s", exc)
        try:
            await collect_etf_flows(db)
        except Exception as exc:
            logger.warning("Manual refresh ETF job failed: %s", exc)
        try:
            await collect_whale_data(db)
        except Exception as exc:
            logger.warning("Manual refresh whale job failed: %s", exc)
        try:
            await collect_news_feeds(db)
        except Exception as exc:
            logger.warning("Manual refresh news job failed: %s", exc)
        try:
            generate_morning_briefing(db)
        except Exception as exc:
            logger.warning("Manual refresh briefing job failed: %s", exc)

    return RefreshResponse(
        status="triggered",
        jobs=["market", "etf", "whales", "news", "briefing"],
        triggered_at=now_utc,
    )
