from __future__ import annotations

import argparse
import asyncio
import json
from datetime import date as dt_date

from app.models import Platform, SeatFetchRequest, ShowtimeSearchRequest, TimeWindow
from app.service import ReservationService, filter_showtimes


async def _run(args: argparse.Namespace) -> dict:
    service = ReservationService()
    try:
        search_resp = await service.search_showtimes(
            ShowtimeSearchRequest(
                movie=args.movie,
                city=args.city,
                date=args.date,
                platform=Platform(args.platform),
            )
        )
        filtered = filter_showtimes(
            search_resp.showtimes,
            venue=args.venue,
            fmt=args.format,
            language=args.language,
            time_window=TimeWindow(args.time_window),
        )
        if args.max_shows and args.max_shows > 0:
            filtered = filtered[: args.max_shows]

        if args.showtimes_only or not filtered:
            payload = search_resp.model_dump()
            payload["filtered_showtimes"] = [s.model_dump() for s in filtered]
            return payload

        seats_resp = await service.fetch_seats(
            SeatFetchRequest(showtimes=filtered, include_seat_ids=args.include_seats)
        )
        return {
            "query": search_resp.query.model_dump(),
            "matched_movies": search_resp.matched_movies,
            "total_showtimes_found": len(search_resp.showtimes),
            "filtered_showtimes_checked": len(filtered),
            "search_errors": search_resp.errors,
            "seats": seats_resp.model_dump(),
        }
    finally:
        await service.close()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Fetch real-time movie seat availability and prices as JSON."
    )
    parser.add_argument("--movie", required=True, help="Movie title")
    parser.add_argument("--city", required=True, help="City name (e.g. Bengaluru, Mumbai)")
    parser.add_argument(
        "--date",
        default=dt_date.today().isoformat(),
        help="Target date in YYYY-MM-DD format (default: today)",
    )
    parser.add_argument(
        "--platform",
        choices=[p.value for p in Platform],
        default=Platform.BOTH.value,
        help="Platform to query",
    )
    parser.add_argument("--venue", default=None, help="Filter by venue substring")
    parser.add_argument("--format", default=None, help="Filter by format/screen (e.g. IMAX, 2D)")
    parser.add_argument("--language", default=None, help="Filter by language (e.g. English)")
    parser.add_argument(
        "--time-window",
        choices=[t.value for t in TimeWindow],
        default=TimeWindow.ALL.value,
        help="Filter by time window",
    )
    parser.add_argument(
        "--max-shows",
        type=int,
        default=5,
        help="Max filtered showtimes to fetch exact seat maps for (default: 5; 0 = all up to 25)",
    )
    parser.add_argument(
        "--include-seats",
        action="store_true",
        help="Include individual available seat IDs (e.g. E-01)",
    )
    parser.add_argument(
        "--showtimes-only",
        action="store_true",
        help="Only list showtimes without fetching individual seat maps",
    )
    args = parser.parse_args()
    result = asyncio.run(_run(args))
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
