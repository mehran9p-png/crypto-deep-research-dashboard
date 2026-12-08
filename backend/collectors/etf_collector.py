from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
import logging
import re
from typing import Any, Dict, List, Optional, Tuple

from bs4 import BeautifulSoup
import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.config import settings
from backend.models import EtfFlow

logger = logging.getLogger(__name__)


def _to_decimal_millions(raw_text: str) -> Optional[Decimal]:
    cleaned = raw_text.strip().replace(",", "").replace("$", "").replace("M", "").replace("m", "")
    if not cleaned or cleaned in {"-", "—", "N/A", "n/a", ""}:
        return None
    negative = False
    if cleaned.startswith("(") and cleaned.endswith(")"):
        negative = True
        cleaned = cleaned[1:-1].strip()
    if cleaned.startswith("-"):
        negative = True
        cleaned = cleaned[1:].strip()
    elif cleaned.startswith("+"):
        cleaned = cleaned[1:].strip()
    try:
        val = Decimal(cleaned)
    except Exception:
        return None
    if negative and val > 0:
        val = -val
    usd_val = val * Decimal("1000000")
    return usd_val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _parse_iso_date(text: str) -> Optional[date]:
    candidate = text.strip()
    for fmt in ("%Y-%m-%d", "%d %b %Y", "%d %B %Y", "%b %d, %Y", "%B %d, %Y", "%m/%d/%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(candidate, fmt).date()
        except ValueError:
            continue
    match = re.search(r"(\d{4}-\d{2}-\d{2})", candidate)
    if match:
        try:
            return date.fromisoformat(match.group(1))
        except ValueError:
            return None
    return None


async def _parse_farside_table(
    client: httpx.AsyncClient,
    url: str,
    asset: str,
) -> List[Dict[str, Any]]:
    resp = await client.get(url)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")

    target_table = None
    for tbl in soup.find_all("table"):
        header_texts = [th.get_text(" ", strip=True).lower() for th in tbl.find_all("th")]
        if any("date" in h for h in header_texts) and len(header_texts) >= 2:
            target_table = tbl
            break

    if target_table is None:
        raise ValueError(f"No ETF flow table found at {url}")

    headers: List[str] = []
    thead = target_table.find("thead")
    if thead:
        headers = [th.get_text(" ", strip=True) for th in thead.find_all(["th", "td"])]
    else:
        first_tr = target_table.find("tr")
        if first_tr:
            headers = [cell.get_text(" ", strip=True) for cell in first_tr.find_all(["th", "td"])]

    if not headers:
        raise ValueError(f"Empty table headers at {url}")

    ticker_columns: List[Tuple[int, str]] = []
    for idx, h in enumerate(headers[1:], start=1):
        norm = h.strip().upper()
        if not norm or norm in {"TOTAL", "DAILY TOTAL", "TOTAL FLOW"}:
            continue
        ticker_clean = re.sub(r"[^A-Z0-9]", "", norm)[:16]
        if ticker_clean:
            ticker_columns.append((idx, ticker_clean))

    rows_data: List[Dict[str, Any]] = []
    tbody = target_table.find("tbody") or target_table
    for tr in tbody.find_all("tr"):
        cells = [td.get_text(" ", strip=True) for td in tr.find_all(["td", "th"])]
        if not cells:
            continue
        parsed_date = _parse_iso_date(cells[0])
        if parsed_date is None:
            continue

        row_total = Decimal("0.00")
        has_any_fund = False

        for col_idx, ticker in ticker_columns:
            if col_idx >= len(cells):
                continue
            flow_usd = _to_decimal_millions(cells[col_idx])
            if flow_usd is None:
                continue
            has_any_fund = True
            row_total += flow_usd
            rows_data.append(
                {
                    "flow_date": parsed_date,
                    "asset": asset,
                    "ticker": ticker,
                    "net_flow_usd": flow_usd,
                    "aum_usd": None,
                    "status": "final",
                    "source": "farside",
                }
            )

        if has_any_fund:
            rows_data.append(
                {
                    "flow_date": parsed_date,
                    "asset": asset,
                    "ticker": "TOTAL",
                    "net_flow_usd": row_total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
                    "aum_usd": None,
                    "status": "final",
                    "source": "farside",
                }
            )

    if not rows_data:
        raise ValueError(f"No valid flow rows parsed from {url}")

    latest_dt = max(item["flow_date"] for item in rows_data)
    filtered = [item for item in rows_data if item["flow_date"] >= latest_dt.fromordinal(latest_dt.toordinal() - 14)]
    return filtered


async def _fetch_sosovalue_fallback(
    client: httpx.AsyncClient,
    asset: str,
) -> List[Dict[str, Any]]:
    if not settings.sosovalue_api_url:
        raise ValueError("SOSOVALUE_API_URL is not configured")

    resp = await client.get(settings.sosovalue_api_url, params={"asset": asset})
    resp.raise_for_status()
    payload = resp.json()

    items = payload if isinstance(payload, list) else payload.get("data", [])
    results: List[Dict[str, Any]] = []
    for entry in items:
        raw_dt = str(entry.get("date") or entry.get("flow_date") or "")
        parsed_dt = _parse_iso_date(raw_dt)
        if not parsed_dt:
            continue
        ticker = str(entry.get("ticker") or "TOTAL").upper()[:16]
        flow_raw = entry.get("net_flow_usd")
        if flow_raw is None and entry.get("net_flow_m") is not None:
            flow_raw = Decimal(str(entry["net_flow_m"])) * Decimal("1000000")
        if flow_raw is None:
            continue
        flow_usd = Decimal(str(flow_raw)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        aum_raw = entry.get("aum_usd")
        aum_usd = Decimal(str(aum_raw)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) if aum_raw is not None else None
        results.append(
            {
                "flow_date": parsed_dt,
                "asset": asset,
                "ticker": ticker,
                "net_flow_usd": flow_usd,
                "aum_usd": aum_usd,
                "status": "provisional",
                "source": "sosovalue",
            }
        )

    if not results:
        raise ValueError(f"No usable ETF fallback records for {asset}")
    return results


def _upsert_etf_flows(db: Session, records: List[Dict[str, Any]]) -> List[EtfFlow]:
    now_utc = datetime.now(timezone.utc)
    persisted: List[EtfFlow] = []

    for rec in records:
        stmt = select(EtfFlow).where(
            EtfFlow.flow_date == rec["flow_date"],
            EtfFlow.asset == rec["asset"],
            EtfFlow.ticker == rec["ticker"],
        )
        existing = db.execute(stmt).scalar_one_or_none()
        if existing:
            existing.net_flow_usd = rec["net_flow_usd"]
            if rec["aum_usd"] is not None:
                existing.aum_usd = rec["aum_usd"]
            existing.status = rec["status"]
            existing.source = rec["source"]
            existing.updated_at = now_utc
            persisted.append(existing)
        else:
            row = EtfFlow(
                flow_date=rec["flow_date"],
                asset=rec["asset"],
                ticker=rec["ticker"],
                net_flow_usd=rec["net_flow_usd"],
                aum_usd=rec["aum_usd"],
                status=rec["status"],
                source=rec["source"],
                updated_at=now_utc,
            )
            db.add(row)
            persisted.append(row)

    db.commit()
    for item in persisted:
        db.refresh(item)
    return persisted


async def collect_etf_flows(db: Session) -> List[EtfFlow]:
    timeout = httpx.Timeout(settings.http_timeout_seconds)
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) CryptoDashboard/1.0",
        "Accept": "text/html,application/xhtml+xml,application/json",
    }

    asset_configs = [
        ("BTC", settings.farside_btc_url),
        ("ETH", settings.farside_eth_url),
    ]

    all_saved: List[EtfFlow] = []
    async with httpx.AsyncClient(timeout=timeout, headers=headers, follow_redirects=True) as client:
        for asset, farside_url in asset_configs:
            try:
                records = await _parse_farside_table(client, farside_url, asset)
                saved = _upsert_etf_flows(db, records)
                all_saved.extend(saved)
            except Exception as exc:
                logger.warning("Farside ETF scrape failed for %s (%s), trying SoSoValue fallback: %s", asset, farside_url, exc)
                try:
                    fallback_records = await _fetch_sosovalue_fallback(client, asset)
                    saved = _upsert_etf_flows(db, fallback_records)
                    all_saved.extend(saved)
                except Exception as fb_exc:
                    logger.error("SoSoValue ETF fallback also failed for %s: %s", asset, fb_exc)
                    latest_stmt = (
                        select(EtfFlow)
                        .where(EtfFlow.asset == asset)
                        .order_by(EtfFlow.flow_date.desc())
                        .limit(20)
                    )
                    existing_rows = list(db.execute(latest_stmt).scalars().all())
                    if existing_rows:
                        now_utc = datetime.now(timezone.utc)
                        for r in existing_rows:
                            r.status = "provisional"
                            r.updated_at = now_utc
                        db.commit()
                        all_saved.extend(existing_rows)

    return all_saved
