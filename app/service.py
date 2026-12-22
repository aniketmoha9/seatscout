from __future__ import annotations

import asyncio
from typing import Optional

from app.browser import BrowserManager
from app.models import (
    Platform,
    SeatAvailabilityItem,
    SeatFetchRequest,
    SeatFetchResponse,
    ShowtimeFacets,
    ShowtimeItem,
    ShowtimeSearchRequest,
    ShowtimeSearchResponse,
    TimeWindow,
)
from app.providers.base import utc_now_iso
from app.providers.bookmyshow import fetch_bookmyshow_seats, search_bookmyshow_showtimes
from app.providers.district import fetch_district_seats, search_district_showtimes


def matches_time_window(minutes: Optional[int], window: TimeWindow) -> bool:
    if window == TimeWindow.ALL or minutes is None:
        return True
    if window == TimeWindow.MORNING:
        return minutes < 12 * 60
    if window == TimeWindow.AFTERNOON:
        return 12 * 60 <= minutes < 17 * 60
    if window == TimeWindow.EVENING:
        return 17 * 60 <= minutes < 21 * 60
    if window == TimeWindow.NIGHT:
        return minutes >= 21 * 60
    return True


def filter_showtimes(
    showtimes: list[ShowtimeItem],
    venue: Optional[str] = None,
    fmt: Optional[str] = None,
    language: Optional[str] = None,
    time_window: TimeWindow = TimeWindow.ALL,
) -> list[ShowtimeItem]:
    """Filter showtimes by venue substring, format, language, or time of day."""
    out: list[ShowtimeItem] = []
    v_q = venue.strip().lower() if venue else None
    f_q = fmt.strip().lower() if fmt else None
    l_q = language.strip().lower() if language else None

    for item in showtimes:
        if v_q and v_q not in item.venue_name.lower():
            continue
        if f_q:
            combined_fmt = f"{item.format or ''} {item.screen_info or ''}".lower()
            if f_q not in combined_fmt:
                continue
        if l_q and (item.language or "").lower() != l_q:
            continue
        if not matches_time_window(item.minutes_from_midnight, time_window):
            continue
        out.append(item)
    return out


class ReservationService:
    """Coordinates showtime discovery and real-time seat scraping across platforms."""

    def __init__(self, browser_manager: Optional[BrowserManager] = None) -> None:
        self.browser = browser_manager or BrowserManager()

    async def close(self) -> None:
        await self.browser.stop()

    async def _search_one(
        self, platform_name: str, req: ShowtimeSearchRequest
    ) -> tuple[str, Optional[str], list[ShowtimeItem], Optional[str]]:
        try:
            async with self.browser.new_page() as page:
                if platform_name == Platform.BOOKMYSHOW.value:
                    title, items = await search_bookmyshow_showtimes(
                        page, req.movie, req.city, req.date
                    )
                elif platform_name == Platform.DISTRICT.value:
                    title, items = await search_district_showtimes(
                        page, req.movie, req.city, req.date
                    )
                else:
                    raise ValueError(f"Unsupported platform: {platform_name}")
                return platform_name, title, items, None
        except Exception as exc:
            return platform_name, None, [], str(exc)

    async def search_showtimes(self, req: ShowtimeSearchRequest) -> ShowtimeSearchResponse:
        targets = (
            [Platform.BOOKMYSHOW.value, Platform.DISTRICT.value]
            if req.platform == Platform.BOTH
            else [req.platform.value]
        )

        results = await asyncio.gather(*(self._search_one(p, req) for p in targets))

        matched_movies: dict[str, Optional[str]] = {}
        all_showtimes: list[ShowtimeItem] = []
        errors: dict[str, str] = {}

        for platform_name, title, items, err in results:
            matched_movies[platform_name] = title
            all_showtimes.extend(items)
            if err:
                errors[platform_name] = err

        all_showtimes.sort(
            key=lambda x: (x.minutes_from_midnight or 9999, x.venue_name, x.platform)
        )

        facets = ShowtimeFacets(
            venues=sorted({s.venue_name for s in all_showtimes}),
            formats=sorted({s.format for s in all_showtimes if s.format}),
            languages=sorted({s.language for s in all_showtimes if s.language}),
            platforms=sorted({s.platform for s in all_showtimes}),
        )

        return ShowtimeSearchResponse(
            query=req,
            matched_movies=matched_movies,
            showtimes=all_showtimes,
            facets=facets,
            errors=errors,
        )

    async def fetch_seats(self, req: SeatFetchRequest) -> SeatFetchResponse:
        sem = asyncio.Semaphore(2)

        async def _fetch_one(showtime: ShowtimeItem) -> SeatAvailabilityItem:
            async with sem:
                try:
                    async with self.browser.new_page() as page:
                        if showtime.platform == Platform.BOOKMYSHOW.value:
                            return await fetch_bookmyshow_seats(
                                page, showtime, include_seat_ids=req.include_seat_ids
                            )
                        if showtime.platform == Platform.DISTRICT.value:
                            return await fetch_district_seats(
                                page, showtime, include_seat_ids=req.include_seat_ids
                            )
                        raise ValueError(f"Unsupported platform: {showtime.platform}")
                except Exception as exc:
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
                        seat_layout_url=showtime.seat_layout_url,
                        fetched_at=utc_now_iso(),
                        error=str(exc),
                    )

        fetched = await asyncio.gather(*(_fetch_one(s) for s in req.showtimes))
        errors = [
            {
                "showtime_id": item.showtime_id,
                "platform": item.platform,
                "venue_name": item.venue_name,
                "showtime": item.showtime,
                "error": item.error,
            }
            for item in fetched
            if item.error
        ]

        return SeatFetchResponse(
            count=len(fetched),
            results=list(fetched),
            errors=errors,
            fetched_at=utc_now_iso(),
        )
