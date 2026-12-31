"""
Load past scrapes from CSV files into fd_rates_history. Safe to repeat.

    python -m db.load_history backups

Tenure labels are parsed again, because older backups were written by
versions of the scraper that got some day ranges wrong. Only complete
snapshots of a bank are loaded.
"""
import csv
import sys
from collections import defaultdict
from pathlib import Path

from db.client import get_supabase
from scraping.quality import find_problems
from scraping.scrape_fd_rates import normalize_pnb_tenure, normalize_tenure, safe_float


def read_snapshots(folder):
    """Return {(bank, scraped_at): rows} for the complete snapshots."""
    snapshots, skipped = {}, []

    for path in sorted(Path(folder).glob("fd_rates_*.csv")):
        groups = defaultdict(list)
        with open(path, newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                if "tax saver" not in row["tenure_label"].lower():
                    groups[row["bank"], row["scraped_at"]].append(row)

        for (bank, scraped_at), raw in groups.items():
            parse = normalize_pnb_tenure if bank == "Punjab National Bank" else normalize_tenure
            rows = []
            for r in raw:
                low, high = parse(r["tenure_label"])
                general, senior = safe_float(r["general_rate"]), safe_float(r["senior_rate"])
                if None not in (low, high, general, senior):
                    rows.append({
                        "bank": bank, "tenure_label": r["tenure_label"],
                        "tenure_days_min": low, "tenure_days_max": high,
                        "general_rate": general, "senior_rate": senior, "scraped_at": scraped_at,
                    })
            problem = find_problems([bank], raw, rows).get(bank)
            if problem:
                skipped.append(f"{path.name}, {bank}: {problem}")
            else:
                snapshots[bank, scraped_at] = rows

    return snapshots, skipped


def load(folder):
    snapshots, skipped = read_snapshots(folder)
    supabase = get_supabase()
    bank_ids = {b["name"]: b["id"] for b in supabase.table("banks").select("id, name").execute().data}

    for (bank, scraped_at), rows in snapshots.items():
        supabase.table("fd_rates_history").upsert(
            [{**{k: v for k, v in r.items() if k != "bank"}, "bank_id": bank_ids[bank]} for r in rows],
            on_conflict="bank_id,tenure_label,scraped_at",
        ).execute()
        print(f"loaded  {bank}, {scraped_at}: {len(rows)} slabs")

    for reason in skipped:
        print(f"skipped {reason}")
    print(f"{len(snapshots)} snapshots loaded, {len(skipped)} skipped")


if __name__ == "__main__":
    load(sys.argv[1] if len(sys.argv) > 1 else "backups")
