"""Temporary probe: test multiple WAF-bypass approaches."""
import subprocess

from playwright.sync_api import sync_playwright

URL = "https://travel.state.gov/content/travel/en/legal/visa-law0/visa-bulletin/2027/visa-bulletin-for-december-2026.html"
PDF_URL = "https://travel.state.gov/content/dam/visas/Bulletins/visabulletin_December2026_vF.pdf"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"

# 1. Playwright with wait for Cloudflare challenge
print("=== Playwright (wait 15s for challenge) ===")
try:
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page(user_agent=UA)
        pg.goto(URL, timeout=60000)
        pg.wait_for_timeout(15000)
        title = pg.title()
        tables = pg.eval_on_selector_all("table", "els => els.length")
        print(f"Playwright wait: title={title!r}, tables={tables}")
        b.close()
except Exception as e:
    print(f"Playwright wait: failed: {e}")

# 2. PDF URL via curl
print("=== PDF via curl ===")
r = subprocess.run(
    ["curl", "-s", "-o", "/dev/null", "-w", "%{http_code}",
     "-A", UA, "-L", "--max-time", "40", PDF_URL],
    capture_output=True, text=True,
)
print(f"PDF curl: HTTP {r.stdout}")

# 3. cloudscraper
print("=== cloudscraper ===")
try:
    import cloudscraper
    scraper = cloudscraper.create_scraper(
        browser={"browser": "chrome", "platform": "linux", "mobile": False}
    )
    resp = scraper.get(URL, timeout=40)
    print(f"cloudscraper: HTTP {resp.status_code}, len={len(resp.text)}")
except ImportError:
    print("cloudscraper: not installed")
except Exception as e:
    print(f"cloudscraper: failed: {e}")
