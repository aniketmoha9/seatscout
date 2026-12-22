from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from difflib import SequenceMatcher
from typing import Optional

from playwright.async_api import Page

from app.models import SeatAvailabilityItem, SeatTierSummary, ShowtimeItem


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def parse_time_to_minutes(time_str: str) -> Optional[int]:
    """Convert '10:10 PM' or '07:05 AM' to minutes since midnight."""
    m = re.search(r"(\d{1,2}):(\d{2})\s*(AM|PM)", time_str.strip(), re.IGNORECASE)
    if not m:
        return None
    hour = int(m.group(1))
    minute = int(m.group(2))
    ampm = m.group(3).upper()
    if ampm == "PM" and hour != 12:
        hour += 12
    elif ampm == "AM" and hour == 12:
        hour = 0
    return hour * 60 + minute


def parse_price(text: str) -> Optional[float]:
    """Extract numeric INR price from strings like '₹ 450.00' or '₹99'."""
    cleaned = text.replace(",", "")
    m = re.search(r"(\d+(?:\.\d+)?)", cleaned)
    return float(m.group(1)) if m else None


def normalize_title(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def score_movie_match(query: str, candidate: str) -> float:
    """Return [0.0, 1.0] match score between user query and candidate movie title."""
    q = normalize_title(query)
    c = normalize_title(candidate)
    if not q or not c:
        return 0.0
    if q == c:
        return 1.0
    if q in c:
        return 0.92 + min(0.07, len(q) / max(len(c), 1) * 0.07)
    if c in q:
        return 0.85
    q_tokens = set(q.split())
    c_tokens = set(c.split())
    overlap = len(q_tokens & c_tokens) / max(len(q_tokens | c_tokens), 1)
    seq = SequenceMatcher(None, q, c).ratio()
    return max(overlap * 0.9, seq)


def make_showtime_id(
    platform: str,
    city: str,
    date: str,
    venue_name: str,
    showtime: str,
    language: Optional[str] = None,
    fmt: Optional[str] = None,
) -> str:
    raw = "|".join([platform, city, date, venue_name, showtime, language or "", fmt or ""])
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def build_seat_availability(
    showtime: ShowtimeItem,
    tiers: list[SeatTierSummary],
    seat_layout_url: Optional[str],
    include_seat_ids: bool,
) -> SeatAvailabilityItem:
    normalized_tiers: list[SeatTierSummary] = []
    for tier in tiers:
        normalized_tiers.append(
            tier.model_copy(
                update={"available_seats": tier.available_seats if include_seat_ids else []}
            )
        )

    total_available = sum(t.available for t in normalized_tiers)
    total_booked = sum(t.booked for t in normalized_tiers)
    total_seats = sum(t.total for t in normalized_tiers)
    prices = [t.price for t in normalized_tiers if t.price > 0]

    return SeatAvailabilityItem(
        showtime_id=showtime.id,
        platform=showtime.platform,
        movie_title=showtime.movie_title,
        city=showtime.city,
        date=showtime.date,
        venue_name=showtime.venue_name,
        showtime=showtime.showtime,
        language=showtime.language,
        format=showtime.format,
        seat_layout_url=seat_layout_url or showtime.seat_layout_url,
        tiers=normalized_tiers,
        total_available=total_available,
        total_booked=total_booked,
        total_seats=total_seats,
        min_price=min(prices) if prices else None,
        max_price=max(prices) if prices else None,
        fetched_at=utc_now_iso(),
    )


async def ensure_no_challenge(page: Page, platform_label: str) -> None:
    """Abort cleanly if the target site presents a CAPTCHA or bot block."""
    title = (await page.title()).lower()
    body_snippet = ""
    try:
        body_snippet = (await page.locator("body").inner_text(timeout=3000))[:600].lower()
    except Exception:
        pass

    markers = (
        "verify you are human",
        "just a moment",
        "attention required",
        "cloudflare",
        "access denied",
        "captcha",
    )
    if any(m in title or m in body_snippet for m in markers):
        raise RuntimeError(
            f"{platform_label} presented an anti-bot/CAPTCHA verification challenge "
            "and cannot be automated in this session."
        )
