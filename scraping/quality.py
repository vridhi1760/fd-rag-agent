"""Checks a bank's scraped rates must pass before they reach the database."""
from collections import Counter

# Every bank here offers FDs from 7 days to 10 years.
MIN_TENURE_DAYS = 7
MAX_TENURE_DAYS = 3650

# Rates outside this range are almost certainly a misread table.
MIN_RATE, MAX_RATE = 1, 12


def covers_all_tenures(rows):
    """True if the slabs cover 7 days to 10 years with no gap or overlap."""
    slabs = sorted((r["tenure_days_min"], r["tenure_days_max"]) for r in rows)
    return (
        bool(slabs)
        and slabs[0][0] == MIN_TENURE_DAYS
        and slabs[-1][1] == MAX_TENURE_DAYS
        and all(start == end + 1 for (_, end), (start, _) in zip(slabs, slabs[1:]))
    )


def find_problems(banks, raw_rows, processed_rows):
    """Return {bank: reason} for each expected bank whose data can't be trusted."""
    raw = Counter(r["bank"] for r in raw_rows)
    problems = {}

    for bank in banks:
        rows = [r for r in processed_rows if r["bank"] == bank]

        if not raw[bank]:
            problems[bank] = "no rows scraped"
        elif len(rows) < raw[bank]:
            problems[bank] = f"{raw[bank] - len(rows)} rows could not be parsed"
        elif not covers_all_tenures(rows):
            problems[bank] = "slabs do not cover 7 days to 10 years exactly once"
        elif any(r["senior_rate"] is None for r in rows):
            problems[bank] = "a senior citizen rate is missing"
        elif any(not MIN_RATE <= r[k] <= MAX_RATE for r in rows for k in ("general_rate", "senior_rate")):
            problems[bank] = f"a rate is outside {MIN_RATE}% to {MAX_RATE}%"
        elif any(r["senior_rate"] < r["general_rate"] for r in rows):
            problems[bank] = "a senior rate is below the general rate"

    return problems
