"""Temporary probe: confirm Playwright can fetch a visa bulletin page."""
from playwright.sync_api import sync_playwright

URL = "https://travel.state.gov/content/travel/en/legal/visa-law0/visa-bulletin/2027/visa-bulletin-for-december-2026.html"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"

with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_page(user_agent=UA)
    pg.goto(URL, timeout=60000)
    title = pg.title()
    tables = pg.eval_on_selector_all("table", "els => els.length")
    print(f"Playwright: success, title={title!r}, tables={tables}")
    b.close()
