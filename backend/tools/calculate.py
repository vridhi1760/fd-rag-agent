from backend.tools.schemas import CalculateMaturityArgs

QUARTERS_PER_YEAR = 4
DAYS_PER_YEAR = 365


def calculate_maturity(args: CalculateMaturityArgs) -> dict:
    """
    Compute FD maturity value using quarterly compounding (standard for
    Indian bank FDs). Pure deterministic math — no LLM involved.
    """
    r = args.annual_rate / 100
    n = QUARTERS_PER_YEAR
    t = args.tenure_days / DAYS_PER_YEAR

    maturity_value = args.principal * (1 + r / n) ** (n * t)
    interest_earned = maturity_value - args.principal

    return {
        "principal": round(args.principal, 2),
        "annual_rate": args.annual_rate,
        "tenure_days": args.tenure_days,
        "maturity_value": round(maturity_value, 2),
        "interest_earned": round(interest_earned, 2),
    }