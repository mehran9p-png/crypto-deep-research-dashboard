from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import logging
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.models import EtfFlow, MarketSnapshot, MorningBriefing, NewsItem, WhaleTransaction, WhaleWallet

logger = logging.getLogger(__name__)
TEHRAN_TZ = ZoneInfo("Asia/Tehran")


def _format_millions(usd_amount: Decimal) -> str:
    millions = usd_amount / Decimal("1000000")
    sign = "+" if millions > 0 else ""
    return f"{sign}{millions:.2f}M$"


def _get_latest_snapshot(db: Session, symbol: str) -> Optional[MarketSnapshot]:
    stmt = (
        select(MarketSnapshot)
        .where(MarketSnapshot.symbol == symbol)
        .order_by(MarketSnapshot.fetched_at.desc())
        .limit(1)
    )
    return db.execute(stmt).scalar_one_or_none()


def _build_market_pulse(db: Session) -> str:
    btc = _get_latest_snapshot(db, "BTC")
    eth = _get_latest_snapshot(db, "ETH")

    if not btc and not eth:
        return "هنوز داده‌ای از قیمت بازار ثبت نشده است؛ پس از اجرای نخست کالکتور قیمت، نبض ۲۴ ساعته نمایش داده می‌شود."

    parts: List[str] = []
    if btc:
        btc_sign = "+" if btc.change_24h_pct > 0 else ""
        dom_text = f" و دامیننس بیت‌کوین در سطح {btc.btc_dominance_pct:.2f}%" if btc.btc_dominance_pct is not None else ""
        parts.append(
            f"بیت‌کوین (BTC) در محدوده ${btc.price_usd:,.2f} با تغییر ۲۴ ساعته {btc_sign}{btc.change_24h_pct:.2f}% معامله می‌شود{dom_text}."
        )
    if eth:
        eth_sign = "+" if eth.change_24h_pct > 0 else ""
        parts.append(
            f"اتریوم (ETH) در سطح ${eth.price_usd:,.2f} با تغییر ۲۴ ساعته {eth_sign}{eth.change_24h_pct:.2f}% قرار دارد."
        )
    return " ".join(parts)


def _build_etf_pulse(db: Session) -> str:
    segments: List[str] = []

    for asset, label_fa in (("BTC", "بیت‌کوین"), ("ETH", "اتریوم")):
        latest_row = db.execute(
            select(EtfFlow)
            .where(EtfFlow.asset == asset, EtfFlow.ticker == "TOTAL")
            .order_by(EtfFlow.flow_date.desc())
            .limit(1)
        ).scalar_one_or_none()

        if latest_row is None:
            segments.append(f"داده جدیدی برای جریان ETF اسپات {label_fa} ثبت نشده است.")
            continue

        total_flow = Decimal(str(latest_row.net_flow_usd))
        flow_str = _format_millions(total_flow)
        direction_fa = "ورود خالص" if total_flow > 0 else "خروج خالص" if total_flow < 0 else "جریان خنثی"
        status_fa = "نهایی" if latest_row.status == "final" else "موقت"

        fund_rows = list(
            db.execute(
                select(EtfFlow)
                .where(
                    EtfFlow.asset == asset,
                    EtfFlow.flow_date == latest_row.flow_date,
                    EtfFlow.ticker != "TOTAL",
                )
                .order_by(EtfFlow.net_flow_usd.desc())
            )
            .scalars()
            .all()
        )

        top_bits: List[str] = []
        if fund_rows:
            best = fund_rows[0]
            worst = fund_rows[-1]
            top_bits.append(f"بیشترین ورود: {best.ticker} ({_format_millions(Decimal(str(best.net_flow_usd)))})")
            if worst.ticker != best.ticker:
                top_bits.append(f"بیشترین خروج: {worst.ticker} ({_format_millions(Decimal(str(worst.net_flow_usd)))})")

        detail_str = f" ({'، '.join(top_bits)})" if top_bits else ""
        segments.append(
            f"ETFهای اسپات {label_fa} در تاریخ {latest_row.flow_date.isoformat()} {direction_fa} {flow_str} ثبت کردند{detail_str} [وضعیت: {status_fa}]."
        )

    return " ".join(segments)


def _build_whale_watch(db: Session) -> str:
    cutoff = datetime.now(timezone.utc) - timedelta(hours=24)
    recent_txs = list(
        db.execute(
            select(WhaleTransaction, WhaleWallet)
            .join(WhaleWallet, WhaleTransaction.wallet_id == WhaleWallet.id)
            .where(WhaleTransaction.tx_timestamp >= cutoff)
            .order_by(WhaleTransaction.amount_usd.desc())
            .limit(4)
        ).all()
    )

    if not recent_txs:
        wallets = list(db.execute(select(WhaleWallet).order_by(WhaleWallet.balance_usd.desc()).limit(3)).scalars().all())
        if not wallets:
            return "هنوز تراکنش یا ولت نهنگ فعالی در دیتابیس ثبت نشده است."
        summary = "، ".join(f"{w.label} ({w.balance_native:,.2f} {w.chain})" for w in wallets)
        return f"در ۲۴ ساعت گذشته تراکنش شاخص جدیدی در ولت‌های رصدشده ثبت نشد. بزرگ‌ترین موجودی‌های پایش‌شده: {summary}."

    items_fa: List[str] = []
    for tx, wallet in recent_txs:
        dir_fa = "ورودی" if tx.direction == "IN" else "خروجی"
        items_fa.append(
            f"{wallet.label} ({wallet.chain}): انتقال {dir_fa} به مقدار {tx.amount_native:,.4f} {wallet.chain} (حدود ${tx.amount_usd:,.0f})"
        )
    return "مهم‌ترین تحرکات ۲۴ ساعت اخیر نهنگ‌ها: " + "؛ ".join(items_fa) + "."


def _build_top_headlines(db: Session) -> List[Dict[str, str]]:
    stmt = (
        select(NewsItem)
        .order_by(NewsItem.importance_score.desc(), NewsItem.published_at.desc())
        .limit(3)
    )
    rows = list(db.execute(stmt).scalars().all())
    headlines: List[Dict[str, str]] = []
    for item in rows:
        headlines.append(
            {
                "title_fa": f"[{item.source}] {item.title}",
                "source": item.source,
                "url": item.url,
            }
        )
    return headlines


def generate_morning_briefing(db: Session, target_date: Optional[date] = None) -> MorningBriefing:
    now_tehran = datetime.now(TEHRAN_TZ)
    briefing_dt = target_date or now_tehran.date()
    now_utc = datetime.now(timezone.utc)

    market_pulse = _build_market_pulse(db)
    etf_pulse = _build_etf_pulse(db)
    whale_watch = _build_whale_watch(db)
    top_headlines = _build_top_headlines(db)

    existing = db.execute(
        select(MorningBriefing).where(MorningBriefing.briefing_date == briefing_dt)
    ).scalar_one_or_none()

    if existing:
        existing.market_pulse_fa = market_pulse
        existing.etf_pulse_fa = etf_pulse
        existing.whale_watch_fa = whale_watch
        existing.top_headlines_json = top_headlines
        existing.generated_at = now_utc
        db.commit()
        db.refresh(existing)
        return existing

    briefing = MorningBriefing(
        briefing_date=briefing_dt,
        market_pulse_fa=market_pulse,
        etf_pulse_fa=etf_pulse,
        whale_watch_fa=whale_watch,
        top_headlines_json=top_headlines,
        generated_at=now_utc,
    )
    db.add(briefing)
    db.commit()
    db.refresh(briefing)
    return briefing
