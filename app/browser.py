from __future__ import annotations

import os
from contextlib import asynccontextmanager
from typing import AsyncIterator

from playwright.async_api import Browser, BrowserContext, Page, Playwright, async_playwright

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)


class BrowserManager:
    """Manages a shared Playwright browser instance using local Google Chrome."""

    def __init__(self) -> None:
        self._playwright: Playwright | None = None
        self._browser: Browser | None = None

    async def start(self) -> Browser:
        if self._browser and self._browser.is_connected():
            return self._browser

        self._playwright = await async_playwright().start()
        headless = os.getenv("BROWSER_HEADLESS", "true").lower() not in {"0", "false", "no"}
        launch_args = [
            "--disable-blink-features=AutomationControlled",
            "--no-sandbox",
        ]
        try:
            self._browser = await self._playwright.chromium.launch(
                channel="chrome",
                headless=headless,
                args=launch_args,
            )
        except Exception:
            self._browser = await self._playwright.chromium.launch(
                headless=headless,
                args=launch_args,
            )
        return self._browser

    async def stop(self) -> None:
        if self._browser:
            await self._browser.close()
            self._browser = None
        if self._playwright:
            await self._playwright.stop()
            self._playwright = None

    @asynccontextmanager
    async def new_page(self) -> AsyncIterator[Page]:
        browser = await self.start()
        context: BrowserContext = await browser.new_context(
            viewport={"width": 1440, "height": 900},
            user_agent=DEFAULT_USER_AGENT,
            locale="en-IN",
            timezone_id="Asia/Kolkata",
        )
        page = await context.new_page()
        page.set_default_timeout(20000)
        try:
            yield page
        finally:
            await context.close()
