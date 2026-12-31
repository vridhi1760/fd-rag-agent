from db.client import get_supabase
from backend.tools.schemas import CompareBanksArgs


def compare_banks(args: CompareBanksArgs) -> dict:
    """Compare FD rates across banks for a given tenure, sorted best-first."""
    sb = get_supabase()

    rate_col = "senior_rate" if args.is_senior_citizen else "general_rate"

    # Fetch by tenure only — rate filtering happens in Python below, so we
    # can tell the difference between "no tenure slabs at all" and
    # "slabs exist, but none clear the minimum rate" instead of collapsing
    # both into one misleading "not found" reason.
    res = (
        sb.table("fd_rates")
        .select("tenure_label, tenure_days_min, tenure_days_max, general_rate, senior_rate, scraped_at, banks(name)")
        .lte("tenure_days_min", args.tenure_days)
        .gte("tenure_days_max", args.tenure_days)
        .execute()
    )

    if not res.data:
        return {"found": False, "reason": f"No rate slabs covering {args.tenure_days} days"}

    rows = []
    for row in res.data:
        rate = row.get(rate_col)
        if rate is None:
            continue
        rows.append({
            "bank": row["banks"]["name"],
            "tenure_label": row["tenure_label"],
            "rate": rate,
            "rates_as_of": row["scraped_at"][:10],
        })

    # FIX: the minimum-rate filter must apply to whichever rate column the
    # request is actually about (senior vs general) — previously this
    # always filtered on general_rate even when is_senior_citizen=True,
    # which could wrongly exclude a bank whose senior rate qualified but
    # whose general rate didn't.
    if args.min_general_rate is not None:
        rows = [r for r in rows if r["rate"] >= args.min_general_rate]

    if not rows:
        if args.min_general_rate is not None:
            reason = (
                f"Found rate slabs for {args.tenure_days} days, but none "
                f"met the minimum rate of {args.min_general_rate}%"
            )
        else:
            reason = f"No usable rates found for {args.tenure_days} days"
        return {"found": False, "reason": reason}

    rows.sort(key=lambda r: r["rate"], reverse=True)

    return {
        "found": True,
        "is_senior_citizen": args.is_senior_citizen,
        "results": rows,
    }