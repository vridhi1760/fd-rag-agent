import requests
from bs4 import BeautifulSoup

URL = "https://www.kotak.bank.in/en/terms-conditions.html"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0 Safari/537.36"
    )
}

response = requests.get(
    URL,
    headers=HEADERS,
    timeout=30
)

response.raise_for_status()

print("HTTP STATUS:", response.status_code)
print("FINAL URL:", response.url)

soup = BeautifulSoup(
    response.text,
    "html.parser"
)

step_details = soup.select_one(".step-details")

if step_details:
    print("\nFOUND .step-details")

    steps = step_details.select(".item")

    print("NUMBER OF STEPS:", len(steps))

    for i, step in enumerate(steps, start=1):

        print()
        print("=" * 60)
        print(f"STEP {i}")
        print("=" * 60)

        heading = step.find("h2")

        if heading:
            print(
                "\nHEADING:"
            )
            print(
                heading.get_text(
                    " ",
                    strip=True
                )
            )

        print("\nCONTENT:")

        paragraphs = step.find_all("p")

        for p in paragraphs:

            text = p.get_text(
                " ",
                strip=True
            )

            if text:
                print(text)

else:
    print("\nDID NOT FIND .step-details")