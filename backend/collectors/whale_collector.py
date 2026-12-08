from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
import logging
from typing import Any, Dict, List, Optional

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.config import WhaleTarget, settings
from backend.models import MarketSnapshot, WhaleTransaction, WhaleWallet

logger = logging.getLogger(__name__)


def _quantize_native(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.00000001"), rounding=ROUND_HALF_UP)


def _quantize_usd(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _get_latest_price_usd(db: Session, symbol: str) -> Decimal:
    stmt = (
        select(MarketSnapshot)
        .where(MarketSnapshot.symbol == symbol)
        .order_by(MarketSnapshot.fetched_at.desc())
        .limit(1)
    )
    snap = db.execute(stmt).scalar_one_or_none()
    if snap and snap.price_usd > 0:
        return Decimal(str(snap.price_usd))
    return Decimal("90000.00") if symbol == "BTC" else Decimal("3000.00")


def _ensure_wallet_row(db: Session, target: WhaleTarget) -> WhaleWallet:
    stmt = select(WhaleWallet).where(WhaleWallet.address == target.address)
    wallet = db.execute(stmt).scalar_one_or_none()
    if wallet is None:
        wallet = WhaleWallet(
            chain=target.chain,
            address=target.address,
            label=target.label,
            category=target.category,
            balance_native=Decimal("0"),
            balance_usd=Decimal("0"),
            last_checked_at=datetime.now(timezone.utc),
        )
        db.add(wallet)
        db.flush()
    else:
        wallet.label = target.label
        wallet.category = target.category
    return wallet


async def _fetch_btc_mempool(client: httpx.AsyncClient, address: str) -> Dict[str, Any]:
    addr_resp = await client.get(f"{settings.mempool_base_url}/address/{address}")
    addr_resp.raise_for_status()
    addr_json = addr_resp.json()

    chain_stats = addr_json.get("chain_stats", {})
    funded_sats = Decimal(str(chain_stats.get("funded_txo_sum", 0)))
    spent_sats = Decimal(str(chain_stats.get("spent_txo_sum", 0)))
    balance_btc = _quantize_native((funded_sats - spent_sats) / Decimal("100000000"))

    txs_resp = await client.get(f"{settings.mempool_base_url}/address/{address}/txs")
    txs_resp.raise_for_status()
    txs_json = txs_resp.json()

    parsed_txs: List[Dict[str, Any]] = []
    for tx in txs_json[:10]:
        txid = tx.get("txid")
        if not txid:
            continue
        status = tx.get("status", {})
        block_time = status.get("block_time")
        tx_dt = (
            datetime.fromtimestamp(int(block_time), tz=timezone.utc)
            if block_time
            else datetime.now(timezone.utc)
        )

        in_value_sats = Decimal("0")
        for vin in tx.get("vin", []):
            prevout = vin.get("prevout") or {}
            if prevout.get("scriptpubkey_address") == address:
                in_value_sats += Decimal(str(prevout.get("value", 0)))

        out_value_sats = Decimal("0")
        counterparty: Optional[str] = None
        for vout in tx.get("vout", []):
            out_addr = vout.get("scriptpubkey_address")
            val_sats = Decimal(str(vout.get("value", 0)))
            if out_addr == address:
                out_value_sats += val_sats
            elif counterparty is None and out_addr:
                counterparty = out_addr

        if out_value_sats >= in_value_sats:
            direction = "IN"
            net_sats = out_value_sats - in_value_sats
        else:
            direction = "OUT"
            net_sats = in_value_sats - out_value_sats

        amount_btc = _quantize_native(net_sats / Decimal("100000000"))
        parsed_txs.append(
            {
                "tx_hash": txid,
                "direction": direction,
                "amount_native": amount_btc,
                "counterparty_tag": counterparty,
                "tx_timestamp": tx_dt,
            }
        )

    return {"balance_native": balance_btc, "transactions": parsed_txs}


async def _fetch_btc_blockchair(client: httpx.AsyncClient, address: str) -> Dict[str, Any]:
    url = f"{settings.blockchair_base_url}/bitcoin/dashboards/address/{address}"
    resp = await client.get(url, params={"limit": 10})
    resp.raise_for_status()
    data = resp.json().get("data", {}).get(address, {})
    addr_info = data.get("address", {})

    satoshi_balance = Decimal(str(addr_info.get("balance", 0)))
    balance_btc = _quantize_native(satoshi_balance / Decimal("100000000"))

    parsed_txs: List[Dict[str, Any]] = []
    for tx in data.get("transactions", [])[:10]:
        tx_hash = tx.get("hash") or tx.get("tx_hash")
        if not tx_hash:
            continue
        balance_change = Decimal(str(tx.get("balance_change", 0)))
        direction = "IN" if balance_change >= 0 else "OUT"
        amount_btc = _quantize_native(abs(balance_change) / Decimal("100000000"))
        raw_time = tx.get("time")
        try:
            tx_dt = datetime.fromisoformat(str(raw_time).replace("Z", "+00:00")) if raw_time else datetime.now(timezone.utc)
            if tx_dt.tzinfo is None:
                tx_dt = tx_dt.replace(tzinfo=timezone.utc)
        except Exception:
            tx_dt = datetime.now(timezone.utc)

        parsed_txs.append(
            {
                "tx_hash": tx_hash,
                "direction": direction,
                "amount_native": amount_btc,
                "counterparty_tag": None,
                "tx_timestamp": tx_dt,
            }
        )

    return {"balance_native": balance_btc, "transactions": parsed_txs}


async def _fetch_eth_etherscan(client: httpx.AsyncClient, address: str) -> Dict[str, Any]:
    params_bal: Dict[str, Any] = {
        "chainid": 1,
        "module": "account",
        "action": "balance",
        "address": address,
        "tag": "latest",
    }
    if settings.etherscan_api_key:
        params_bal["apikey"] = settings.etherscan_api_key

    bal_resp = await client.get(settings.etherscan_api_url, params=params_bal)
    bal_resp.raise_for_status()
    bal_json = bal_resp.json()
    if str(bal_json.get("status")) == "0" and "result" not in bal_json:
        raise ValueError(f"Etherscan balance error: {bal_json.get('message')}")

    # Local fix (not Gemini-web code): Etherscan returns a non-numeric
    # "result" string on error (e.g. "Max rate limit reached...") even when
    # "result" is present, so validate before Decimal() instead of crashing
    # with decimal.ConversionSyntax.
    result_raw = bal_json.get("result", "0")
    try:
        wei_val = Decimal(str(result_raw))
    except Exception:
        raise ValueError(f"Etherscan balance error: {result_raw}")
    balance_eth = _quantize_native(wei_val / Decimal("1000000000000000000"))

    params_tx: Dict[str, Any] = {
        "chainid": 1,
        "module": "account",
        "action": "txlist",
        "address": address,
        "startblock": 0,
        "endblock": 99999999,
        "page": 1,
        "offset": 10,
        "sort": "desc",
    }
    if settings.etherscan_api_key:
        params_tx["apikey"] = settings.etherscan_api_key

    tx_resp = await client.get(settings.etherscan_api_url, params=params_tx)
    tx_resp.raise_for_status()
    tx_json = tx_resp.json()

    parsed_txs: List[Dict[str, Any]] = []
    raw_list = tx_json.get("result") if isinstance(tx_json.get("result"), list) else []
    addr_lower = address.lower()

    for tx in raw_list[:10]:
        tx_hash = tx.get("hash")
        if not tx_hash:
            continue
        from_addr = str(tx.get("from", "")).lower()
        to_addr = str(tx.get("to", "")).lower()
        direction = "OUT" if from_addr == addr_lower else "IN"
        counterparty = to_addr if direction == "OUT" else from_addr
        val_eth = _quantize_native(Decimal(str(tx.get("value", "0"))) / Decimal("1000000000000000000"))
        ts_raw = tx.get("timeStamp")
        tx_dt = (
            datetime.fromtimestamp(int(ts_raw), tz=timezone.utc)
            if ts_raw and str(ts_raw).isdigit()
            else datetime.now(timezone.utc)
        )
        parsed_txs.append(
            {
                "tx_hash": tx_hash,
                "direction": direction,
                "amount_native": val_eth,
                "counterparty_tag": counterparty or None,
                "tx_timestamp": tx_dt,
            }
        )

    return {"balance_native": balance_eth, "transactions": parsed_txs}


async def collect_whale_data(db: Session) -> List[WhaleWallet]:
    btc_price = _get_latest_price_usd(db, "BTC")
    eth_price = _get_latest_price_usd(db, "ETH")

    timeout = httpx.Timeout(settings.http_timeout_seconds)
    headers = {"User-Agent": "CryptoDashboard/1.0 (+https://localhost)"}

    updated_wallets: List[WhaleWallet] = []
    async with httpx.AsyncClient(timeout=timeout, headers=headers) as client:
        for idx, target in enumerate(settings.whale_wallets):
            if idx > 0:
                await asyncio.sleep(1.5)

            wallet = _ensure_wallet_row(db, target)
            price = btc_price if target.chain == "BTC" else eth_price

            try:
                if target.chain == "BTC":
                    try:
                        fetched = await _fetch_btc_mempool(client, target.address)
                    except Exception as mp_exc:
                        logger.warning("Mempool.space failed for %s, trying Blockchair: %s", target.address, mp_exc)
                        fetched = await _fetch_btc_blockchair(client, target.address)
                elif target.chain == "ETH":
                    fetched = await _fetch_eth_etherscan(client, target.address)
                else:
                    continue

                now_utc = datetime.now(timezone.utc)
                balance_native: Decimal = fetched["balance_native"]
                wallet.balance_native = balance_native
                wallet.balance_usd = _quantize_usd(balance_native * price)
                wallet.last_checked_at = now_utc

                for tx_item in fetched["transactions"]:
                    exists_stmt = select(WhaleTransaction).where(WhaleTransaction.tx_hash == tx_item["tx_hash"])
                    if db.execute(exists_stmt).scalar_one_or_none() is None:
                        amount_native: Decimal = tx_item["amount_native"]
                        tx_row = WhaleTransaction(
                            wallet_id=wallet.id,
                            tx_hash=tx_item["tx_hash"],
                            direction=tx_item["direction"],
                            amount_native=amount_native,
                            amount_usd=_quantize_usd(amount_native * price),
                            counterparty_tag=tx_item["counterparty_tag"],
                            tx_timestamp=tx_item["tx_timestamp"],
                        )
                        db.add(tx_row)

                db.commit()
                db.refresh(wallet)
                updated_wallets.append(wallet)
            except Exception as exc:
                db.rollback()
                logger.error("Failed collecting whale wallet %s (%s): %s", target.label, target.address, exc)
                existing_wallet = db.execute(
                    select(WhaleWallet).where(WhaleWallet.address == target.address)
                ).scalar_one_or_none()
                if existing_wallet:
                    updated_wallets.append(existing_wallet)

    return updated_wallets
