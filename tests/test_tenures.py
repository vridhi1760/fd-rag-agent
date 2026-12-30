import csv
from pathlib import Path

import pytest

from scraping.scrape_fd_rates import normalize_pnb_tenure, normalize_tenure, safe_float

VERIFICATION = Path(__file__).parent.parent / "verification"


@pytest.mark.parametrize("label, expected", [
    ("7 to 14 Days", (7, 14)),
    ("15 to 45 Days", (15, 45)),
    ("46 to 90 Days", (46, 90)),
    ("91 to 154 Days", (91, 154)),
    ("180 to 270 Days", (180, 270)),
    ("180 to 1 Year", (180, 365)),
    ("304 Days to >1 Year", (304, 364)),
    ("1 Year", (365, 365)),
    (">1 Year to 389 Days", (366, 389)),
    (">2 to 3 Years", (731, 1095)),
    (">5 Years to 10 Years", (1826, 3650)),
])
def test_pnb_labels(label, expected):
    assert normalize_pnb_tenure(label) == expected


@pytest.mark.parametrize("label, expected", [
    ("185 to < 1 Year", (185, 364)),
    ("211 days to less than 1 year", (211, 364)),
    ("90 days <= 6 months", (90, 180)),
    ("2 Years 11 Months (35 months)", (1060, 1060)),
    ("3 years and above but less than 4 years", (1095, 1459)),
    ("5 years and above upto and inclusive of 10 years", (1825, 3650)),
])
def test_other_bank_labels(label, expected):
    assert normalize_tenure(label) == expected


@pytest.mark.parametrize("bank, parse", [
    ("punjab_national_bank", normalize_pnb_tenure),
    ("kotak_mahindra_bank", normalize_tenure),
    ("sbi", normalize_tenure),
])
def test_slabs_cover_7_days_to_10_years_without_gaps(bank, parse):
    with open(VERIFICATION / f"fd_rates_{bank}.csv", newline="", encoding="utf-8") as f:
        slabs = sorted(parse(row["raw_tenure"]) for row in csv.DictReader(f))
    assert slabs[0][0] == 7 and slabs[-1][1] == 3650
    for (_, end), (start, _) in zip(slabs, slabs[1:]):
        assert start == end + 1


def test_rate_with_badge_text():
    assert safe_float("6.5%\nHIGHEST") == 6.5
    assert safe_float("n/a") is None
