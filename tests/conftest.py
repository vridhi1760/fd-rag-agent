"""Offline test setup: dummy settings, no model download, in-memory database."""
import csv
import os
import sys
import tempfile
import types
from pathlib import Path

import pytest

# Set before any project import. load_dotenv() does not override existing
# variables, so tests can never reach the real database.
os.environ["SUPABASE_URL"] = "https://example.invalid"
os.environ["SUPABASE_KEY"] = "dummy"

_stub = types.ModuleType("sentence_transformers")
_stub.SentenceTransformer = None
sys.modules["sentence_transformers"] = _stub

# The scrapers create backups/ and a log file in the current directory on import.
_cwd = os.getcwd()
os.chdir(tempfile.mkdtemp())
import scraping.scrape_fd_rates  # noqa: E402,F401
import scraping.scrape_terms_and_conditions  # noqa: E402,F401
os.chdir(_cwd)

FIXTURES = Path(__file__).parent / "fixtures"


class FakeQuery:
    """The few Supabase query-builder calls this project uses."""

    def __init__(self, db, name):
        self.db, self.name = db, name
        self.sort = None
        self.filters, self.action, self.payload, self.max_rows = [], "select", None, None

    def _where(self, test):
        self.filters.append(test)
        return self

    def select(self, *_):
        return self

    def eq(self, col, v):
        return self._where(lambda r: r[col] == v)

    def neq(self, col, v):
        return self._where(lambda r: r[col] != v)

    def lt(self, col, v):
        return self._where(lambda r: r[col] < v)

    def lte(self, col, v):
        return self._where(lambda r: r[col] <= v)

    def gte(self, col, v):
        return self._where(lambda r: r[col] >= v)

    def ilike(self, col, pattern):
        return self._where(lambda r: pattern.strip("%").lower() in r[col].lower())

    def order(self, col):
        self.sort = col
        return self

    def limit(self, n):
        self.max_rows = n
        return self

    def delete(self):
        self.action = "delete"
        return self

    def insert(self, payload):
        self.action, self.payload = "insert", payload
        return self

    def upsert(self, payload, on_conflict):
        self.action, self.payload = "upsert", payload
        self.keys = on_conflict.split(",")
        return self

    def execute(self):
        rows = self.db.tables[self.name]
        if self.action in ("insert", "upsert"):
            if self.name in self.db.fail_inserts:
                raise RuntimeError("insert failed")
            new = self.payload if isinstance(self.payload, list) else [self.payload]
            out = []
            for item in new:
                old = None
                if self.action == "upsert":
                    old = next((r for r in rows if all(r[k] == item[k] for k in self.keys)), None)
                if old:
                    old.update(item)
                else:
                    old = {"id": max((r["id"] for r in rows), default=0) + 1, **item}
                    rows.append(old)
                out.append(old)
            return types.SimpleNamespace(data=out)

        hits = [r for r in rows if all(f(r) for f in self.filters)][: self.max_rows]
        if self.sort:
            hits.sort(key=lambda r: r[self.sort])
        if self.action == "delete":
            self.db.tables[self.name] = [r for r in rows if r not in hits]
        elif self.name == "fd_rates":
            names = {b["id"]: b["name"] for b in self.db.tables["banks"]}
            hits = [{**r, "banks": {"name": names[r["bank_id"]]}} for r in hits]
        return types.SimpleNamespace(data=hits)


class FakeSupabase:
    def __init__(self, **tables):
        self.tables, self.fail_inserts = tables, set()

    def table(self, name):
        return FakeQuery(self, name)


def _load(name):
    with open(FIXTURES / name, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for row in rows:
        for key in row:
            if key in ("id", "bank_id", "tenure_days_min", "tenure_days_max"):
                row[key] = int(row[key])
            elif key.endswith("_rate"):
                row[key] = float(row[key])
    return rows


@pytest.fixture
def db():
    """A copy of the real tables, exported from Supabase (August 2026 rates)."""
    return FakeSupabase(
        banks=_load("banks.csv"), fd_rates=_load("fd_rates.csv"),
        fd_rates_history=[], tc_documents=[], tc_chunks=[],
    )
