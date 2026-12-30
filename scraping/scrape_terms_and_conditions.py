"""
Terms & Conditions Scraper + Chunker
-------------------------------------
Fetches each bank's T&C page/PDF, cleans the text,
chunks it with LangChain's RecursiveCharacterTextSplitter,
embeds each chunk, and stores the chunks + embeddings in Supabase.

Special handling for Kotak:
- The Kotak T&C page contains a very large amount of content.
- Only the "FIXED DEPOSITS (TD)" section is extracted.
- Chunks are deduplicated before embedding.

Pipeline:

Bank T&C source
      ↓
Fetch + extract text
      ↓
[Kotak only] Extract FIXED DEPOSITS (TD)
      ↓
Chunk
      ↓
Deduplicate chunks
      ↓
Create embeddings
      ↓
Save local backup
      ↓
Upload to Supabase

Run manually:
    python scrape_terms_and_conditions.py
"""

import os
import re
import json
import logging
from datetime import datetime, timezone

from dotenv import load_dotenv
import requests
import trafilatura

from langchain_community.document_loaders import PyPDFLoader
from langchain_text_splitters import RecursiveCharacterTextSplitter
from sentence_transformers import SentenceTransformer

from supabase import create_client


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

load_dotenv()

SUPABASE_URL = os.environ["SUPABASE_URL"]
SUPABASE_KEY = os.environ["SUPABASE_KEY"]

BACKUP_DIR = "backups"
os.makedirs(BACKUP_DIR, exist_ok=True)


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
    handlers=[
        logging.FileHandler("scrape_tc.log"),
        logging.StreamHandler()
    ]
)

log = logging.getLogger("tc_scraper")


HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0 Safari/537.36"
    )
}


# ---------------------------------------------------------------------------
# T&C Sources
# ---------------------------------------------------------------------------

TC_SOURCES = {
    "HDFC Bank": (
        "https://www.hdfc.bank.in/fixed-deposit/regular-fixed-deposits/terms-and-conditions",
        "html",
    ),

    "ICICI Bank": (
        "https://www.icici.bank.in/content/dam/icicibank/india/managed-assets/docs/terms-condition/terms-and-conditions-for-FD.pdf",
        "pdf",
    ),

    "SBI": (
        "https://sbi.bank.in/web/customer-care/general-terms-and-conditions-of-service/term-deposits-account",
        "html",
    ),

    "Kotak Mahindra Bank": (
        "https://www.kotak.bank.in/en/terms-conditions.html",
        "html",
    ),
}


EMBEDDING_MODEL_NAME = "all-MiniLM-L6-v2"


# ---------------------------------------------------------------------------
# Fetch + Clean
# ---------------------------------------------------------------------------

def fetch_page_text(url: str) -> str:
    """
    Fetch an HTML T&C page and extract readable text.

    requests:
        Downloads the webpage.

    trafilatura:
        Extracts the useful page content and removes webpage boilerplate
        such as navigation, ads, cookie banners, etc.

    Only whitespace is cleaned afterwards.
    Legal wording itself is not modified.
    """

    response = requests.get(
        url,
        headers=HEADERS,
        timeout=20,
    )

    response.raise_for_status()

    text = trafilatura.extract(
        response.text,
        include_tables=True,
        include_links=False,
        favor_recall=True,
    )

    if not text:
        raise ValueError(
            f"trafilatura returned no extractable content for {url}"
        )

    # Collapse excessive blank lines.
    text = re.sub(r"\n\s*\n+", "\n\n", text)

    # Collapse repeated spaces/tabs.
    text = re.sub(r"[ \t]+", " ", text)

    return text.strip()


def fetch_pdf_text(url: str) -> str:
    """
    Fetch and extract text from a PDF using PyPDFLoader.
    """

    loader = PyPDFLoader(url)

    pages = loader.load()

    # Preserve page order.
    text = "\n\n".join(
        page.page_content
        for page in pages
    )

    # Light whitespace cleanup only.
    text = re.sub(r"\n\s*\n+", "\n\n", text)
    text = re.sub(r"[ \t]+", " ", text)

    return text.strip()


# ---------------------------------------------------------------------------
# Kotak-specific extraction
# ---------------------------------------------------------------------------

def extract_fixed_deposit_section(text: str) -> str:
    """
    Extract only the Kotak 'FIXED DEPOSITS (TD)' section.

    The function:
    1. Finds the heading containing 'FIXED DEPOSITS (TD)'.
    2. Starts collecting text from that heading.
    3. Looks for the next major standalone heading.
    4. Stops before that next section.

    If the FD heading cannot be found, an exception is raised.

    This is intentionally safer than returning the complete Kotak document,
    because accidentally ingesting the entire 680K-character page would
    defeat the purpose of the Kotak-specific filtering.
    """

    # Normalize whitespace while preserving line structure.
    text = re.sub(r"\r\n?", "\n", text)
    text = re.sub(r"[ \t]+", " ", text)

    # Find the beginning of the FD section.
    start_pattern = re.compile(
        r"(?im)^[ \t]*FIXED\s+DEPOSITS\s*\(\s*TD\s*\)[ \t]*$"
    )

    start_match = start_pattern.search(text)

    # If the exact standalone heading wasn't found,
    # try a more flexible search.
    if not start_match:
        start_pattern = re.compile(
            r"(?i)FIXED\s+DEPOSITS\s*\(\s*TD\s*\)"
        )
        start_match = start_pattern.search(text)

    if not start_match:
        raise ValueError(
            "Kotak: could not find 'FIXED DEPOSITS (TD)' section"
        )

    start_index = start_match.start()

    # Everything after the FD heading.
    remaining_text = text[start_index:]

    # Look for the next major standalone heading.
    #
    # We deliberately require:
    # - a separate line
    # - mostly uppercase letters
    # - reasonable heading length
    #
    # This avoids stopping on ordinary sentences.
    heading_pattern = re.compile(
        r"(?m)^[ \t]*"
        r"(?=[A-Z0-9][A-Z0-9 &()/,\-]{2,99}$)"
        r"[A-Z0-9][A-Z0-9 &()/,\-]+"
        r"[ \t]*$"
    )

    matches = list(heading_pattern.finditer(remaining_text))

    end_index = None

    # The first heading is usually the FIXED DEPOSITS heading itself.
    # Find the next heading after it.
    for match in matches:
        if match.start() <= len(
            remaining_text[:start_match.end() - start_index]
        ):
            continue

        heading = match.group(0).strip()

        # Don't stop on the same FD heading.
        if re.fullmatch(
            r"FIXED\s+DEPOSITS\s*\(\s*TD\s*\)",
            heading,
            flags=re.IGNORECASE,
        ):
            continue

        end_index = match.start()
        break

    if end_index is not None:
        fd_text = remaining_text[:end_index]
    else:
        # If FD is the final section, keep everything after it.
        fd_text = remaining_text

    fd_text = fd_text.strip()

    if len(fd_text) < 200:
        raise ValueError(
            f"Kotak: extracted FD section looks too short "
            f"({len(fd_text)} characters)"
        )

    log.info(
        f"Kotak: extracted FIXED DEPOSITS (TD) section "
        f"({len(fd_text)} characters)"
    )

    return fd_text


# ---------------------------------------------------------------------------
# Fetch all banks
# ---------------------------------------------------------------------------

def fetch_all_tc_documents() -> dict:
    """
    Fetch every bank's T&C source.

    HTML → requests + trafilatura
    PDF  → PyPDFLoader

    Kotak gets one additional processing step:
    entire extracted page → FIXED DEPOSITS (TD) only
    """

    documents = {}

    for bank, (url, source_type) in TC_SOURCES.items():

        try:
            log.info(
                f"Fetching T&C for {bank} ({source_type})..."
            )

            # ---------------------------------------------------------------
            # Fetch
            # ---------------------------------------------------------------

            if source_type == "pdf":
                text = fetch_pdf_text(url)
            else:
                text = fetch_page_text(url)

            # ---------------------------------------------------------------
            # Kotak-specific filtering
            # ---------------------------------------------------------------

            if bank == "Kotak Mahindra Bank":
                log.info(
                    "Kotak: extracting only FIXED DEPOSITS (TD) section..."
                )

                text = extract_fixed_deposit_section(text)

            # ---------------------------------------------------------------
            # Basic validation
            # ---------------------------------------------------------------

            if len(text) < 200:
                log.warning(
                    f"{bank}: fetched content looks too short "
                    f"({len(text)} chars) — possible extraction failure"
                )
                continue

            documents[bank] = {
                "url": url,
                "text": text,
            }

            log.info(
                f"{bank}: fetched {len(text)} characters"
            )

        except Exception as e:

            log.error(
                f"{bank}: FAILED to fetch T&C — {e}"
            )

            # One bank failing does not stop the others.
            continue

    return documents


# ---------------------------------------------------------------------------
# Chunking
# ---------------------------------------------------------------------------

def chunk_document(text: str) -> list[str]:
    """
    Split T&C text into overlapping chunks.

    chunk_size = 800 characters
    overlap    = 150 characters
    """

    splitter = RecursiveCharacterTextSplitter(
        chunk_size=800,
        chunk_overlap=150,
        separators=[
            "\n\n",
            "\n",
            ". ",
            " ",
            "",
        ],
    )

    return splitter.split_text(text)


# ---------------------------------------------------------------------------
# Chunk Deduplication
# ---------------------------------------------------------------------------

def dedupe_chunks(chunks: list[str]) -> list[str]:
    """
    Remove duplicate chunks while preserving their original order.

    Example:

        [A, B, A, C, B]

    becomes:

        [A, B, C]

    This is exact duplicate removal only.
    Similar-but-not-identical chunks are NOT removed.
    """

    seen = set()
    unique_chunks = []

    for chunk in chunks:

        # Normalize whitespace so trivial whitespace differences
        # don't prevent duplicate detection.
        normalized = re.sub(
            r"\s+",
            " ",
            chunk
        ).strip()

        if not normalized:
            continue

        if normalized in seen:
            continue

        seen.add(normalized)
        unique_chunks.append(chunk)

    removed = len(chunks) - len(unique_chunks)

    if removed > 0:
        log.info(
            f"Removed {removed} duplicate chunks "
            f"({len(unique_chunks)} unique chunks remain)"
        )

    return unique_chunks


# ---------------------------------------------------------------------------
# Embeddings
# ---------------------------------------------------------------------------

_embedding_model = None


def get_embedding_model():
    """
    Load the SentenceTransformer model once and reuse it.
    """

    global _embedding_model

    if _embedding_model is None:

        log.info(
            f"Loading embedding model: "
            f"{EMBEDDING_MODEL_NAME}"
        )

        _embedding_model = SentenceTransformer(
            EMBEDDING_MODEL_NAME
        )

    return _embedding_model


def embed_chunks(chunks: list[str]) -> list[list[float]]:
    """
    Convert each text chunk into a 384-dimensional embedding.
    """

    model = get_embedding_model()

    embeddings = model.encode(
        chunks,
        show_progress_bar=False,
    )

    return embeddings.tolist()


# ---------------------------------------------------------------------------
# Local Backup
# ---------------------------------------------------------------------------

def save_local_backup(
    bank: str,
    url: str,
    chunks: list[str],
):
    """
    Save the final chunks locally before uploading them to Supabase.
    """

    timestamp = datetime.now().strftime(
        "%Y%m%d_%H%M%S"
    )

    safe_bank = re.sub(
        r"\W+",
        "_",
        bank.lower()
    )

    path = os.path.join(
        BACKUP_DIR,
        f"tc_{safe_bank}_{timestamp}.json",
    )

    with open(path, "w", encoding="utf-8") as f:

        json.dump(
            {
                "bank": bank,
                "url": url,
                "chunks": chunks,
            },
            f,
            indent=2,
            ensure_ascii=False,
        )

    log.info(
        f"Local backup saved: {path}"
    )


# ---------------------------------------------------------------------------
# Supabase Upload
# ---------------------------------------------------------------------------

def upload_bank_tc(
    supabase,
    bank: str,
    url: str,
    chunks: list[str],
    embeddings: list[list[float]],
):
    """
    Store one T&C document record and its chunks in Supabase.

    tc_documents:
        Stores document-level metadata.

    tc_chunks:
        Stores the actual text chunks and embeddings.

    Once every new chunk is stored, the bank's older documents are removed
    so repeated runs do not fill search results with copies. If any chunk
    fails, the new document is removed instead and the old one stays.
    """

    # ---------------------------------------------------------------
    # Ensure bank exists
    # ---------------------------------------------------------------

    supabase.table("banks").upsert(
        {"name": bank},
        on_conflict="name",
    ).execute()

    # Fetch bank ID.
    bank_id = (
        supabase
        .table("banks")
        .select("id")
        .eq("name", bank)
        .execute()
        .data[0]["id"]
    )

    # ---------------------------------------------------------------
    # Create a new document record for this scrape
    # ---------------------------------------------------------------

    doc_row = (
        supabase
        .table("tc_documents")
        .insert(
            {
                "bank_id": bank_id,
                "source_url": url,
                "ingested_at": datetime.now(
                    timezone.utc
                ).isoformat(),
            }
        )
        .execute()
    )

    document_id = doc_row.data[0]["id"]

    # ---------------------------------------------------------------
    # Prepare chunk rows
    # ---------------------------------------------------------------

    rows = [
        {
            "document_id": document_id,
            "chunk_text": chunk,
            "embedding": embedding,
            "chunk_index": i,
        }
        for i, (chunk, embedding)
        in enumerate(
            zip(chunks, embeddings)
        )
    ]

    # ---------------------------------------------------------------
    # Insert chunks in batches
    # ---------------------------------------------------------------

    batch_size = 50
    inserted = 0

    for i in range(
        0,
        len(rows),
        batch_size,
    ):

        batch = rows[
            i:i + batch_size
        ]

        try:

            (
                supabase
                .table("tc_chunks")
                .insert(batch)
                .execute()
            )

            inserted += len(batch)

        except Exception as e:

            log.error(
                f"{bank}: failed inserting "
                f"chunk batch "
                f"{i}-{i + len(batch)}: {e}"
            )

    log.info(
        f"{bank}: inserted "
        f"{inserted}/{len(rows)} chunks"
    )

    if inserted < len(rows):
        log.error(f"{bank}: incomplete upload, keeping the previous document")
        delete_document(supabase, document_id)
        return

    old_docs = (
        supabase
        .table("tc_documents")
        .select("id")
        .eq("bank_id", bank_id)
        .neq("id", document_id)
        .execute()
        .data
    )

    for doc in old_docs:
        delete_document(supabase, doc["id"])


def delete_document(supabase, document_id):
    """Delete a T&C document and its chunks (chunks first, for the FK)."""

    supabase.table("tc_chunks").delete().eq("document_id", document_id).execute()
    supabase.table("tc_documents").delete().eq("id", document_id).execute()


# ---------------------------------------------------------------------------
# Main Orchestration
# ---------------------------------------------------------------------------

def main():

    log.info(
        "Starting T&C scrape + ingestion run"
    )

    # ---------------------------------------------------------------
    # 1. Fetch documents
    # ---------------------------------------------------------------

    documents = fetch_all_tc_documents()

    if not documents:

        log.error(
            "No T&C documents were successfully "
            "fetched. Aborting."
        )

        return

    # ---------------------------------------------------------------
    # 2. Connect to Supabase
    # ---------------------------------------------------------------

    supabase = create_client(
        SUPABASE_URL,
        SUPABASE_KEY,
    )

    # ---------------------------------------------------------------
    # 3. Process each bank
    # ---------------------------------------------------------------

    for bank, doc in documents.items():

        # -----------------------------------------------------------
        # Chunk
        # -----------------------------------------------------------

        chunks = chunk_document(
            doc["text"]
        )

        log.info(
            f"{bank}: split into "
            f"{len(chunks)} chunks"
        )

        # -----------------------------------------------------------
        # Deduplicate
        # -----------------------------------------------------------

        chunks = dedupe_chunks(
            chunks
        )

        log.info(
            f"{bank}: {len(chunks)} unique chunks "
            f"after deduplication"
        )

        if not chunks:
            log.warning(
                f"{bank}: no chunks remaining "
                f"after deduplication — skipping"
            )
            continue

        # -----------------------------------------------------------
        # Local backup
        # -----------------------------------------------------------

        save_local_backup(
            bank,
            doc["url"],
            chunks,
        )

        # -----------------------------------------------------------
        # Embeddings
        # -----------------------------------------------------------

        embeddings = embed_chunks(
            chunks
        )

        # -----------------------------------------------------------
        # Supabase
        # -----------------------------------------------------------

        upload_bank_tc(
            supabase,
            bank,
            doc["url"],
            chunks,
            embeddings,
        )

    log.info(
        "T&C ingestion run complete."
    )


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    main()