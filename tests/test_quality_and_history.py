import csv

import pytest

from backend.tools import history
from backend.tools.schemas import RateHistoryArgs
from db import load_history
from scraping.quality import find_problems


def slab(low, high, general=6.0, senior=6.5):
    return {"bank": "X", "tenure_days_min": low, "tenure_days_max": high,
            "general_rate": general, "senior_rate": senior}


GOOD = [slab(7, 364), slab(365, 3650)]


@pytest.mark.parametrize("rows, reason", [
    (GOOD, None),
    ([], "no rows"),
    ([slab(7, 364), slab(366, 3650)], "exactly once"),
    ([slab(7, 365), slab(365, 3650)], "exactly once"),
    ([slab(7, 3650, general=0.5)], "outside"),
    ([slab(7, 3650, senior=5.0)], "below"),
    ([slab(7, 3650, senior=None)], "missing"),
])
def test_quality_checks(rows, reason):
    found = find_problems(["X"], rows, rows).get("X")
    assert found is None if reason is None else reason in found


def test_unparsed_rows_are_a_problem():
    assert "could not be parsed" in find_problems(["X"], GOOD + GOOD[:1], GOOD)["X"]


def write_backup(path, scraped_at, rate, broken=False):
    """An old-style backup whose stored day ranges are wrong."""
    labels = ["7 days to less than 1 year", "1 Year to 10 years"]
    with open(path, "w", newline="", encoding="utf-8") as f:
        out = csv.writer(f)
        out.writerow(["bank", "tenure_label", "tenure_days_min", "tenure_days_max",
                      "general_rate", "senior_rate", "scraped_at"])
        for label in labels[: 1 if broken else 2]:
            out.writerow(["SBI", label, 7, 7, rate, rate + 0.5, scraped_at])


def test_backups_load_once_and_answer_history_questions(db, monkeypatch, tmp_path):
    write_backup(tmp_path / "fd_rates_1.csv", "2026-08-25T00:00:00+00:00", 6.25)
    write_backup(tmp_path / "fd_rates_2.csv", "2026-08-30T00:00:00+00:00", 6.25)
    write_backup(tmp_path / "fd_rates_3.csv", "2026-12-31T00:00:00+00:00", 6.5)
    write_backup(tmp_path / "fd_rates_4.csv", "2026-12-31T09:00:00+00:00", 9, broken=True)
    monkeypatch.setattr(load_history, "get_supabase", lambda: db)
    monkeypatch.setattr(history, "get_supabase", lambda: db)

    load_history.load(tmp_path)
    load_history.load(tmp_path)
    assert len(db.tables["fd_rates_history"]) == 6

    result = history.rate_history(RateHistoryArgs(bank="SBI", tenure_days=400))
    assert result["changes"] == [
        {"first_seen": "2026-08-25", "rate": 6.25},
        {"first_seen": "2026-12-31", "rate": 6.5},
    ]
    assert not history.rate_history(RateHistoryArgs(bank="HDFC", tenure_days=400))["found"]
