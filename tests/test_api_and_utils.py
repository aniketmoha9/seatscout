from __future__ import annotations

from fastapi.testclient import TestClient

from app.cities import resolve_city
from app.main import app
from app.models import ShowtimeItem, TimeWindow
from app.providers.base import parse_price, parse_time_to_minutes, score_movie_match
from app.service import filter_showtimes


def test_city_resolution():
    blr = resolve_city("Bangalore")
    assert blr.bookmyshow_slug == "bengaluru"
    assert blr.district_slug == "bengaluru"

    delhi = resolve_city("Delhi")
    assert delhi.bookmyshow_slug == "national-capital-region-ncr"
    assert delhi.district_slug == "delhi-ncr"


def test_time_and_price_parsing():
    assert parse_time_to_minutes("07:05 AM") == 7 * 60 + 5
    assert parse_time_to_minutes("12:30 PM") == 12 * 60 + 30
    assert parse_time_to_minutes("10:15 PM") == 22 * 60 + 15
    assert parse_price("₹ 450.00") == 450.0
    assert parse_price("₹1,250") == 1250.0


def test_movie_matching():
    assert score_movie_match("Dune: Part Three", "Dune: Part Three") == 1.0
    assert score_movie_match("Avengers", "Avengers: Doomsday") > 0.9


def test_showtime_filtering():
    items = [
        ShowtimeItem(
            id="1",
            platform="bookmyshow",
            movie_title="Test",
            city="Bengaluru",
            date="2026-12-22",
            venue_name="PVR Orion Mall",
            showtime="10:30 AM",
            minutes_from_midnight=630,
            language="English",
            format="IMAX 2D",
            buytickets_url="https://example.com/1",
        ),
        ShowtimeItem(
            id="2",
            platform="district",
            movie_title="Test",
            city="Bengaluru",
            date="2026-12-22",
            venue_name="INOX Mantri",
            showtime="07:15 PM",
            minutes_from_midnight=1155,
            language="Hindi",
            format="2D",
            buytickets_url="https://example.com/2",
        ),
    ]

    morning = filter_showtimes(items, time_window=TimeWindow.MORNING)
    assert [x.id for x in morning] == ["1"]

    imax = filter_showtimes(items, fmt="imax")
    assert [x.id for x in imax] == ["1"]

    inox = filter_showtimes(items, venue="mantri", language="hindi")
    assert [x.id for x in inox] == ["2"]


def test_fastapi_endpoints():
    with TestClient(app) as client:
        health = client.get("/api/health")
        assert health.status_code == 200
        assert health.json() == {"status": "ok"}

        cities = client.get("/api/cities")
        assert cities.status_code == 200
        data = cities.json()
        assert any(c["name"] == "Bengaluru" for c in data)
        assert any(c["bookmyshow_slug"] == "national-capital-region-ncr" for c in data)

        home = client.get("/")
        assert home.status_code == 200
        assert "SeatScout" in home.text
