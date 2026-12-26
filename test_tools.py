from backend.tools.schemas import LookupRatesArgs, CompareBanksArgs, CalculateMaturityArgs
from backend.tools.lookup import lookup_rates
from backend.tools.compare import compare_banks
from backend.tools.calculate import calculate_maturity

print("--- lookup ---")
print(lookup_rates(LookupRatesArgs(bank="SBI", tenure_days=365)))

print("--- compare ---")
print(compare_banks(CompareBanksArgs(tenure_days=365, is_senior_citizen=True)))

print("--- calculate ---")
print(calculate_maturity(CalculateMaturityArgs(principal=200000, annual_rate=7.1, tenure_days=1095)))