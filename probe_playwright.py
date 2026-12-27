"""Temporary probe: test proxy services for WAF bypass."""
import subprocess

URL = "https://travel.state.gov/content/travel/en/legal/visa-law0/visa-bulletin/2027/visa-bulletin-for-december-2026.html"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"

proxies = {
    "codetabs": f"https://api.codetabs.com/v1/proxy?quest={URL}",
    "corsproxy": f"https://corsproxy.io/?url={URL}",
    "allorigins": f"https://api.allorigins.win/raw?url={URL}",
    "thingproxy": f"https://thingproxy.freeboard.io/fetch/{URL}",
}

for name, proxy_url in proxies.items():
    print(f"=== {name} ===")
    r = subprocess.run(
        ["curl", "-s", "-o", "/tmp/proxy_out.txt", "-w", "%{http_code}",
         "-A", UA, "-L", "--max-time", "30", proxy_url],
        capture_output=True, text=True,
    )
    status = r.stdout.strip()
    size = 0
    try:
        with open("/tmp/proxy_out.txt") as f:
            size = len(f.read())
    except Exception:
        pass
    # Check if content looks like the actual bulletin (not a Cloudflare block)
    has_bulletin = False
    try:
        with open("/tmp/proxy_out.txt") as f:
            content = f.read()
            has_bulletin = "visa-bulletin" in content.lower() or "<table" in content.lower()
    except Exception:
        pass
    print(f"{name}: HTTP {status}, size={size}, has_bulletin={has_bulletin}")
    if has_bulletin:
        print(f"  *** {name} WORKS ***")
