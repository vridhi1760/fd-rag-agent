"""
Verify final T&C chunks before embedding / Supabase upload.

This script reproduces the TEXT PROCESSING part of the actual
scrape_terms_and_conditions.py pipeline:

    Fetch source
        ↓
    Extract text
        ↓
    [Kotak only] Extract FIXED DEPOSITS (TD)
        ↓
    Chunk
        ↓
    Deduplicate
        ↓
    Save final chunks for manual inspection

IMPORTANT:
- This script does NOT create embeddings.
- This script does NOT upload anything to Supabase.
- It is purely for verifying that the chunks going into the
  RAG pipeline are correct.

Usage:
    python verify_tc_chunks.py

Output:
    verification/
        hdfc_bank_chunks.txt
        icici_bank_chunks.txt
        sbi_chunks.txt
        kotak_mahindra_bank_chunks.txt
"""


import os

from scraping.scrape_terms_and_conditions import (
    fetch_page_text,
    fetch_pdf_text,
    extract_fixed_deposit_section,
    chunk_document,
    dedupe_chunks,
    TC_SOURCES,
)


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

OUTPUT_DIR = "verification"

os.makedirs(
    OUTPUT_DIR,
    exist_ok=True,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def safe_filename(bank: str) -> str:
    """
    Convert bank name into a safe filename.

    Example:
        'Kotak Mahindra Bank'
        ->
        'kotak_mahindra_bank'
    """

    return (
        bank
        .lower()
        .replace(" ", "_")
        .replace("/", "_")
        .replace("\\", "_")
    )


def print_chunk_preview(
    chunks: list[str],
    preview_count: int = 3,
):
    """
    Print a small preview of the first few chunks to the console.
    """

    print("\n" + "=" * 80)
    print("CHUNK PREVIEW")
    print("=" * 80)

    for i, chunk in enumerate(
        chunks[:preview_count]
    ):
        print(
            f"\n--- Chunk {i} "
            f"({len(chunk)} characters) ---"
        )

        print(chunk[:500])

        if len(chunk) > 500:
            print("...")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

if __name__ == "__main__":

    print(
        "\n"
        "T&C CHUNK VERIFICATION\n"
        "======================\n"
    )

    print(
        f"{'Bank':<25}"
        f"{'Raw Chars':<12}"
        f"{'Final Chars':<13}"
        f"{'Chunks':<10}"
        f"{'Unique':<10}"
        f"Status"
    )

    print("-" * 90)


    for bank, source_info in TC_SOURCES.items():

        # Your corrected scraper has:
        #
        # bank -> (url, source_type)
        #
        # Example:
        #
        # "Kotak Mahindra Bank": (
        #     "...",
        #     "html"
        # )

        url, source_type = source_info

        filename = (
            f"{safe_filename(bank)}_chunks.txt"
        )

        output_path = os.path.join(
            OUTPUT_DIR,
            filename,
        )


        try:

            # ============================================================
            # 1. FETCH SOURCE
            # ============================================================

            print(
                f"\nFetching {bank}..."
            )

            if source_type == "pdf":

                text = fetch_pdf_text(
                    url
                )

            else:

                text = fetch_page_text(
                    url
                )


            raw_char_count = len(text)


            # ============================================================
            # 2. KOTAK-SPECIFIC EXTRACTION
            # ============================================================

            if bank == "Kotak Mahindra Bank":

                print(
                    "  → Extracting only "
                    "'FIXED DEPOSITS (TD)' section..."
                )

                text = extract_fixed_deposit_section(
                    text
                )


            final_char_count = len(text)


            # ============================================================
            # 3. CHUNK
            # ============================================================

            chunks_before_dedup = chunk_document(
                text
            )

            chunk_count_before_dedup = len(
                chunks_before_dedup
            )


            # ============================================================
            # 4. DEDUPLICATE
            # ============================================================

            chunks = dedupe_chunks(
                chunks_before_dedup
            )

            chunk_count_after_dedup = len(
                chunks
            )


            duplicates_removed = (
                chunk_count_before_dedup
                - chunk_count_after_dedup
            )


            # ============================================================
            # 5. VALIDATION
            # ============================================================

            if not chunks:

                raise ValueError(
                    "No chunks were produced."
                )


            # ============================================================
            # 6. SAVE FINAL CHUNKS
            # ============================================================

            with open(
                output_path,
                "w",
                encoding="utf-8",
            ) as f:

                # --------------------------------------------------------
                # Metadata
                # --------------------------------------------------------

                f.write(
                    f"BANK: {bank}\n"
                )

                f.write(
                    f"SOURCE URL: {url}\n"
                )

                f.write(
                    f"SOURCE TYPE: {source_type}\n"
                )

                f.write(
                    f"RAW CHARACTER COUNT: "
                    f"{raw_char_count}\n"
                )

                f.write(
                    f"FINAL CHARACTER COUNT: "
                    f"{final_char_count}\n"
                )

                f.write(
                    f"CHUNKS BEFORE DEDUPLICATION: "
                    f"{chunk_count_before_dedup}\n"
                )

                f.write(
                    f"CHUNKS AFTER DEDUPLICATION: "
                    f"{chunk_count_after_dedup}\n"
                )

                f.write(
                    f"DUPLICATES REMOVED: "
                    f"{duplicates_removed}\n"
                )

                f.write(
                    "=" * 80
                    + "\n\n"
                )


                # --------------------------------------------------------
                # Actual chunks
                # --------------------------------------------------------

                for i, chunk in enumerate(
                    chunks
                ):

                    f.write(
                        "\n"
                        + "=" * 80
                        + "\n"
                    )

                    f.write(
                        f"CHUNK {i}\n"
                    )

                    f.write(
                        f"CHARACTERS: "
                        f"{len(chunk)}\n"
                    )

                    f.write(
                        "=" * 80
                        + "\n\n"
                    )

                    f.write(
                        chunk
                    )

                    f.write(
                        "\n\n"
                    )


            # ============================================================
            # 7. CONSOLE SUMMARY
            # ============================================================

            print(
                f"{bank:<25}"
                f"{raw_char_count:<12}"
                f"{final_char_count:<13}"
                f"{chunk_count_before_dedup:<10}"
                f"{chunk_count_after_dedup:<10}"
                f"✅ saved"
            )

            print(
                f"  File: {output_path}"
            )

            if duplicates_removed > 0:

                print(
                    f"  Removed "
                    f"{duplicates_removed} "
                    f"duplicate chunks."
                )

            # Show a small preview so you don't always
            # need to open the file.
            print_chunk_preview(
                chunks,
                preview_count=2,
            )


        except Exception as e:

            print(
                f"{bank:<25}"
                f"{'--':<12}"
                f"{'--':<13}"
                f"{'--':<10}"
                f"{'--':<10}"
                f"❌ FAILED"
            )

            print(
                f"  Error: {e}"
            )


    # -------------------------------------------------------------------
    # Final message
    # -------------------------------------------------------------------

    print(
        "\n"
        + "=" * 90
    )

    print(
        "Verification complete."
    )

    print(
        f"Open the files inside "
        f"'{OUTPUT_DIR}/' "
        f"to inspect the exact chunks that "
        f"will be embedded."
    )

    print(
        "\nFor Kotak specifically, verify that:"
    )

    print(
        "  1. The file starts around "
        "'FIXED DEPOSITS (TD)'."
    )

    print(
        "  2. Savings/current-account content "
        "has not been included."
    )

    print(
        "  3. The FD section is not "
        "unexpectedly cut off."
    )

    print(
        "  4. Individual chunks contain "
        "complete/readable clauses."
    )

    print(
        "  5. There are no obvious duplicate "
        "chunks."
    )