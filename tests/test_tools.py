import pytest
from pydantic import ValidationError

from backend.tools import compare, lookup
from backend.tools.calculate import calculate_maturity
from backend.tools.schemas import CalculateMaturityArgs, CompareBanksArgs, LookupRatesArgs


@pytest.fixture(autouse=True)
def use_fake_db(db, monkeypatch):
    monkeypatch.setattr(lookup, "get_supabase", lambda: db)
    monkeypatch.setattr(compare, "get_supabase", lambda: db)


def test_lookup_general_and_senior():
    args = dict(bank="SBI", tenure_days=365)
    assert lookup.lookup_rates(LookupRatesArgs(**args))["rate"] == 6.25
    assert lookup.lookup_rates(LookupRatesArgs(**args, is_senior_citizen=True))["rate"] == 6.75


def test_lookup_reports_missing_bank_and_tenure():
    assert not lookup.lookup_rates(LookupRatesArgs(bank="Nope", tenure_days=365))["found"]
    assert not lookup.lookup_rates(LookupRatesArgs(bank="SBI", tenure_days=5000))["found"]


def test_compare_is_sorted_and_covers_all_banks():
    rows = compare.compare_banks(CompareBanksArgs(tenure_days=730))["results"]
    assert len(rows) == 5
    assert rows[0] == {"bank": "Kotak Mahindra Bank", "tenure_label": "2 years- less than 3 years", "rate": 6.8, "rates_as_of": "2026-08-30"}
    assert [r["rate"] for r in rows] == sorted((r["rate"] for r in rows), reverse=True)


def test_minimum_rate_applies_to_senior_rate():
    args = dict(tenure_days=365, min_general_rate=6.8)
    assert not compare.compare_banks(CompareBanksArgs(**args))["found"]
    senior = compare.compare_banks(CompareBanksArgs(**args, is_senior_citizen=True))
    assert [r["bank"] for r in senior["results"]] == ["Kotak Mahindra Bank"]


def test_maturity_quarterly_compounding():
    result = calculate_maturity(CalculateMaturityArgs(principal=200000, annual_rate=7.1, tenure_days=1095))
    assert result["maturity_value"] == pytest.approx(200000 * 1.01775 ** 12, abs=0.01)


def test_bad_arguments_are_rejected():
    with pytest.raises(ValidationError):
        CalculateMaturityArgs(principal=-1, annual_rate=7, tenure_days=365)
