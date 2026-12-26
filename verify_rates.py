"""
Verify FD rate scraping quality by saving the FULL parsed table for each
bank to a local .csv, so you can actually check every row against the
bank's live website — not just a one-row sample.

Usage: python verify_fd_rates.py
Output: verification/fd_rates_<bank>.csv for each bank, plus a summary
printed to console, plus normalized values printed for spot-checking.
"""

import os
import csv
from scraping.scrape_fd_rates import (
    get_driver, scrape_icici, scrape_kotak, scrape_sbi, scrape_pnb,
    scrape_hdfc, normalize_tenure, safe_float
)

OUTPUT_DIR = "verification"
os.makedirs(OUTPUT_DIR, exist_ok=True)

SCRAPERS = {
    "ICICI Bank": scrape_icici,
    "Kotak Mahindra Bank": scrape_kotak,
    "SBI": scrape_sbi,
    "Punjab National Bank": scrape_pnb,
    "HDFC Bank": scrape_hdfc,
}

if __name__ == "__main__":
    # driver = get_driver()

    # print(f"{'Bank':<25}{'Rows':<8}{'Status'}")
    # print("-" * 60)

    # for bank, scraper_fn in SCRAPERS.items():
    #     safe_name = bank.lower().replace(" ", "_")
    #     out_path = os.path.join(OUTPUT_DIR, f"fd_rates_{safe_name}.csv")

    #     try:
    #         raw_rows = scraper_fn(driver)

    #         if not raw_rows:
    #             print(f"{bank:<25}{'0':<8}⚠️  Zero rows — page structure likely changed")
    #             continue

    #         # Write both raw AND normalized values side by side, so you
    #         # can visually check that normalize_tenure() and safe_float()
    #         # are producing sensible output from the raw scraped text.
    #         with open(out_path, "w", newline="", encoding="utf-8") as f:
    #             writer = csv.writer(f)
    #             writer.writerow([
    #                 "raw_tenure", "raw_general_rate", "raw_senior_rate",
    #                 "normalized_min_days", "normalized_max_days",
    #                 "parsed_general_rate", "parsed_senior_rate"
    #             ])
    #             for row in raw_rows:
    #                 min_days, max_days = normalize_tenure(row["tenure_label"])
    #                 gen_rate = safe_float(row["general_rate"], "general_rate")
    #                 sen_rate = safe_float(row["senior_rate"], "senior_rate")
    #                 writer.writerow([
    #                     row["tenure_label"], row["general_rate"], row["senior_rate"],
    #                     min_days, max_days, gen_rate, sen_rate
    #                 ])

    #         print(f"{bank:<25}{len(raw_rows):<8}✅ saved to {out_path}")

    #     except Exception as e:
    #         print(f"{bank:<25}{'--':<8}❌ FAILED: {e}")

    # driver.quit()

    # print(f"\nOpen the CSVs in '{OUTPUT_DIR}/' (or Excel/VS Code) to review.")
    # print("Things to check for each file:")
    # print("  - Do raw_tenure values look complete (not cut off, no junk characters)?")
    # print("  - Do normalized_min_days/max_days look mathematically correct")
    # print("    (e.g. '1 Year' -> 365, '7 days to 45 days' -> 7, 45)?")
    # print("  - Are parsed_general_rate/parsed_senior_rate populated (not blank/None)")
    # print("    for every row? A None here means safe_float() silently rejected it —")
    # print("    check scrape.log for the warning.")
    # print("  - Cross-check a few rows against the bank's live website directly.")
    # print("  - Row count sanity: does it roughly match the number of tenure")
    # print("    brackets you see on the actual page?")

    print(normalize_tenure("211 days to less than 1 year"))   # expect (211, 364)
    print(normalize_tenure("1 Year to less than 2 years"))    # expect (365, 729)
    print(normalize_tenure("185 to < 1 Year"))                # expect (185, 364)
    print(normalize_tenure("90 days <= 6 months"))             # expect (90, 180)  — inclusive, unchanged
    print(normalize_tenure(">2 to 3 Years"))                   # expect (731, 1095)
    print(normalize_tenure("304 Days to >1 Year"))