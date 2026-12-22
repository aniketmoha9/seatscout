from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.cities import KNOWN_CITIES
from app.models import SeatFetchRequest, SeatFetchResponse, ShowtimeSearchRequest, ShowtimeSearchResponse
from app.service import ReservationService

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    service = ReservationService()
    app.state.service = service
    try:
        yield
    finally:
        await service.close()


app = FastAPI(
    title="Seat Availability Automation",
    description="Real-time movie seat availability & pricing across BookMyShow and District",
    version="0.1.0",
    lifespan=lifespan,
)

if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/cities")
async def list_cities() -> list[dict[str, str]]:
    return [
        {
            "name": c.display_name,
            "bookmyshow_slug": c.bookmyshow_slug,
            "district_slug": c.district_slug,
        }
        for c in KNOWN_CITIES
    ]


@app.post("/api/showtimes", response_model=ShowtimeSearchResponse)
async def api_search_showtimes(req: ShowtimeSearchRequest) -> ShowtimeSearchResponse:
    service: ReservationService = app.state.service
    return await service.search_showtimes(req)


@app.post("/api/seats", response_model=SeatFetchResponse)
async def api_fetch_seats(req: SeatFetchRequest) -> SeatFetchResponse:
    service: ReservationService = app.state.service
    return await service.fetch_seats(req)
