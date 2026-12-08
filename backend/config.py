from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import List


BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)


@dataclass(frozen=True)
class WhaleTarget:
    chain: str
    address: str
    label: str
    category: str


@dataclass(frozen=True)
class Settings:
    database_url: str = os.getenv("DATABASE_URL", f"sqlite:///{DATA_DIR / 'crypto_dashboard.db'}")
    coingecko_base_url: str = os.getenv("COINGECKO_BASE_URL", "https://api.coingecko.com/api/v3")
    binance_base_url: str = os.getenv("BINANCE_BASE_URL", "https://api.binance.com/api/v3")
    coinpaprika_base_url: str = os.getenv("COINPAPRIKA_BASE_URL", "https://api.coinpaprika.com/v1")
    farside_btc_url: str = os.getenv("FARSIDE_BTC_URL", "https://farside.co.uk/btc/")
    farside_eth_url: str = os.getenv("FARSIDE_ETH_URL", "https://farside.co.uk/eth/")
    sosovalue_api_url: str = os.getenv("SOSOVALUE_API_URL", "")
    etherscan_api_url: str = os.getenv("ETHERSCAN_API_URL", "https://api.etherscan.io/v2/api")
    etherscan_api_key: str = os.getenv("ETHERSCAN_API_KEY", "")
    blockchair_base_url: str = os.getenv("BLOCKCHAIR_BASE_URL", "https://api.blockchair.com")
    mempool_base_url: str = os.getenv("MEMPOOL_BASE_URL", "https://mempool.space/api")
    http_timeout_seconds: float = float(os.getenv("HTTP_TIMEOUT_SECONDS", "15.0"))
    briefing_hour_tehran: int = int(os.getenv("BRIEFING_HOUR_TEHRAN", "7"))
    briefing_minute_tehran: int = int(os.getenv("BRIEFING_MINUTE_TEHRAN", "30"))
    refresh_cooldown_seconds: int = int(os.getenv("REFRESH_COOLDOWN_SECONDS", "60"))

    tracked_symbols: List[str] = field(default_factory=lambda: ["BTC", "ETH"])
    rss_feeds: List[tuple[str, str]] = field(
        default_factory=lambda: [
            ("CoinDesk", "https://www.coindesk.com/arc/outboundfeeds/rss/"),
            ("The Block", "https://www.theblock.co/rss.xml"),
            ("Decrypt", "https://decrypt.co/feed"),
            ("DL News", "https://www.dlnews.com/arc/outboundfeeds/rss/"),
            ("CoinMarketCap", "https://coinmarketcap.com/headlines/news/feed/"),
        ]
    )
    whale_wallets: List[WhaleTarget] = field(
        default_factory=lambda: [
            WhaleTarget(
                chain="BTC",
                address="3M219KR5vEneNb47ewrPfWyb5jQ2DjxRP6",
                label="Binance Cold 1",
                category="Exchange Cold",
            ),
            WhaleTarget(
                chain="BTC",
                address="bc1qgdjqv0av3q56jvd82tkdjpy7gdp9ut8tlqmgrpmv24sq90ecnvqqjwvw97",
                label="Bitfinex Cold Reserve",
                category="Exchange Cold",
            ),
            WhaleTarget(
                chain="BTC",
                address="bc1ql49ydapnjafl5t2cp9zqpjwe6pdgmxy98859v2",
                label="Long-Term Whale Vault 1",
                category="Whale",
            ),
            WhaleTarget(
                chain="BTC",
                address="bc1qjasf9z3h7w3jspkhtgatgpyvvzgpa2wwd2lr0eh5tx44reyn2k7sfc27a4",
                label="Large BTC Whale 2",
                category="Whale",
            ),
            WhaleTarget(
                chain="BTC",
                address="1FeexV6bAHb8ybZjqQMjJrcCrHGW9sb6uF",
                label="Mt. Gox Historical Address",
                category="Historical",
            ),
            WhaleTarget(
                chain="BTC",
                address="3MgEAFWu1HKSnZ5ZsC8qf61ZW18xrP5pgd",
                label="OKX Cold Reserve",
                category="Exchange Cold",
            ),
            WhaleTarget(
                chain="ETH",
                address="0xd8da6bf26964af9d7eed9e03e53415d37aa96045",
                label="vitalik.eth",
                category="Whale",
            ),
            WhaleTarget(
                chain="ETH",
                address="0x000000000000000000000000000000000000dead",
                label="Ethereum Burn Address",
                category="Burn",
            ),
        ]
    )


settings = Settings()
