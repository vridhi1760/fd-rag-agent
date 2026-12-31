from pydantic import BaseModel, Field
from typing import Optional


class LookupRatesArgs(BaseModel):
    """Look up a specific bank's FD rate for a given tenure."""
    bank: str = Field(description="Bank name, e.g. 'SBI', 'HDFC Bank', 'ICICI Bank', 'Kotak Mahindra Bank', 'Punjab National Bank'")
    tenure_days: int = Field(description="Tenure in days (convert years/months to days: 1 year=365, 1 month=30)", gt=0)
    is_senior_citizen: bool = Field(default=False, description="Whether to use senior citizen rate instead of general rate")


class RateHistoryArgs(BaseModel):
    """Show how a bank's FD rate for a given tenure has changed over time."""
    bank: str = Field(description="Bank name, e.g. 'SBI', 'HDFC Bank'")
    tenure_days: int = Field(description="Tenure in days (1 year=365, 1 month=30)", gt=0)
    is_senior_citizen: bool = Field(default=False, description="Whether to use senior citizen rates")


class CompareBanksArgs(BaseModel):
    """Compare FD rates across banks for a given tenure, optionally filtered."""
    tenure_days: int = Field(description="Tenure in days", gt=0)
    is_senior_citizen: bool = Field(default=False, description="Whether to compare senior citizen rates")
    min_general_rate: Optional[float] = Field(default=None, description="Optional minimum rate filter")


class CalculateMaturityArgs(BaseModel):
    """Calculate FD maturity value given principal, rate, and tenure."""
    principal: float = Field(description="Deposit amount in INR", gt=0, le=100_00_00_000)  # sane upper bound: 100 crore
    annual_rate: float = Field(description="Annual interest rate as a percentage, e.g. 7.1 for 7.1%", gt=0, le=20)
    tenure_days: int = Field(description="Tenure in days", gt=0, le=36500)  # max 100 years

class SearchTcArgs(BaseModel):
    """Search bank Terms & Conditions / policy documents (e.g. premature
    withdrawal penalties, minimum deposit rules) to answer policy questions.
    NEVER answer T&C/policy questions from memory — always call this tool."""
    question: str = Field(description="The user's policy question, used for similarity search")
    banks: Optional[list[str]] = Field(
        default=None,
        description=(
            "Bank name(s) explicitly mentioned in the question, e.g. "
            "['HDFC Bank'] for a single bank or ['HDFC Bank', 'ICICI Bank'] "
            "for a comparison. Omit entirely for general policy questions "
            "not tied to a specific bank."
        ),
    )