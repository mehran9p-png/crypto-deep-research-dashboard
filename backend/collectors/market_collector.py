from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
import logging
from typing import Any, Dict, List, Optional

import httpx
from sqlalchemy.orm import Session

from backend.config import settings
from backend.models import MarketSnapshot

logger = logging.getLogger(__name__)


def _to_decimal(value: Any, places: str) -> Decimal:
    dec = Decimal(str(value))
    return dec.quantize(Decimal(places), rounding=ROUND_HALF_UP)


async def fetch_from_coingecko(client: httpx.AsyncClient) -> List[Dict[str, Any]]:
    markets_url = f"{settings.coingecko_base_url}/coins/markets"
    markets_params = {
        "vs_currency": "usd",
        "ids": "bitcoin,ethereum",
        "order": "market_cap_desc",
        "per_page": 10,
        "page": 1,
        "sparkline": "false",
        "price_change_percentage": "24h",
    }
    global_url = f"{settings.coingecko_base_url}/global"

    markets_resp = await client.get(markets_url, params=markets_params)
    markets_resp.raise_for_status()
    markets_data = markets_resp.json()

    global_resp = await client.get(global_url)
    global_resp.raise_for_status()
    global_data = global_resp.json().get("data", {})
    market_cap_pct = global_data.get("market_cap_percentage", {})
    btc_dom = market_cap_pct.get("btc")

    now_utc = datetime.now(timezone.utc)
    records: List[Dict[str, Any]] = []

    for coin in markets_data:
        coin_id = coin.get("id")
        symbol = "BTC" if coin_id == "bitcoin" else "ETH" if coin_id == "ethereum" else None
        if not symbol:
            continue

        price_usd = _to_decimal(coin.get("current_price", 0), "0.0001")
        change_24h = _to_decimal(coin.get("price_change_percentage_24h", 0), "0.01")
        volume_24h = _to_decimal(coin.get("total_volume", 0), "0.01")
        market_cap = _to_decimal(coin.get("market_cap", 0), "0.01")
        dom_val = _to_decimal(btc_dom, "0.01") if btc_dom is not None else None

        records.append(
            {
                "symbol": symbol,
                "price_usd": price_usd,
                "change_24h_pct": change_24h,
                "volume_24h_usd": volume_24h,
                "market_cap_usd": market_cap,
                "btc_dominance_pct": dom_val,
                "source": "coingecko",
                "fetched_at": now_utc,
            }
        )

    if len(records) < 2:
        raise ValueError("Incomplete BTC/ETH data returned by CoinGecko")

    return records


async def fetch_from_binance_fallback(client: httpx.AsyncClient) -> List[Dict[str, Any]]:
    symbol_map = {
        "BTCUSDT": ("BTC", Decimal("21000000")),
        "ETHUSDT": ("ETH", Decimal("120400000")),
    }
    btc_dom_fallback: Optional[Decimal] = None

    try:
        paprika_resp = await client.get(f"{settings.coinpaprika_base_url}/global")
        paprika_resp.raise_for_status()
        paprika_json = paprika_resp.json()
        if paprika_json.get("bitcoin_dominance_percentage") is not None:
            btc_dom_fallback = _to_decimal(paprika_json["bitcoin_dominance_percentage"], "0.01")
    except Exception as exc:
        logger.warning("CoinPaprika dominance fallback failed: %s", exc)

    now_utc = datetime.now(timezone.utc)
    records: List[Dict[str, Any]] = []

    for pair, (symbol, approx_supply) in symbol_map.items():
        ticker_resp = await client.get(f"{settings.binance_base_url}/ticker/24hr", params={"symbol": pair})
        ticker_resp.raise_for_status()
        ticker = ticker_resp.json()

        last_price = Decimal(str(ticker["lastPrice"]))
        quote_volume = Decimal(str(ticker["quoteVolume"]))
        price_change_pct = Decimal(str(ticker["priceChangePercent"]))
        est_market_cap = last_price * approx_supply

        records.append(
            {
                "symbol": symbol,
                "price_usd": _to_decimal(last_price, "0.0001"),
                "change_24h_pct": _to_decimal(price_change_pct, "0.01"),
                "volume_24h_usd": _to_decimal(quote_volume, "0.01"),
                "market_cap_usd": _to_decimal(est_market_cap, "0.01"),
                "btc_dominance_pct": btc_dom_fallback,
                "source": "binance_fallback",
                "fetched_at": now_utc,
            }
        )

    return records


async def collect_market_data(db: Session) -> List[MarketSnapshot]:
    timeout = httpx.Timeout(settings.http_timeout_seconds)
    headers = {"User-Agent": "CryptoDashboard/1.0 (+https://localhost)"}

    records: List[Dict[str, Any]] = []
    async with httpx.AsyncClient(timeout=timeout, headers=headers) as client:
        try:
            records = await fetch_from_coingecko(client)
        except Exception as cg_exc:
            logger.warning("CoinGecko market fetch failed, switching to Binance fallback: %s", cg_exc)
            records = await fetch_from_binance_fallback(client)

    saved_snapshots: List[MarketSnapshot] = []
    for rec in records:
        snap = MarketSnapshot(
            symbol=rec["symbol"],
            price_usd=rec["price_usd"],
            change_24h_pct=rec["change_24h_pct"],
            volume_24h_usd=rec["volume_24h_usd"],
            market_cap_usd=rec["market_cap_usd"],
            btc_dominance_pct=rec["btc_dominance_pct"],
            source=rec["source"],
            fetched_at=rec["fetched_at"],
        )
        db.add(snap)
        saved_snapshots.append(snap)

    db.commit()
    for snap in saved_snapshots:
        db.refresh(snap)

    return saved_snapshots
