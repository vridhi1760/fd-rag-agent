from db.client import get_supabase
from backend.tools.schemas import LookupRatesArgs


def lookup_rates(args: LookupRatesArgs) -> dict:
    """Look up a bank's FD rate for a given tenure. Returns a dict, never raises for 'not found'."""
    sb = get_supabase()

    bank_res = (
        sb.table("banks")
        .select("id, name")
        .ilike("name", f"%{args.bank}%")
        .limit(1)
        .execute()
    )
    if not bank_res.data:
        return {"found": False, "reason": f"No bank matching '{args.bank}'"}

    bank_id = bank_res.data[0]["id"]
    bank_name = bank_res.data[0]["name"]

    rate_res = (
        sb.table("fd_rates")
        .select("tenure_label, tenure_days_min, tenure_days_max, general_rate, senior_rate, scraped_at")
        .eq("bank_id", bank_id)
        .lte("tenure_days_min", args.tenure_days)
        .gte("tenure_days_max", args.tenure_days)
        .limit(1)
        .execute()
    )
    if not rate_res.data:
        return {"found": False, "reason": f"No rate slab covering {args.tenure_days} days for {bank_name}"}

    row = rate_res.data[0]
    rate = row["senior_rate"] if args.is_senior_citizen else row["general_rate"]

    return {
        "found": True,
        "bank": bank_name,
        "tenure_label": row["tenure_label"],
        "is_senior_citizen": args.is_senior_citizen,
        "rate": rate,
        "rates_as_of": row["scraped_at"][:10],
    }