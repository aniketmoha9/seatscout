# SeatScout — Movie Seat Availability & Pricing Automation

Real-time movie showtime discovery and per-tier seat availability + pricing across **BookMyShow** and **District**, built with FastAPI and Playwright.

## Run the Local Web App

```bash
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Then open `http://127.0.0.1:8000` in your browser:
1. Enter **Movie Name**, **City**, **Date**, and **Platform** (`Both`, `BookMyShow`, or `District`).
2. Inspect and filter **Showtimes** by theater, platform, format/language, or time window.
3. Click **Fetch Real-Time Seats & Prices** to get live seat counts & prices by tier, plus switch to **JSON Output** to copy or download the structured JSON payload.

## Automation JSON CLI

For downstream automation scripts:

```bash
uv run check-seats \
  --movie "Dune: Part Three" \
  --city "Bengaluru" \
  --date 2026-12-22 \
  --platform district \
  --venue "Orion" \
  --max-shows 2
```

Add `--include-seats` to include exact available seat labels (e.g. `"E-01"`), or `--showtimes-only` to return just Stage 1 showtimes.

## API Endpoints

- `GET /api/health` — Service health check
- `GET /api/cities` — Supported city slug mappings
- `POST /api/showtimes` — Stage 1 showtime & venue search
- `POST /api/seats` — Stage 2 real-time per-tier seat counts & prices
