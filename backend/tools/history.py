from backend.tools.schemas import RateHistoryArgs
from db.client import get_supabase


def rate_history(args: RateHistoryArgs) -> dict:
    """How a bank's rate for one tenure changed over time, oldest first."""
    sb = get_supabase()

    banks = sb.table("banks").select("id, name").ilike("name", f"%{args.bank}%").limit(1).execute().data
    if not banks:
        return {"found": False, "reason": f"No bank matching '{args.bank}'"}
    bank = banks[0]

    rows = (
        sb.table("fd_rates_history")
        .select("general_rate, senior_rate, scraped_at")
        .eq("bank_id", bank["id"])
        .lte("tenure_days_min", args.tenure_days)
        .gte("tenure_days_max", args.tenure_days)
        .order("scraped_at")
        .execute()
        .data
    )
    if not rows:
        return {"found": False, "reason": f"No history for {bank['name']} at {args.tenure_days} days"}

    column = "senior_rate" if args.is_senior_citizen else "general_rate"
    changes = []
    for row in rows:
        if not changes or changes[-1]["rate"] != row[column]:
            changes.append({"first_seen": row["scraped_at"][:10], "rate": row[column]})

    return {
        "found": True,
        "bank": bank["name"],
        "tenure_days": args.tenure_days,
        "is_senior_citizen": args.is_senior_citizen,
        "tracked_from": rows[0]["scraped_at"][:10],
        "last_checked": rows[-1]["scraped_at"][:10],
        "changes": changes,
        "note": "Dates are when we first saw a rate, not when the bank changed it.",
    }
