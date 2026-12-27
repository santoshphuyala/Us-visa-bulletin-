"""Temporary probe: test curl-impersonate and stealth Playwright for WAF bypass."""
import subprocess

from playwright.sync_api import sync_playwright

URL = "https://travel.state.gov/content/travel/en/legal/visa-law0/visa-bulletin/2027/visa-bulletin-for-december-2026.html"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"

# 1. curl-impersonate
print("=== curl-impersonate ===")
try:
    r = subprocess.run(
        ["curl-impersonate-chrome", "-s", "-o", "/dev/null", "-w", "%{http_code}",
         "-A", UA, "-L", "--max-time", "40", URL],
        capture_output=True, text=True,
    )
    print(f"curl-impersonate: HTTP {r.stdout}")
    if r.returncode != 0:
        print(f"  stderr: {r.stderr[:200]}")
except FileNotFoundError:
    print("curl-impersonate: not installed")

# 2. Stealth Playwright with xvfb + longer wait
print("=== Playwright stealth (xvfb, 30s wait) ===")
try:
    with sync_playwright() as p:
        b = p.chromium.launch(
            headless=False,
            args=[
                "--no-sandbox",
                "--disable-blink-features=AutomationControlled",
                "--disable-dev-shm-usage",
            ],
        )
        ctx = b.new_context(
            user_agent=UA,
            viewport={"width": 1920, "height": 1080},
        )
        # Remove webdriver flag
        ctx.add_init_script(
            "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"
        )
        pg = ctx.new_page()
        pg.goto(URL, timeout=60000)
        pg.wait_for_timeout(30000)
        title = pg.title()
        tables = pg.eval_on_selector_all("table", "els => els.length")
        print(f"Playwright stealth: title={title!r}, tables={tables}")
        b.close()
except Exception as e:
    print(f"Playwright stealth: failed: {e}")
