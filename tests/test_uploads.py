import pytest

from scraping import scrape_fd_rates as rates
from scraping import scrape_terms_and_conditions as tc

NOW = "2026-12-31T00:00:00+00:00"
ICICI, PNB = 2, 5


@pytest.fixture
def upload(db, monkeypatch):
    monkeypatch.setattr(rates, "create_client", lambda *_: db)
    return rates.upload_to_supabase


def scraped(db, bank_id, bank, drop=()):
    return [
        {**{k: v for k, v in r.items() if k not in ("id", "bank_id")}, "bank": bank, "scraped_at": NOW}
        for r in db.tables["fd_rates"]
        if r["bank_id"] == bank_id and r["tenure_label"] not in drop
    ]


def labels(db, bank_id):
    return {r["tenure_label"] for r in db.tables["fd_rates"] if r["bank_id"] == bank_id}


def test_stale_slab_is_removed_and_other_banks_untouched(db, upload):
    pnb = labels(db, PNB)
    upload(scraped(db, ICICI, "ICICI Bank", drop=["5Y (Tax Saver FD)"]))
    assert "5Y (Tax Saver FD)" not in labels(db, ICICI)
    assert len(labels(db, ICICI)) == 9
    assert labels(db, PNB) == pnb


def test_bank_merging_its_slabs_removes_the_old_ones(db, upload):
    """PNB's labels from the 31 December 2026 run: 23 slabs became 19."""
    new = [
        "7 to 14 Days", "15 to 45 Days", "46 to 90 Days", "91 to 179 Days",
        "180 to 270 Days", "271 Days to 302 Days", "303 Days",
        "304 Days to <1 Year", "1 Year", ">1 Year to 443 Days", "444 Days",
        "445 Days to 679 Days", "680 Days", "681 Days to 2 years",
        ">2 to 3 Years", ">3 Years to 1203 Days", "1204 Days",
        "1205 Days to 5 Years", ">5 Years to 10 Years",
    ]
    upload(rates.process_rows([
        {"bank": "Punjab National Bank", "tenure_label": label, "general_rate": "6.00",
         "senior_rate": "6.50", "tenure_normalizer": "pnb"}
        for label in new
    ]))
    assert labels(db, PNB) == set(new)


def run_main(db, monkeypatch, raw_rows):
    monkeypatch.setattr(rates, "create_client", lambda *_: db)
    monkeypatch.setattr(rates, "run_all_scrapers", lambda: raw_rows)
    monkeypatch.setattr(rates, "save_local_backup", lambda rows: None)
    return rates.main()


def raw_from(db, bank_ids):
    names = {b["id"]: b["name"] for b in db.tables["banks"]}
    return [
        {"bank": names[r["bank_id"]], "tenure_label": r["tenure_label"],
         "general_rate": str(r["general_rate"]), "senior_rate": str(r["senior_rate"]),
         **({"tenure_normalizer": "pnb"} if r["bank_id"] == PNB else {})}
        for r in db.tables["fd_rates"]
        if r["bank_id"] in bank_ids and "Tax Saver" not in r["tenure_label"]
    ]


def test_clean_run_succeeds_and_records_history(db, monkeypatch):
    raw = raw_from(db, {1, 2, 3, 4, 5})
    assert run_main(db, monkeypatch, raw) == 0
    assert len(db.tables["fd_rates_history"]) == len(raw) == len(db.tables["fd_rates"])


def test_bad_bank_fails_the_run_but_others_update(db, monkeypatch):
    before = [dict(r) for r in db.tables["fd_rates"] if r["bank_id"] == 3]
    assert run_main(db, monkeypatch, raw_from(db, {1, 2, 4, 5})) == 1
    assert [r for r in db.tables["fd_rates"] if r["bank_id"] == 3] == before
    assert {r["bank_id"] for r in db.tables["fd_rates_history"]} == {1, 2, 4, 5}


def test_history_failure_is_reported(db, monkeypatch):
    db.fail_inserts.add("fd_rates_history")
    assert run_main(db, monkeypatch, raw_from(db, {1, 2, 3, 4, 5})) == 1


def ingest(db, chunks):
    tc.upload_bank_tc(db, "SBI", "https://example.invalid", chunks, [[0.0]] * len(chunks))


def test_reingesting_replaces_the_old_document(db):
    ingest(db, ["old a", "old b"])
    ingest(db, ["new"])
    assert [c["chunk_text"] for c in db.tables["tc_chunks"]] == ["new"]
    assert len(db.tables["tc_documents"]) == 1


def test_failed_reingestion_keeps_the_old_document(db):
    ingest(db, ["old"])
    db.fail_inserts.add("tc_chunks")
    ingest(db, ["new"])
    assert [c["chunk_text"] for c in db.tables["tc_chunks"]] == ["old"]
    assert len(db.tables["tc_documents"]) == 1
