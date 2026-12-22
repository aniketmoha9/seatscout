from __future__ import annotations

import re
from typing import Optional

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

BMS_BASE = "https://in.bookmyshow.com"


async def _dismiss_city_modal(page: Page, city_name: str) -> None:
    """Close or satisfy the BookMyShow city selection modal if open."""
    close_btn = page.locator("#bottomSheet-model-close, [data-testid='modalClose']").first
    city_input = page.get_by_placeholder("Search for your city")
    try:
        if await city_input.is_visible(timeout=2000):
            pop = page.locator("ul li").filter(
                has_text=re.compile(rf"^{re.escape(city_name)}$", re.I)
            ).first
            if await pop.is_visible(timeout=800):
                await pop.click()
                await page.wait_for_timeout(500)
    except Exception:
        pass

    try:
        if await close_btn.is_visible(timeout=600):
            await close_btn.click(force=True)
            await page.wait_for_timeout(300)
    except Exception:
        pass


async def _find_movie_on_bms(
    page: Page, movie_query: str, city_slug: str, city_display: str
) -> tuple[str, str, str]:
    """Open BookMyShow city movies page and resolve canonical (title, movie_slug, event_code)."""
    explore_url = f"{BMS_BASE}/explore/movies-{city_slug}"
    await page.goto(explore_url, wait_until="domcontentloaded")
    await ensure_no_challenge(page, "BookMyShow")
    await _dismiss_city_modal(page, city_display)

    # Query BookMyShow's in-origin dynamic search API from the browser context
    try:
        api_hits = await page.evaluate(
            """async (q) => {
                const url = `/api/v1/search/dynamic?q=${encodeURIComponent(q)}&instant=true&firstLoad=false`;
                const r = await fetch(url);
                if (!r.ok) return [];
                const j = await r.json();
                const cards = j?.data?.widgets?.['search-vi-v2-results']?.data?.cards?.data || [];
                return cards.map(c => {
                    const d = c?.data || {};
                    const analytics = d?.cta?.analytics || {};
                    const meta = analytics?.metadata || {};
                    return {
                        title: d['result-title'] || analytics.title || '',
                        url: d?.cta?.url || '',
                        identifier: d.identifier || analytics.entity_code || '',
                        product: analytics.product || analytics.type || '',
                        status: meta.content_status || '',
                    };
                });
            }""",
            movie_query,
        )

        best_api = None
        best_api_score = -1.0
        for hit in api_hits:
            if hit.get("product") and hit["product"] != "movies":
                continue
            m = re.search(r"/movies/(?:[^/]+/)?([^/]+)/(ET\d+)", hit.get("url") or "")
            if not m:
                continue
            title = (hit.get("title") or m.group(1).replace("-", " ")).strip()
            sc = score_movie_match(movie_query, title)
            if hit.get("status") == "bookable":
                sc += 0.05
            if sc > best_api_score:
                best_api_score = sc
                best_api = (title, m.group(1), m.group(2))
        if best_api and best_api_score >= 0.45:
            return best_api
    except Exception:
        pass

    # Fallback: match movie cards already rendered on the city movies page
    await page.locator('a[href*="/movies/"][href*="/ET"]').first.wait_for(
        state="attached", timeout=8000
    )
    card_links = await page.evaluate(
        """() => {
            const anchors = Array.from(document.querySelectorAll('a[href*="/movies/"]'));
            return anchors.map(a => ({
                href: a.getAttribute('href') || '',
                text: (a.innerText || '').trim(),
            })).filter(x => /\\/movies\\/(?:[^/]+\\/)?[^/]+\\/ET\\d+/.test(x.href));
        }"""
    )
    best_card = None
    best_card_score = -1.0
    for item in card_links:
        m = re.search(r"/movies/(?:[^/]+/)?([^/]+)/(ET\d+)", item["href"])
        if not m:
            continue
        title_line = item["text"].splitlines()[0].strip() if item["text"] else m.group(1).replace("-", " ")
        sc = score_movie_match(movie_query, title_line)
        if sc > best_card_score:
            best_card_score = sc
            best_card = (title_line, m.group(1), m.group(2))
    if best_card and best_card_score >= 0.45:
        return best_card

    raise ValueError(f"No BookMyShow movie results found for '{movie_query}' in {city_display}.")


async def _collect_bms_showtimes_from_page(
    page: Page,
    movie_title: str,
    city_name: str,
    date_str: str,
    buytickets_url: str,
    language_label: Optional[str],
    format_label: Optional[str],
) -> list[ShowtimeItem]:
    """Scroll virtualized ReactVirtualized__Grid and extract all venue showtimes."""
    grid = page.locator("div.ReactVirtualized__Grid").first
    try:
        await grid.wait_for(state="visible", timeout=12000)
    except Exception:
        return []

    seen: dict[str, ShowtimeItem] = {}

    async def extract_visible() -> None:
        rows = await page.evaluate(
            """() => {
                const container = document.querySelector('.ReactVirtualized__Grid__innerScrollContainer');
                if (!container) return [];
                const rowEls = Array.from(container.children);
                const extracted = [];
                for (const row of rowEls) {
                    const cinemaLink = row.querySelector('a[href*="/cinemas/"]');
                    let venueName = cinemaLink ? (cinemaLink.getAttribute('alt') || '').trim() : '';
                    let venueHref = cinemaLink ? cinemaLink.getAttribute('href') : null;
                    let venueCode = null;
                    if (venueHref) {
                        const m = venueHref.match(/\\/buytickets\\/([^/]+)\\//);
                        if (m) venueCode = m[1];
                    }
                    if (!venueName) {
                        const spans = Array.from(row.querySelectorAll('span, a'));
                        for (const sp of spans) {
                            const t = (sp.innerText || '').trim();
                            if (t && !t.includes('Cancellation') && !t.includes('Non-cancellable') && t.length > 3) {
                                venueName = t;
                                break;
                            }
                        }
                    }
                    if (!venueName) continue;

                    const rowText = (row.innerText || '').toLowerCase();
                    let cancellable = null;
                    if (rowText.includes('cancellation available')) cancellable = true;
                    else if (rowText.includes('non-cancellable')) cancellable = false;

                    const buttons = Array.from(row.querySelectorAll('div[role="button"]'));
                    const shows = [];
                    for (const btn of buttons) {
                        const aria = (btn.getAttribute('aria-label') || '').trim();
                        const text = (btn.innerText || '').trim();
                        const lines = text.split(/\\n+/).map(s => s.trim()).filter(Boolean);
                        const timeLine = lines.find(l => /\\d{1,2}:\\d{2}\\s*(AM|PM)/i.test(l)) || '';
                        if (!timeLine) continue;
                        const screenParts = lines.filter(l => l !== timeLine);
                        const screenInfo = screenParts.join(' | ') || (aria.includes(',') ? aria.split(',').slice(1).join(',').trim() : null);

                        let fmtHeader = null;
                        let cur = btn.parentElement;
                        while (cur && cur !== row) {
                            const prev = cur.previousElementSibling;
                            if (prev && prev.innerText) {
                                const pt = prev.innerText.trim();
                                if (pt.length > 0 && pt.length < 48 && !/\\d{1,2}:\\d{2}/.test(pt)) {
                                    fmtHeader = pt;
                                    break;
                                }
                            }
                            cur = cur.parentElement;
                        }

                        const styleColor = getComputedStyle(btn).color || '';
                        const timeEl = btn.querySelector('div');
                        const innerColor = timeEl ? getComputedStyle(timeEl).color : styleColor;
                        const colorStr = innerColor || styleColor;
                        let status = 'available';
                        const rgb = colorStr.match(/\\d+/g);
                        if (rgb && rgb.length >= 3) {
                            const [r, g, b] = rgb.map(Number);
                            if (r > 180 && g < 175 && b < 100) status = 'filling_fast';
                            else if (r > 170 && g < 100) status = 'almost_full';
                        }
                        shows.push({
                            time: timeLine,
                            screenInfo: screenInfo || null,
                            fmtHeader,
                            status,
                        });
                    }
                    extracted.push({ venueName, venueCode, venueHref, cancellable, shows });
                }
                return extracted;
            }"""
        )

        for r in rows:
            for sh in r["shows"]:
                derived_fmt = format_label
                if sh.get("fmtHeader"):
                    hdr = sh["fmtHeader"].strip()
                    if language_label and hdr.lower().startswith(language_label.lower()):
                        hdr = hdr[len(language_label):].strip(" -|")
                    derived_fmt = hdr or derived_fmt

                sid = make_showtime_id(
                    "bookmyshow",
                    city_name,
                    date_str,
                    r["venueName"],
                    sh["time"],
                    language_label,
                    derived_fmt or sh["screenInfo"],
                )
                if sid not in seen:
                    seen[sid] = ShowtimeItem(
                        id=sid,
                        platform="bookmyshow",
                        movie_title=movie_title,
                        city=city_name,
                        date=date_str,
                        venue_name=r["venueName"],
                        venue_code=r["venueCode"],
                        venue_url=(
                            f"{BMS_BASE}{r['venueHref']}"
                            if r["venueHref"] and r["venueHref"].startswith("/")
                            else r["venueHref"]
                        ),
                        showtime=sh["time"],
                        minutes_from_midnight=parse_time_to_minutes(sh["time"]),
                        language=language_label,
                        format=derived_fmt,
                        screen_info=sh["screenInfo"],
                        status=sh["status"],
                        cancellable=r["cancellable"],
                        buytickets_url=buytickets_url,
                    )

    await extract_visible()

    pos = 0
    step = 420
    while True:
        scroll_height = await page.evaluate(
            """() => {
                const g = document.querySelector('.ReactVirtualized__Grid');
                return g ? g.scrollHeight : document.body.scrollHeight;
            }"""
        )
        max_pos = min(max(scroll_height, 1000), 60000)
        if pos >= max_pos:
            break
        pos += step
        await page.evaluate(
            """(y) => {
                const g = document.querySelector('.ReactVirtualized__Grid');
                if (g && g.scrollHeight > g.clientHeight + 20) {
                    g.scrollTop = y;
                } else {
                    window.scrollTo(0, y);
                }
            }""",
            pos,
        )
        await page.wait_for_timeout(160)
        await extract_visible()

    # Reset scroll to top
    await page.evaluate(
        """() => {
            const g = document.querySelector('.ReactVirtualized__Grid');
            if (g) g.scrollTop = 0;
            window.scrollTo(0, 0);
        }"""
    )

    return sorted(
        seen.values(),
        key=lambda x: (x.minutes_from_midnight or 9999, x.venue_name),
    )


async def _discover_bms_languages(
    page: Page, movie_url: str, city_display: str
) -> list[str]:
    """Click 'Book tickets' on the movie page to discover all available languages."""
    await page.goto(movie_url, wait_until="load")
    await ensure_no_challenge(page, "BookMyShow")
    await _dismiss_city_modal(page, city_display)

    try:
        bt = page.get_by_role("button", name=re.compile(r"Book tickets", re.I)).first
        await bt.wait_for(state="visible", timeout=8000)
        for _ in range(2):
            await bt.click()
            try:
                await page.wait_for_function(
                    """() => window.location.pathname.includes('/buytickets/') ||
                             (document.body.innerText || '').includes('Select language')""",
                    timeout=3500,
                )
                break
            except Exception:
                await page.wait_for_timeout(400)
    except Exception:
        return []

    if "/buytickets/" in page.url:
        return []

    langs = await page.evaluate(
        """() => {
            const text = document.body.innerText || '';
            const idx = text.indexOf('Select language');
            if (idx < 0) return [];
            const chunk = text.slice(idx, idx + 1500);
            const lines = chunk.split(/\\n+/).map(s => s.trim()).filter(Boolean);
            const known = new Set([
                'ENGLISH', 'HINDI', 'TAMIL', 'TELUGU', 'KANNADA',
                'MALAYALAM', 'MARATHI', 'BENGALI', 'GUJARATI', 'PUNJABI', 'ODIA'
            ]);
            const found = [];
            for (const ln of lines) {
                const up = ln.toUpperCase();
                if (known.has(up)) {
                    const titled = up.charAt(0) + up.slice(1).toLowerCase();
                    if (!found.includes(titled)) found.push(titled);
                }
            }
            return found;
        }"""
    )
    return langs


async def search_bookmyshow_showtimes(
    page: Page, movie_query: str, city_input: str, date_str: str
) -> tuple[str, list[ShowtimeItem]]:
    """Search BookMyShow for a movie in a city on YYYY-MM-DD and return showtimes."""
    city = resolve_city(city_input)
    yyyymmdd = date_str.replace("-", "")
    movie_title, movie_slug, event_code = await _find_movie_on_bms(
        page, movie_query, city.bookmyshow_slug, city.display_name
    )

    movie_url = f"{BMS_BASE}/movies/{city.bookmyshow_slug}/{movie_slug}/{event_code}"
    languages = await _discover_bms_languages(page, movie_url, city.display_name)

    all_items: list[ShowtimeItem] = []
    seen_ids: set[str] = set()

    if languages:
        # Query all formats per language using etCodes=*
        for lang in languages[:6]:
            lang_url = (
                f"{BMS_BASE}/movies/{city.bookmyshow_slug}/{movie_slug}/buytickets/"
                f"{event_code}/{yyyymmdd}?etCodes=*&language={lang.lower()}&refEventCode={event_code}"
            )
            await page.goto(lang_url, wait_until="domcontentloaded")
            await ensure_no_challenge(page, "BookMyShow")
            await _dismiss_city_modal(page, city.display_name)

            if f"/{yyyymmdd}" not in page.url:
                continue

            items = await _collect_bms_showtimes_from_page(
                page=page,
                movie_title=movie_title,
                city_name=city.display_name,
                date_str=date_str,
                buytickets_url=page.url,
                language_label=lang,
                format_label=None,
            )
            for it in items:
                if it.id not in seen_ids:
                    seen_ids.add(it.id)
                    all_items.append(it)
    else:
        buytickets_url = (
            f"{BMS_BASE}/movies/{city.bookmyshow_slug}/{movie_slug}/buytickets/{event_code}/{yyyymmdd}"
        )
        await page.goto(buytickets_url, wait_until="domcontentloaded")
        await ensure_no_challenge(page, "BookMyShow")
        await _dismiss_city_modal(page, city.display_name)

        if f"/{yyyymmdd}" not in page.url:
            return movie_title, []

        language_label: Optional[str] = None
        format_label: Optional[str] = None
        try:
            lang_fmt = await page.evaluate(
                """() => {
                    const btns = Array.from(document.querySelectorAll('button, div[role="button"]'));
                    for (const b of btns) {
                        const t = (b.innerText || '').trim();
                        if (/^[A-Za-z]+\\s*-\\s*(2D|3D|IMAX|4DX|ICE|MX4D|SCREENX)/i.test(t)) {
                            return t;
                        }
                    }
                    return null;
                }"""
            )
            if lang_fmt and "-" in lang_fmt:
                parts = [p.strip() for p in lang_fmt.split("-", 1)]
                language_label, format_label = parts[0], parts[1]
        except Exception:
            pass

        all_items = await _collect_bms_showtimes_from_page(
            page=page,
            movie_title=movie_title,
            city_name=city.display_name,
            date_str=date_str,
            buytickets_url=page.url,
            language_label=language_label,
            format_label=format_label,
        )

    all_items.sort(key=lambda x: (x.minutes_from_midnight or 9999, x.venue_name))
    return movie_title, all_items


async def _navigate_to_bms_seat_layout(page: Page, showtime: ShowtimeItem) -> str:
    """Open seat layout directly if URL is cached, else click the showtime on buytickets."""
    if showtime.seat_layout_url:
        await page.goto(showtime.seat_layout_url, wait_until="domcontentloaded")
        await ensure_no_challenge(page, "BookMyShow")
        return page.url

    # Prime movie session context so future dates on buytickets do not redirect to today
    m_bt = re.search(r"^(https?://[^/]+/movies/[^/]+/[^/]+)/buytickets/(ET\d+)/(\d{8})", showtime.buytickets_url)
    if m_bt:
        await page.goto(f"{m_bt.group(1)}/{m_bt.group(2)}", wait_until="domcontentloaded")
        await ensure_no_challenge(page, "BookMyShow")

    await page.goto(showtime.buytickets_url, wait_until="domcontentloaded")
    await ensure_no_challenge(page, "BookMyShow")
    await _dismiss_city_modal(page, showtime.city)

    grid = page.locator("div.ReactVirtualized__Grid").first
    await grid.wait_for(state="visible", timeout=12000)

    target_time = showtime.showtime.strip().lower()
    target_venue = showtime.venue_name.strip().lower()
    target_code = (showtime.venue_code or "").strip().lower()
    target_screen = (showtime.screen_info or "").strip().lower()
    target_format = (showtime.format or "").strip().lower()

    clicked = False
    pos = 0
    while True:
        scroll_height = await page.evaluate(
            """() => {
                const g = document.querySelector('.ReactVirtualized__Grid');
                return g ? g.scrollHeight : document.body.scrollHeight;
            }"""
        )
        max_pos = min(max(scroll_height, 1200), 60000)
        clicked = await page.evaluate(
            """({ targetTime, targetVenue, targetCode, targetScreen }) => {
                const container = document.querySelector('.ReactVirtualized__Grid__innerScrollContainer');
                if (!container) return false;
                for (const row of Array.from(container.children)) {
                    const link = row.querySelector('a[href*="/cinemas/"]');
                    const href = link ? (link.getAttribute('href') || '').toLowerCase() : '';
                    const alt = link ? (link.getAttribute('alt') || '').trim().toLowerCase() : '';
                    const text = (row.innerText || '').toLowerCase();
                    const venueMatch =
                        (targetCode && href.includes('/buytickets/' + targetCode + '/')) ||
                        (alt && alt === targetVenue) ||
                        text.includes(targetVenue);
                    if (!venueMatch) continue;

                    const btns = Array.from(row.querySelectorAll('div[role="button"]'));
                    for (const btn of btns) {
                        const bt = (btn.innerText || '').toLowerCase();
                        if (!bt.includes(targetTime)) continue;
                        if (targetScreen && !bt.includes(targetScreen.split('|')[0].trim())) {
                            const sameTimeCount = btns.filter(b => (b.innerText || '').toLowerCase().includes(targetTime)).length;
                            if (sameTimeCount > 1) continue;
                        }
                        btn.click();
                        return true;
                    }
                }
                return false;
            }""",
            {
                "targetTime": target_time,
                "targetVenue": target_venue,
                "targetCode": target_code,
                "targetScreen": target_screen,
            },
        )
        if clicked or pos >= max_pos:
            break
        pos += 420
        await page.evaluate(
            """(y) => {
                const g = document.querySelector('.ReactVirtualized__Grid');
                if (g && g.scrollHeight > g.clientHeight + 20) g.scrollTop = y;
                else window.scrollTo(0, y);
            }""",
            pos,
        )
        await page.wait_for_timeout(150)

    if not clicked:
        raise ValueError(
            f"Could not locate showtime {showtime.showtime} at '{showtime.venue_name}' on BookMyShow."
        )

    # Dismiss any Terms / Content Advisory / "How many seats?" prompt
    for label_pat in (r"^Accept$", r"^Continue$", r"^Okay$"):
        try:
            btn = page.get_by_text(re.compile(label_pat, re.I)).last
            if await btn.is_visible(timeout=1200):
                await btn.click()
                await page.wait_for_timeout(300)
        except Exception:
            pass

    try:
        await page.wait_for_url(re.compile(r"/seat-layout/"), timeout=15000)
    except Exception as exc:
        raise ValueError(
            f"Showtime {showtime.showtime} at '{showtime.venue_name}' did not open a seat layout "
            "(it may have already started or been cut off for online booking)."
        ) from exc
    await ensure_no_challenge(page, "BookMyShow")
    return page.url


async def fetch_bookmyshow_seats(
    page: Page, showtime: ShowtimeItem, include_seat_ids: bool = False
) -> SeatAvailabilityItem:
    """Fetch real-time per-tier seat counts & prices from BookMyShow seat-layout."""
    seat_layout_url = await _navigate_to_bms_seat_layout(page, showtime)

    # Dismiss "How many seats?" prompt if it overlays the screen
    try:
        select_seats_el = page.get_by_text("Select Seats", exact=False).last
        await select_seats_el.wait_for(state="visible", timeout=8000)
        await select_seats_el.click()
        await page.wait_for_timeout(300)
    except Exception:
        pass

    # Open the semantic Accessibility Seat Selection modal
    acc_btn = page.get_by_role("button", name=re.compile(r"accessibility", re.I))
    await acc_btn.wait_for(state="visible", timeout=12000)
    await acc_btn.click()

    cat_select = page.get_by_role("combobox", name=re.compile(r"Select seat category", re.I))
    row_select = page.get_by_role("combobox", name=re.compile(r"Select row", re.I))
    await cat_select.wait_for(state="visible", timeout=8000)

    cat_options = await cat_select.evaluate(
        """(sel) => Array.from(sel.options).map(o => ({
            value: o.value,
            text: (o.textContent || '').trim()
        })).filter(o => o.value && !o.text.toLowerCase().includes('select'))"""
    )

    tiers: list[SeatTierSummary] = []

    for cat in cat_options:
        # Format: "MAJESTIC - ₹ 450.00"
        parts = [p.strip() for p in cat["text"].split("-", 1)]
        tier_name = parts[0]
        price = parse_price(parts[1]) if len(parts) > 1 else 0.0
        if price is None:
            price = 0.0

        await cat_select.select_option(cat["value"])
        await page.wait_for_timeout(120)

        row_options = await row_select.evaluate(
            """(sel) => Array.from(sel.options).map(o => ({
                value: o.value,
                text: (o.textContent || '').trim()
            })).filter(o => o.value && !o.text.toLowerCase().includes('select'))"""
        )

        available_count = 0
        booked_count = 0
        best_count = 0
        available_seat_ids: list[str] = []

        for r_opt in row_options:
            await row_select.select_option(r_opt["value"])
            await page.wait_for_timeout(80)

            row_label_m = re.search(r"Row\s+([A-Za-z0-9]+)$", r_opt["text"], re.I)
            row_label = row_label_m.group(1) if row_label_m else r_opt["text"]

            seats = await page.evaluate(
                """() => {
                    const grid = document.querySelector('[role="dialog"] [role="grid"], [role="grid"]');
                    if (!grid) return [];
                    const trs = Array.from(grid.querySelectorAll('tr[role="row"], tbody tr'));
                    const out = [];
                    for (const tr of trs) {
                        const tds = tr.querySelectorAll('td');
                        if (tds.length < 2) continue;
                        const num = (tds[0].innerText || '').trim();
                        const status = (tds[1].innerText || '').trim();
                        if (!num || !status) continue;
                        out.push({ num, status });
                    }
                    return out;
                }"""
            )

            for s in seats:
                st = s["status"].lower()
                if "available" in st:
                    available_count += 1
                    if "best" in st:
                        best_count += 1
                    if include_seat_ids:
                        available_seat_ids.append(f"{row_label}-{s['num']}")
                elif "booked" in st or "sold" in st or "unavailable" in st:
                    booked_count += 1

        tiers.append(
            SeatTierSummary(
                tier_name=tier_name,
                price=price,
                available=available_count,
                booked=booked_count,
                total=available_count + booked_count,
                best_seats=best_count,
                available_seats=available_seat_ids,
            )
        )

    return build_seat_availability(
        showtime=showtime,
        tiers=tiers,
        seat_layout_url=seat_layout_url,
        include_seat_ids=include_seat_ids,
    )
