"""
Diagnostic: does plain `requests` actually get the real T&C content,
or just a JS-rendering shell?

We check for a phrase we KNOW exists on the real page (confirmed via
search snippet) inside the raw HTML `requests` returns, before
trafilatura processes anything. If the phrase is missing from the raw
HTML, the content is being rendered client-side by JavaScript and
`requests` fundamentally cannot see it — trafilatura can't extract
what was never in the response to begin with.

Usage: python diagnose_js_rendering.py
"""

import requests

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0 Safari/537.36"
    )
}

CHECKS = {
    "HDFC Bank": (
        "https://www.hdfc.bank.in/fixed-deposit/regular-fixed-deposits/terms-and-conditions",
        "premature withdrawal",  # phrase confirmed present via search snippet
    ),
    "SBI": (
        "https://sbi.bank.in/web/customer-care/general-terms-and-conditions-of-service/term-deposits-account",
        "premature",
    ),
}

if __name__ == "__main__":
    for bank, (url, known_phrase) in CHECKS.items():
        print(f"\n{'='*60}")
        print(f"{bank}: {url}")
        response = requests.get(url, headers=HEADERS, timeout=20)
        html = response.text

        print(f"Raw HTML length: {len(html)} characters")
        print(f"Status code: {response.status_code}")

        found = known_phrase.lower() in html.lower()
        print(f"Contains '{known_phrase}': {found}")

        if not found:
            print(">>> Likely JS-rendered — requests alone cannot see the real content.")
        else:
            print(">>> Content IS in the raw HTML — trafilatura should be able to extract it. "
                  "If it's still under-extracting, the issue is in trafilatura's parsing, not JS rendering.")