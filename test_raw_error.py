import os, sys, httpx
from dotenv import load_dotenv
sys.stdout.reconfigure(encoding="utf-8")
load_dotenv()

r = httpx.post(
    "https://generativelanguage.googleapis.com/v1beta/interactions",
    headers={"x-goog-api-key": os.environ["GEMINI_API_KEY"]},
    json={"model": "gemini-3.6-flash", "input": "Say hi in one word."},
    timeout=60,
)
print("status:", r.status_code)
print("retry-after:", r.headers.get("retry-after"))
print(r.text[:2000])