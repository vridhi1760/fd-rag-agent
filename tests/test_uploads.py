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


def test_partial_scrape_keeps_old_rows(db, upload):
    before = labels(db, PNB)
    upload(scraped(db, PNB, "Punjab National Bank")[:5])
    assert labels(db, PNB) == before


def test_unparsed_rows_block_pruning(db, upload):
    before = labels(db, ICICI)
    rows = scraped(db, ICICI, "ICICI Bank", drop=["5Y (Tax Saver FD)"])
    skipped = rates.banks_with_skipped_rows(rows + rows[:1], rows)
    assert skipped == {"ICICI Bank"}
    upload(rows, no_prune=skipped)
    assert labels(db, ICICI) == before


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
