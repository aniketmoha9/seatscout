# SeatScout — Movie Seat Availability & Pricing Automation

Real-time movie showtime discovery and per-tier seat availability + pricing across **BookMyShow** and **District**, built with FastAPI and Playwright.

## Setup & Prerequisites

Requires Python `>=3.9` and [`uv`](https://docs.astral.sh/uv/).

1. **Install dependencies:**
   ```bash
   uv sync --extra dev
   ```

2. **Browser setup:**
   `app/browser.py` uses system **Google Chrome** (`channel="chrome"`) by default and falls back to Playwright's bundled Chromium. If Google Chrome is not installed (for example, on Linux, Docker, or a fresh machine), install Playwright Chromium:
   ```bash
   uv run playwright install chromium
   # On Linux servers, also install OS browser dependencies:
   uv run playwright install-deps chromium
   ```

3. **Optional environment variable:**
   - `BROWSER_HEADLESS=false` — Launch a visible Chrome window instead of headless mode for debugging.

## Run the Local Web App

```bash
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000
```

*(If port `8000` is already in use, pick any free port such as `--port 8765`.)*

Then open `http://127.0.0.1:8000` (or your chosen port) in your browser:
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

## Testing

Run the offline unit and FastAPI endpoint tests:

```bash
uv run pytest -v
```

## Things to Keep in Mind

- **Network & geo behavior:** Both BookMyShow (`in.bookmyshow.com`) and District (`www.district.in`) target Indian users; running from non-Indian datacenter/cloud IPs may trigger geo-blocks, WAF challenges, or rate limits.
- **No CAPTCHA bypass:** `ensure_no_challenge` in `app/providers/base.py` aborts cleanly if a site presents a CAPTCHA or bot-verification challenge.
- **Concurrency & batch caps:** Seat-map fetches run with a bounded concurrency of `2` (`asyncio.Semaphore(2)` in `app/service.py`) and `/api/seats` accepts up to `25` showtimes per request (`app/models.py`) to avoid rate limits and timeouts.
- **Current scope (movies only):** Both providers currently scrape movie showtimes and seat layouts; live concerts/events are not yet implemented.
- **City slug mapping:** Major cities (including `Delhi-NCR` → `national-capital-region-ncr` on BookMyShow vs `delhi-ncr` on District) are mapped in `app/cities.py`. Unlisted cities fall back to lowercase hyphenated slugs and may need to be added to `KNOWN_CITIES` if a platform uses a custom slug.
- **Multi-language cap & DOM reliance:** Multi-language movies check up to `6` languages per platform. Because scrapers read live site DOM/modals rather than official public APIs, upstream UI changes on BookMyShow or District may occasionally require selector updates.
- **Optional District Official MCP Server:** District provides an official OAuth-protected remote MCP endpoint (`https://mcp-server.district.in/v2/mcp`) for AI clients (configured separately in your MCP client config, not included in this repo). SeatScout itself runs without OAuth via Playwright.
