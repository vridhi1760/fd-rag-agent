"""
Quick manual test — just fetch and clean T&C pages, print a preview.
Skips chunking, embeddings, and Supabase entirely.

Usage: python test_tc_fetch.py
"""

from scraping.scrape_terms_and_conditions import fetch_page_text, fetch_pdf_text, TC_SOURCES

if __name__ == "__main__":
    for bank, (url, source_type) in TC_SOURCES.items():
        print(f"\n{'='*50}")
        print(f"Testing: {bank}")
        print(f"URL: {url}")
        print('='*50)
        try:
            text = fetch_pdf_text(url) if source_type == "pdf" else fetch_page_text(url)
            print(f"✅ Fetched {len(text)} characters")
            print("Preview (first 300 chars):")
            print(text[:300])
        except Exception as e:
            print(f"❌ FAILED: {e}")