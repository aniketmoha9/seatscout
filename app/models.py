from __future__ import annotations

from datetime import date as dt_date
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field


class Platform(str, Enum):
    BOOKMYSHOW = "bookmyshow"
    DISTRICT = "district"
    BOTH = "both"


class TimeWindow(str, Enum):
    ALL = "all"
    MORNING = "morning"       # before 12:00
    AFTERNOON = "afternoon"   # 12:00 - 16:59
    EVENING = "evening"       # 17:00 - 20:59
    NIGHT = "night"           # 21:00 onwards


class ShowtimeSearchRequest(BaseModel):
    movie: str = Field(..., min_length=1, description="Movie title to search")
    city: str = Field(..., min_length=1, description="City name (e.g. Bengaluru, Mumbai, Delhi-NCR)")
    date: str = Field(
        default_factory=lambda: dt_date.today().isoformat(),
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Target date in YYYY-MM-DD format",
    )
    platform: Platform = Field(default=Platform.BOTH, description="Target platform")


class ShowtimeItem(BaseModel):
    id: str
    platform: str
    movie_title: str
    city: str
    date: str
    venue_name: str
    venue_code: Optional[str] = None
    venue_url: Optional[str] = None
    showtime: str
    minutes_from_midnight: Optional[int] = None
    language: Optional[str] = None
    format: Optional[str] = None
    screen_info: Optional[str] = None
    status: str = "available"
    cancellable: Optional[bool] = None
    buytickets_url: str
    seat_layout_url: Optional[str] = None
    price_hints: list[str] = Field(default_factory=list)


class ShowtimeFacets(BaseModel):
    venues: list[str] = Field(default_factory=list)
    formats: list[str] = Field(default_factory=list)
    languages: list[str] = Field(default_factory=list)
    platforms: list[str] = Field(default_factory=list)


class ShowtimeSearchResponse(BaseModel):
    query: ShowtimeSearchRequest
    matched_movies: dict[str, Optional[str]] = Field(default_factory=dict)
    showtimes: list[ShowtimeItem] = Field(default_factory=list)
    facets: ShowtimeFacets = Field(default_factory=ShowtimeFacets)
    errors: dict[str, str] = Field(default_factory=dict)


class SeatTierSummary(BaseModel):
    tier_name: str
    price: float
    currency: str = "INR"
    available: int
    booked: int
    total: int
    best_seats: int = 0
    available_seats: list[str] = Field(default_factory=list)


class SeatAvailabilityItem(BaseModel):
    showtime_id: str
    platform: str
    movie_title: str
    city: str
    date: str
    venue_name: str
    showtime: str
    language: Optional[str] = None
    format: Optional[str] = None
    seat_layout_url: Optional[str] = None
    tiers: list[SeatTierSummary] = Field(default_factory=list)
    total_available: int = 0
    total_booked: int = 0
    total_seats: int = 0
    min_price: Optional[float] = None
    max_price: Optional[float] = None
    fetched_at: str
    error: Optional[str] = None


class SeatFetchRequest(BaseModel):
    showtimes: list[ShowtimeItem] = Field(..., min_length=1, max_length=25)
    include_seat_ids: bool = Field(
        default=False,
        description="Include individual available seat labels (e.g. 'E-01') in each tier",
    )


class SeatFetchResponse(BaseModel):
    count: int
    results: list[SeatAvailabilityItem] = Field(default_factory=list)
    errors: list[dict[str, Any]] = Field(default_factory=list)
    fetched_at: str
