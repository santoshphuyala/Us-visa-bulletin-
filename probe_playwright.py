"""Temporary probe: try seleniumbase UC to bypass Cloudflare WAF."""
import subprocess

URL = "https://travel.state.gov/content/travel/en/legal/visa-law0/visa-bulletin/2027/visa-bulletin-for-december-2026.html"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"

print("=== seleniumbase UC ===")
try:
    from seleniumbase import Driver
    d = Driver(browser="chrome", headless=True, uc=True)
    d.open(URL)
    d.wait_for_element("table", timeout=30)
    title = d.get_title()
    tables = len(d.find_elements("css selector", "table"))
    print(f"seleniumbase UC: title={title!r}, tables={tables}")
    d.quit()
except Exception as e:
    print(f"seleniumbase UC: failed: {e}")
