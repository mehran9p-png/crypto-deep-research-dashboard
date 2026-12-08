from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, List, Optional

from sqlalchemy import (
    Date,
    DateTime,
    ForeignKey,
    Integer,
    JSON,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.database import Base


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class MarketSnapshot(Base):
    __tablename__ = "market_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    price_usd: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    change_24h_pct: Mapped[Decimal] = mapped_column(Numeric(8, 2), nullable=False)
    volume_24h_usd: Mapped[Decimal] = mapped_column(Numeric(20, 2), nullable=False)
    market_cap_usd: Mapped[Decimal] = mapped_column(Numeric(20, 2), nullable=False)
    btc_dominance_pct: Mapped[Optional[Decimal]] = mapped_column(Numeric(5, 2), nullable=True)
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, index=True, nullable=False)


class EtfFlow(Base):
    __tablename__ = "etf_flows"
    __table_args__ = (
        UniqueConstraint("flow_date", "asset", "ticker", name="uq_etf_flow_date_asset_ticker"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    flow_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    asset: Mapped[str] = mapped_column(String(8), nullable=False)
    ticker: Mapped[str] = mapped_column(String(16), nullable=False)
    net_flow_usd: Mapped[Decimal] = mapped_column(Numeric(16, 2), nullable=False)
    aum_usd: Mapped[Optional[Decimal]] = mapped_column(Numeric(18, 2), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="provisional", nullable=False)
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)


class WhaleWallet(Base):
    __tablename__ = "whale_wallets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    chain: Mapped[str] = mapped_column(String(16), nullable=False)
    address: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    label: Mapped[str] = mapped_column(String(64), nullable=False)
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    balance_native: Mapped[Decimal] = mapped_column(Numeric(24, 8), default=Decimal("0"), nullable=False)
    balance_usd: Mapped[Decimal] = mapped_column(Numeric(20, 2), default=Decimal("0"), nullable=False)
    last_checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    transactions: Mapped[List[WhaleTransaction]] = relationship(
        back_populates="wallet",
        cascade="all, delete-orphan",
    )


class WhaleTransaction(Base):
    __tablename__ = "whale_transactions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    wallet_id: Mapped[int] = mapped_column(ForeignKey("whale_wallets.id", ondelete="CASCADE"), nullable=False)
    tx_hash: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    direction: Mapped[str] = mapped_column(String(8), nullable=False)
    amount_native: Mapped[Decimal] = mapped_column(Numeric(24, 8), nullable=False)
    amount_usd: Mapped[Decimal] = mapped_column(Numeric(20, 2), nullable=False)
    counterparty_tag: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    tx_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)

    wallet: Mapped[WhaleWallet] = relationship(back_populates="transactions")


class NewsItem(Base):
    __tablename__ = "news_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(256), nullable=False)
    url: Mapped[str] = mapped_column(String(512), unique=True, nullable=False)
    source: Mapped[str] = mapped_column(String(64), nullable=False)
    summary_raw: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    importance_score: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)


class MorningBriefing(Base):
    __tablename__ = "morning_briefings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    briefing_date: Mapped[date] = mapped_column(Date, unique=True, nullable=False)
    market_pulse_fa: Mapped[str] = mapped_column(Text, nullable=False)
    etf_pulse_fa: Mapped[str] = mapped_column(Text, nullable=False)
    whale_watch_fa: Mapped[str] = mapped_column(Text, nullable=False)
    top_headlines_json: Mapped[List[Any]] = mapped_column(JSON, default=list, nullable=False)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
