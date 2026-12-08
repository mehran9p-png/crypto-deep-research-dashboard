from __future__ import annotations

from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import html
import logging
import re
from typing import Any, Dict, List, Optional

import feedparser
import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.config import settings
from backend.models import NewsItem

logger = logging.getLogger(__name__)

HIGH_IMPACT_KEYWORDS: Dict[str, int] = {
    "etf": 25,
    "sec": 25,
    "fed": 20,
    "fomc": 20,
    "inflation": 15,
    "cpi": 15,
    "hack": 30,
    "exploit": 30,
    "breach": 25,
    "whale": 15,
    "outflow": 20,
    "inflow": 20,
    "blackrock": 20,
    "fidelity": 15,
    "bitcoin": 10,
    "ethereum": 10,
    "regulation": 15,
    "approve": 15,
    "approval": 15,
    "liquidation": 15,
    "reserve": 15,
}


def _clean_html_summary(raw_html: Optional[str]) -> Optional[str]:
    if not raw_html:
        return None
    unescaped = html.unescape(raw_html)
    no_tags = re.sub(r"<[^>]+>", " ", unescaped)
    compact = re.sub(r"\s+", " ", no_tags).strip()
    return compact[:800] if compact else None


def _parse_entry_datetime(entry: Any) -> datetime:
    for attr in ("published", "updated", "created"):
        val = getattr(entry, attr, None)
        if val:
            try:
                dt = parsedate_to_datetime(str(val))
                if dt.tzinfo is None:
                    return dt.replace(tzinfo=timezone.utc)
                return dt.astimezone(timezone.utc)
            except Exception:
                pass
            try:
                dt_iso = datetime.fromisoformat(str(val).replace("Z", "+00:00"))
                if dt_iso.tzinfo is None:
                    return dt_iso.replace(tzinfo=timezone.utc)
                return dt_iso.astimezone(timezone.utc)
            except Exception:
                pass

    for struct_attr in ("published_parsed", "updated_parsed"):
        st = getattr(entry, struct_attr, None)
        if st:
            try:
                return datetime(*st[:6], tzinfo=timezone.utc)
            except Exception:
                pass

    return datetime.now(timezone.utc)


def _compute_importance_score(title: str, summary: Optional[str], published_at: datetime) -> int:
    text = f"{title} {summary or ''}".lower()
    score = 20

    for kw, weight in HIGH_IMPACT_KEYWORDS.items():
        if re.search(rf"\b{re.escape(kw)}\b", text):
            score += weight

    age_hours = max(0.0, (datetime.now(timezone.utc) - published_at).total_seconds() / 3600.0)
    if age_hours <= 6:
        score += 15
    elif age_hours <= 24:
        score += 8
    elif age_hours > 72:
        score -= 10

    return max(0, min(100, score))


async def collect_news_feeds(db: Session) -> List[NewsItem]:
    timeout = httpx.Timeout(settings.http_timeout_seconds)
    headers = {
        "User-Agent": "Mozilla/5.0 CryptoDashboardRSS/1.0",
        "Accept": "application/rss+xml, application/xml, text/xml, */*",
    }

    saved_items: List[NewsItem] = []

    async with httpx.AsyncClient(timeout=timeout, headers=headers, follow_redirects=True) as client:
        for source_name, feed_url in settings.rss_feeds:
            try:
                resp = await client.get(feed_url)
                resp.raise_for_status()
                parsed = feedparser.parse(resp.text)

                for entry in parsed.entries[:20]:
                    raw_title = getattr(entry, "title", "") or ""
                    title = re.sub(r"\s+", " ", html.unescape(raw_title)).strip()[:256]
                    link = (getattr(entry, "link", "") or "").strip()[:512]
                    if not title or not link:
                        continue

                    raw_summary = getattr(entry, "summary", None) or getattr(entry, "description", None)
                    summary = _clean_html_summary(raw_summary)
                    pub_dt = _parse_entry_datetime(entry)
                    score = _compute_importance_score(title, summary, pub_dt)

                    existing = db.execute(select(NewsItem).where(NewsItem.url == link)).scalar_one_or_none()
                    if existing:
                        existing.importance_score = score
                        if summary and not existing.summary_raw:
                            existing.summary_raw = summary
                        saved_items.append(existing)
                    else:
                        item = NewsItem(
                            title=title,
                            url=link,
                            source=source_name,
                            summary_raw=summary,
                            importance_score=score,
                            published_at=pub_dt,
                        )
                        db.add(item)
                        saved_items.append(item)

                db.commit()
            except Exception as exc:
                db.rollback()
                logger.warning("RSS feed failed for %s (%s): %s", source_name, feed_url, exc)

    for item in saved_items:
        try:
            db.refresh(item)
        except Exception:
            pass

    return saved_items
