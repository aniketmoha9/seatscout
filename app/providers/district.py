from __future__ import annotations

import re
from typing import Optional
from urllib.parse import urljoin

from playwright.async_api import Page

from app.cities import resolve_city
from app.models import SeatAvailabilityItem, SeatTierSummary, ShowtimeItem
from app.providers.base import (
    build_seat_availability,
    ensure_no_challenge,
    make_showtime_id,
    parse_price,
    parse_time_to_minutes,
    score_movie_match,
)

DISTRICT_BASE = "https://www.district.in"


async def _find_movie_on_district(page: Page, movie_query: str) -> tuple[str, str, str]:
    """Scan District /movies/ listing and return (title, movie_slug, movie_id)."""
    await page.goto(f"{DISTRICT_BASE}/movies/", wait_until="domcontentloaded")
    await ensure_no_challenge(page, "District")

    await page.locator('a[href*="-movie-tickets-"]').first.wait_for(
        state="attached", timeout=15000
    )

    # Scroll once to ensure lazy-loaded movie cards populate
    await page.evaluate("window.scrollTo(0, document.body.scrollHeight * 0.5)")
    await page.wait_for_timeout(400)
    await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
    await page.wait_for_timeout(400)

    candidates = await page.evaluate(
        """() => {
            const links = Array.from(document.querySelectorAll('a[href*="-movie-tickets-"]'));
            const seen = new Set();
            const out = [];
            for (const a of links) {
                const href = a.getAttribute('href') || '';
                if (!href || seen.has(href)) continue;
                seen.add(href);
                const imgAlt = a.querySelector('img')?.getAttribute('alt') || '';
                const text = (a.innerText || imgAlt || '').trim();
                out.push({ href, text });
            }
            return out;
        }"""
    )

    best_score = -1.0
    best_match: Optional[tuple[str, str, str]] = None

    for item in candidates:
        m = re.search(r"/movies/(.+?)-movie-tickets-(?:in-[^/]+-)?(MV\d+)", item["href"])
        if not m:
            continue
        movie_slug = m.group(1)
        movie_id = m.group(2)
        slug_title = movie_slug.replace("-", " ").title()
        lines = [ln.strip() for ln in item["text"].splitlines() if ln.strip()]
        candidate_title = lines[0] if lines else slug_title
        score = max(
            score_movie_match(movie_query, candidate_title),
            score_movie_match(movie_query, slug_title),
        )
        if score > best_score:
            best_score = score
            best_match = (candidate_title if lines else slug_title, movie_slug, movie_id)

    if not best_match or best_score < 0.35:
        raise ValueError(f"Could not find movie '{movie_query}' currently listed on District.")

    return best_match


async def _extract_district_language_urls(page: Page) -> list[tuple[Optional[str], str]]:
    """If the 'Choose preferred language' modal is open, collect (language, url) pairs."""
    modal = page.locator('[class*="_bottomSheetContent"]').filter(
        has_text=re.compile(r"Choose preferred language", re.I)
    )
    try:
        visible = await modal.first.is_visible(timeout=2500)
    except Exception:
        visible = False

    if not visible:
        return [(None, page.url)]

    labels = modal.first.locator('label[data-testid="radio-label"]')
    count = await labels.count()
    if count == 0:
        proceed_link = modal.first.locator('a:has(button[aria-label="Proceed"])').first
        href = await proceed_link.get_attribute("href")
        return [(None, urljoin(DISTRICT_BASE, href) if href else page.url)]

    results: list[tuple[Optional[str], str]] = []
    for idx in range(count):
        lbl = labels.nth(idx)
        for_attr = (await lbl.get_attribute("for") or "").strip()
        lang_name = for_attr.removesuffix("_lsd").strip() if for_attr else None
        if not lang_name:
            lang_name = (await lbl.inner_text()).splitlines()[0].strip() or None
        await lbl.click()
        await page.wait_for_timeout(150)
        proceed_link = modal.first.locator('a:has(button[aria-label="Proceed"])').first
        href = await proceed_link.get_attribute("href")
        if href:
            results.append((lang_name, urljoin(DISTRICT_BASE, href)))

    return results or [(None, page.url)]


async def _parse_district_showtimes(
    page: Page,
    movie_title: str,
    city_name: str,
    date_str: str,
    buytickets_url: str,
    language_label: Optional[str],
) -> list[ShowtimeItem]:
    """Extract all venues and showtime buttons on the active District sessions page."""
    # Check if sessions exist on this page
    try:
        await page.locator('[class*="_sessionsListing"]').first.wait_for(
            state="visible", timeout=8000
        )
    except Exception:
        return []

    rows = await page.evaluate(
        """() => {
            const items = Array.from(
                document.querySelectorAll('[class*="_sessionsListing"] > li[class*="_movieSessions"]')
            );
            const out = [];
            for (const li of items) {
                const venueLink = li.querySelector('[class*="_titleFlex"] a');
                const venueName = venueLink ? (venueLink.innerText || '').trim() : '';
                const venueHref = venueLink ? venueLink.getAttribute('href') : null;
                if (!venueName) continue;

                let venueCode = null;
                if (venueHref) {
                    const m = venueHref.match(/-(CD\\d+)$/);
                    if (m) venueCode = m[1];
                }

                const cancelEl = li.querySelector('[class*="_cancelLabel"]');
                const cancelText = cancelEl ? (cancelEl.innerText || '').toLowerCase() : '';
                let cancellable = null;
                if (cancelText.includes('allows cancellation')) cancellable = true;
                else if (cancelText.includes('non-cancellable')) cancellable = false;

                const timeBlocks = Array.from(li.querySelectorAll('li[class*="_timeblock"][role="button"]'));
                const shows = [];
                for (const tb of timeBlocks) {
                    const timeEl = tb.querySelector('[class*="_time"]');
                    const rawTime = timeEl ? (timeEl.innerText || '').trim() : '';
                    const tm = rawTime.match(/\\d{1,2}:\\d{2}\\s*(?:AM|PM)/i);
                    const timeText = tm ? tm[0].replace(/\\s+/, ' ').toUpperCase() : rawTime.split(/\\n/)[0].trim();
                    if (!timeText) continue;

                    const timeClasses = timeEl ? timeEl.className : '';
                    let status = 'available';
                    if (timeClasses.includes('yellowCol')) status = 'filling_fast';
                    else if (timeClasses.includes('redCol')) status = 'almost_full';

                    const frmtEl = tb.querySelector('[class*="_timeblock__frmt"]');
                    const premEl = tb.querySelector('[class*="_premiumLabel"]');
                    const frmtText = frmtEl ? (frmtEl.innerText || '').trim() : '';
                    const premText = premEl ? (premEl.innerText || '').trim() : '';

                    const anchor = tb.querySelector('a[href*="/movies/seat-layout/"]');
                    const seatHref = anchor ? anchor.getAttribute('href') : null;

                    shows.push({
                        time: timeText,
                        status,
                        screenInfo: frmtText || null,
                        formatLabel: premText || null,
                        seatHref,
                    });
                }
                out.push({ venueName, venueCode, venueHref, cancellable, shows });
            }
            return out;
        }"""
    )

    items: list[ShowtimeItem] = []
    seen_ids: set[str] = set()
    for r in rows:
        for sh in r["shows"]:
            fmt = sh["formatLabel"] or "2D"
            sid = make_showtime_id(
                "district",
                city_name,
                date_str,
                r["venueName"],
                sh["time"],
                language_label,
                sh["screenInfo"] or fmt,
            )
            if sid in seen_ids:
                continue
            seen_ids.add(sid)
            items.append(
                ShowtimeItem(
                    id=sid,
                    platform="district",
                    movie_title=movie_title,
                    city=city_name,
                    date=date_str,
                    venue_name=r["venueName"],
                    venue_code=r["venueCode"],
                    venue_url=(
                        urljoin(DISTRICT_BASE, r["venueHref"]) if r["venueHref"] else None
                    ),
                    showtime=sh["time"],
                    minutes_from_midnight=parse_time_to_minutes(sh["time"]),
                    language=language_label,
                    format=fmt,
                    screen_info=sh["screenInfo"],
                    status=sh["status"],
                    cancellable=r["cancellable"],
                    buytickets_url=buytickets_url,
                    seat_layout_url=(
                        urljoin(DISTRICT_BASE, sh["seatHref"]) if sh["seatHref"] else None
                    ),
                )
            )
    return items


async def search_district_showtimes(
    page: Page, movie_query: str, city_input: str, date_str: str
) -> tuple[str, list[ShowtimeItem]]:
    """Search District for a movie in a city on YYYY-MM-DD and return showtimes."""
    city = resolve_city(city_input)
    movie_title, movie_slug, movie_id = await _find_movie_on_district(page, movie_query)

    base_url = (
        f"{DISTRICT_BASE}/movies/{movie_slug}-movie-tickets-in-{city.district_slug}-{movie_id}"
        f"?fromdate={date_str}"
    )
    await page.goto(base_url, wait_until="domcontentloaded")
    await ensure_no_challenge(page, "District")

    try:
        h1 = (await page.locator("h1").first.inner_text(timeout=3000)).strip()
        if h1:
            movie_title = h1
    except Exception:
        pass

    lang_urls = await _extract_district_language_urls(page)
    all_items: list[ShowtimeItem] = []

    # Cap language tabs to 6 so multi-language movies cover all major languages
    for lang_label, lang_url in lang_urls[:6]:
        if lang_url != page.url:
            await page.goto(lang_url, wait_until="domcontentloaded")
            await ensure_no_challenge(page, "District")
        items = await _parse_district_showtimes(
            page=page,
            movie_title=movie_title,
            city_name=city.display_name,
            date_str=date_str,
            buytickets_url=lang_url,
            language_label=lang_label,
        )
        all_items.extend(items)

    all_items.sort(key=lambda x: (x.minutes_from_midnight or 9999, x.venue_name))
    return movie_title, all_items


async def _navigate_to_district_seat_layout(page: Page, showtime: ShowtimeItem) -> str:
    """Open District seat-layout page directly or by clicking the matching showtime."""
    if showtime.seat_layout_url:
        await page.goto(showtime.seat_layout_url, wait_until="domcontentloaded")
        await ensure_no_challenge(page, "District")
        return page.url

    # Strip frmtid in cold contexts because direct ?frmtid= URLs can return 'No show found'
    clean_url = re.sub(r"([?&])frmtid=[^&]+&?", r"\1", showtime.buytickets_url).rstrip("?&")
    await page.goto(clean_url, wait_until="domcontentloaded")
    await ensure_no_challenge(page, "District")

    # Select language & click Proceed if the language modal appears
    modal = page.locator('[class*="_bottomSheetContent"]').filter(
        has_text=re.compile(r"Choose preferred language", re.I)
    )
    try:
        if await modal.first.is_visible(timeout=2500):
            if showtime.language:
                lbl = modal.first.locator(
                    f'label[data-testid="radio-label"][for="{showtime.language}_lsd"]'
                )
                if await lbl.count():
                    await lbl.first.click()
                    await page.wait_for_timeout(150)
            proceed_link = modal.first.locator('a:has(button[aria-label="Proceed"])').first
            href = await proceed_link.get_attribute("href")
            if href:
                await page.goto(urljoin(DISTRICT_BASE, href), wait_until="domcontentloaded")
    except Exception:
        pass

    await page.locator('[class*="_sessionsListing"]').first.wait_for(
        state="visible", timeout=12000
    )

    clicked = await page.evaluate(
        """({ targetVenue, targetCode, targetTime, targetScreen }) => {
            const items = Array.from(
                document.querySelectorAll('[class*="_sessionsListing"] > li[class*="_movieSessions"]')
            );
            for (const li of items) {
                const venueLink = li.querySelector('[class*="_titleFlex"] a');
                const venueName = venueLink ? (venueLink.innerText || '').trim().toLowerCase() : '';
                const venueHref = venueLink ? (venueLink.getAttribute('href') || '').toLowerCase() : '';
                const venueMatch =
                    (targetCode && venueHref.includes(targetCode)) ||
                    venueName === targetVenue ||
                    venueName.includes(targetVenue);
                if (!venueMatch) continue;

                const timeBlocks = Array.from(li.querySelectorAll('li[class*="_timeblock"][role="button"]'));
                const matchingTime = timeBlocks.filter(tb => {
                    const raw = tb.querySelector('[class*="_time"]')?.innerText?.trim() || '';
                    const m = raw.match(/\\d{1,2}:\\d{2}\\s*(?:AM|PM)/i);
                    const t = (m ? m[0].replace(/\\s+/, ' ') : raw.split(/\\n/)[0]).trim().toLowerCase();
                    return t === targetTime;
                });
                for (const tb of matchingTime) {
                    const frmt = tb.querySelector('[class*="_timeblock__frmt"]')?.innerText?.trim().toLowerCase() || '';
                    if (matchingTime.length === 1 || !targetScreen || frmt === targetScreen) {
                        tb.click();
                        return true;
                    }
                }
                if (matchingTime.length > 0) {
                    matchingTime[0].click();
                    return true;
                }
            }
            return false;
        }""",
        {
            "targetVenue": showtime.venue_name.strip().lower(),
            "targetCode": (showtime.venue_code or "").strip().lower(),
            "targetTime": showtime.showtime.strip().lower(),
            "targetScreen": (showtime.screen_info or "").strip().lower(),
        },
    )

    if not clicked:
        raise ValueError(
            f"Could not locate showtime {showtime.showtime} at '{showtime.venue_name}' on District."
        )

    await page.wait_for_url(re.compile(r"/movies/seat-layout/"), timeout=15000)
    await ensure_no_challenge(page, "District")
    return page.url


async def fetch_district_seats(
    page: Page, showtime: ShowtimeItem, include_seat_ids: bool = False
) -> SeatAvailabilityItem:
    """Fetch real-time per-tier seat counts & prices from District seat-layout."""
    seat_layout_url = await _navigate_to_district_seat_layout(page, showtime)

    await page.locator(
        '#available-seat, [aria-label*="unavailable seat"]'
    ).first.wait_for(state="attached", timeout=15000)

    raw_data = await page.evaluate(
        """() => {
            const main = document.querySelector('main') || document.body;
            const textLines = (main.innerText || '').split(/\\n+/).map(s => s.trim()).filter(Boolean);
            const headerPrices = {};
            const tierOrder = [];
            for (const line of textLines) {
                const m = line.match(/^(.+?):\\s*₹\\s*([\\d,]+(?:\\.\\d+)?)/);
                if (m) {
                    const cls = m[1].trim().toUpperCase();
                    const price = parseFloat(m[2].replace(/,/g, ''));
                    headerPrices[cls] = price;
                    if (!tierOrder.includes(cls)) tierOrder.push(cls);
                }
            }

            const seatEls = Array.from(
                document.querySelectorAll('#available-seat, [aria-label*="unavailable seat"]')
            );
            const seats = [];
            for (const el of seatEls) {
                const aria = el.getAttribute('aria-label') || '';
                const isAvail = el.id === 'available-seat' || /^available\\s+seat/i.test(aria);
                const clsM = aria.match(/class\\s+([^,]+)/i);
                const rowM = aria.match(/row\\s+([^,]+)/i);
                const colM = aria.match(/column\\s+([^,]+)/i);
                const priceM = aria.match(/price\\s+([\\d.,]+)/i);
                const cls = clsM ? clsM[1].trim().toUpperCase() : 'UNKNOWN';
                if (!tierOrder.includes(cls)) tierOrder.push(cls);

                const style = el.getAttribute('style') || '';
                const isBest = isAvail && (style.includes('box-shadow') || style.includes('97, 165, 234'));
                const labelText = (el.innerText || '').trim();

                seats.push({
                    cls,
                    row: rowM ? rowM[1].trim() : '',
                    seatNum: labelText || (colM ? colM[1].trim() : ''),
                    price: priceM ? parseFloat(priceM[1].replace(/,/g, '')) : (headerPrices[cls] ?? 0),
                    available: isAvail,
                    best: isBest,
                });
            }
            return { headerPrices, tierOrder, seats };
        }"""
    )

    grouped: dict[str, dict] = {}
    for cls in raw_data["tierOrder"]:
        if cls == "UNKNOWN":
            continue
        grouped[cls] = {
            "price": raw_data["headerPrices"].get(cls, 0.0),
            "available": 0,
            "booked": 0,
            "best": 0,
            "seat_ids": [],
        }

    for s in raw_data["seats"]:
        cls = s["cls"]
        if cls not in grouped:
            grouped[cls] = {
                "price": s["price"] or 0.0,
                "available": 0,
                "booked": 0,
                "best": 0,
                "seat_ids": [],
            }
        entry = grouped[cls]
        if s["price"] and not entry["price"]:
            entry["price"] = float(s["price"])
        if s["available"]:
            entry["available"] += 1
            if s["best"]:
                entry["best"] += 1
            if include_seat_ids and s["row"] and s["seatNum"]:
                entry["seat_ids"].append(f"{s['row']}-{s['seatNum']}")
        else:
            entry["booked"] += 1

    tiers = [
        SeatTierSummary(
            tier_name=cls,
            price=float(data["price"]),
            available=data["available"],
            booked=data["booked"],
            total=data["available"] + data["booked"],
            best_seats=data["best"],
            available_seats=data["seat_ids"],
        )
        for cls, data in grouped.items()
        if (data["available"] + data["booked"]) > 0
    ]

    return build_seat_availability(
        showtime=showtime,
        tiers=tiers,
        seat_layout_url=seat_layout_url,
        include_seat_ids=include_seat_ids,
    )
