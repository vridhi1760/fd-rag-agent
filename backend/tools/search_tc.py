
from backend.rag.embeddings import embed_text
from db.client import get_supabase
from backend.tools.schemas import SearchTcArgs


def _resolve_bank_ids(
    supabase, bank_names: list[str]
) -> dict[str, int | None]:
    """Resolve bank names using case-insensitive substring matching.

    Returns {input_name: bank_id or None if unmatched}.
    """
    all_banks = (
        supabase.table("banks")
        .select("id,name")
        .execute()
        .data
    )

    resolved: dict[str, int | None] = {}

    for query_name in bank_names:
        q = query_name.strip().lower()

        match = next(
            (
                bank for bank in all_banks
                if q in bank["name"].lower()
                or bank["name"].lower() in q
            ),
            None,
        )

        resolved[query_name] = match["id"] if match else None

    return resolved


def _format(rows: list[dict]) -> list[dict]:
    """Format database rows for the search response."""
    return [
        {
            "bank": row["bank_name"],
            "text": row["chunk_text"],
            "similarity": round(row["similarity"], 3),
        }
        for row in rows
    ]


def search_tc_policies(args: SearchTcArgs) -> dict:
    supabase = get_supabase()
    query_embedding = embed_text(args.question)

    # Case 1: No bank specified — search across all banks.
    if not args.banks:
        rows = supabase.rpc(
            "match_tc_chunks",
            {
                "query_embedding": query_embedding,
                "match_count": 5,
                "filter_bank_ids": None,
            },
        ).execute().data

        return {
            "scope": "all_banks",
            "results": _format(rows),
        }

    # Resolve requested bank names to database IDs.
    resolved = _resolve_bank_ids(supabase, args.banks)

    known_ids = [
        bank_id
        for bank_id in resolved.values()
        if bank_id is not None
    ]

    unknown = [
        name
        for name, bank_id in resolved.items()
        if bank_id is None
    ]

    # No requested bank could be resolved.
    if not known_ids:
        return {
            "error": f"Could not match any bank in: {args.banks}"
        }

    # Case 2: Single-bank search.
    if len(known_ids) == 1:
        rows = supabase.rpc(
            "match_tc_chunks",
            {
                "query_embedding": query_embedding,
                "match_count": 5,
                "filter_bank_ids": known_ids,
            },
        ).execute().data

        result = {
            "scope": "single_bank",
            "results": _format(rows),
        }

    # Case 3: Multi-bank search.
    # Search each bank separately so one bank does not
    # occupy all the result positions.
    else:
        per_bank = {}

        for name, bank_id in resolved.items():
            if bank_id is None:
                continue

            rows = supabase.rpc(
                "match_tc_chunks",
                {
                    "query_embedding": query_embedding,
                    "match_count": 3,
                    "filter_bank_ids": [bank_id],
                },
            ).execute().data

            per_bank[name] = _format(rows)

        result = {
            "scope": "multi_bank",
            "results_by_bank": per_bank,
        }

    # IMPORTANT: Initialize no_docs outside the branches.
    # This prevents UnboundLocalError during single-bank searches.
    no_docs = []

    if (
        result["scope"] == "single_bank"
        and not result["results"]
    ):
        no_docs = [
            name
            for name, bank_id in resolved.items()
            if bank_id is not None
        ]

    elif result["scope"] == "multi_bank":
        no_docs = [
            name
            for name, rows in result["results_by_bank"].items()
            if not rows
        ]

    # Report banks for which no chunks were retrieved.
    if no_docs:
        result["no_tc_documents_for"] = no_docs
        result["note"] = (
            "No T&C chunks were retrieved for these banks. "
            "Check document ingestion and retrieval. "
            "Do not answer bank-specific policy questions "
            "from memory when supporting policy evidence "
            "is unavailable."
        )

    # Report bank names that could not be resolved.
    if unknown:
        result["unresolved_banks"] = unknown

    return result
