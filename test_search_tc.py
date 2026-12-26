import sys
sys.stdout.reconfigure(encoding="utf-8")  # also fixes the Γé╣ mojibake in terminal output

from backend.tools.schemas import SearchTcArgs
from backend.tools.search_tc import search_tc_policies


def show(title, result):
    print(f"\n=== {title} ===")
    print("scope:", result.get("scope"), "| error:", result.get("error"),
          "| unresolved:", result.get("unresolved_banks"))
    if "results" in result:
        for r in result["results"]:
            print(f"  [{r['bank']}] sim={r['similarity']} | {r['text'][:110]!r}")
    for bank, rows in result.get("results_by_bank", {}).items():
        print(f"  -- {bank} ({len(rows)} chunks)")
        for r in rows:
            print(f"     [{r['bank']}] sim={r['similarity']} | {r['text'][:110]!r}")


Q = "What is the penalty for premature withdrawal of a fixed deposit?"

# 1. Single bank: every chunk must belong to HDFC
r = search_tc_policies(SearchTcArgs(question=Q, banks=["HDFC Bank"]))
show("SINGLE BANK (HDFC Bank)", r)
assert r["results"], "FAIL: no results for HDFC"
assert all(x["bank"] == "HDFC Bank" for x in r["results"]), "FAIL: leakage into single-bank result"


# Print the complete HDFC chunks
print("\n=== FULL HDFC CHUNK TEXT ===")
for i, chunk in enumerate(r["results"], start=1):
    print(f"\n--- HDFC Chunk {i} ---")
    print(chunk["text"])


# Search SBI separately and print its complete chunks
r_sbi = search_tc_policies(
    SearchTcArgs(question=Q, banks=["SBI"])
)
print("\n=== FULL SBI CHUNK TEXT ===")
for i, chunk in enumerate(r_sbi.get("results", []), start=1):
    print(f"\n--- SBI Chunk {i} ---")
    print(chunk["text"])


# 2. No bank: searches everything
r = search_tc_policies(SearchTcArgs(question=Q))
show("NO BANK (global)", r)
assert r["scope"] == "all_banks" and r["results"], "FAIL: global search empty"
print("  banks represented:", {x["bank"] for x in r["results"]})

# 3. Multi bank: each bank gets its own results, no others appear
r = search_tc_policies(SearchTcArgs(question=Q, banks=["HDFC Bank", "SBI"]))
show("MULTI BANK (HDFC Bank + SBI)", r)
assert set(r["results_by_bank"]) == {"HDFC Bank", "SBI"}, "FAIL: wrong bank keys"
for name, rows in r["results_by_bank"].items():
    assert rows, f"FAIL: no chunks for {name}"
    assert all(x["bank"] == name for x in rows), f"FAIL: leakage into {name}"

# 4. Unmatched bank name
r = search_tc_policies(SearchTcArgs(question=Q, banks=["Nonexistent Bank"]))
show("UNKNOWN BANK", r)
assert "error" in r, "FAIL: expected an error for unknown bank"

# 5. PNB: in `banks` (FD rates) but deliberately has NO T&C chunks

# 5. PNB: known bank, but no T&C chunks
r = search_tc_policies(
    SearchTcArgs(
        question=Q,
        banks=["Punjab National Bank"]
    )
)
show("PNB (no T&C documents)", r)

print("\nPNB raw result:")
print(repr(r))

assert "no_tc_documents_for" in r, \
    "FAIL: missing T&C documents were not reported"

assert "Punjab National Bank" in r["no_tc_documents_for"], \
    "FAIL: PNB missing-document note is incorrect"

print("PNB missing-document check passed.")

print("\nAll assertions passed.")


