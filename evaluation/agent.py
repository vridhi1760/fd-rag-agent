"""
Does the whole agent pick the right tool and give the right answer?

    python -m evaluation.agent           continue where the last run stopped
    python -m evaluation.agent --fresh   start again

Uses Gemini: about 2-3 requests per question. Answers are saved after each
question, so if the daily quota runs out, run it again the next day.

Expected rates are read from the database by the (unit-tested) tools, so the
test stays correct when banks change their rates.
"""
import json
import re
import sys
from pathlib import Path

from backend.tools.calculate import calculate_maturity
from backend.tools.compare import compare_banks
from backend.tools.history import rate_history
from backend.tools.lookup import lookup_rates
from backend.tools.schemas import (
    CalculateMaturityArgs, CompareBanksArgs, LookupRatesArgs, RateHistoryArgs,
)

RESULTS = Path(__file__).with_name("agent_results.json")


def rate(bank, days, senior=False):
    return lookup_rates(LookupRatesArgs(bank=bank, tenure_days=days, is_senior_citizen=senior))["rate"]


def maturity(principal, annual_rate, days):
    return calculate_maturity(CalculateMaturityArgs(
        principal=principal, annual_rate=annual_rate, tenure_days=days))["maturity_value"]


def best(days, senior):
    rows = compare_banks(CompareBanksArgs(tenure_days=days, is_senior_citizen=senior))["results"]
    return [rows[0]["bank"].split()[0], rows[0]["rate"]]


def first_and_last(bank, days):
    changes = rate_history(RateHistoryArgs(bank=bank, tenure_days=days))["changes"]
    return [changes[0]["rate"], changes[-1]["rate"]]


# (question, tools that must be used, function returning what the answer must contain)
CASES = [
    ("What is SBI's FD rate for 1 year?", {"lookup_rates"}, lambda: [rate("SBI", 365)]),
    ("HDFC Bank FD rate for senior citizens for 2 years?", {"lookup_rates"}, lambda: [rate("HDFC", 730, True)]),
    ("What does Punjab National Bank pay on a 444 day FD?", {"lookup_rates"}, lambda: [rate("Punjab", 444)]),
    ("Which bank has the best senior citizen rate for 3 years?", {"compare_banks"}, lambda: best(1095, True)),
    ("Maturity value of 2 lakh at 7.1% for 3 years?", {"calculate_maturity"}, lambda: [maturity(200000, 7.1, 1095)]),
    ("If I put 1 lakh in an SBI FD for 1 year, how much will I get back?",
     {"lookup_rates", "calculate_maturity"}, lambda: [maturity(100000, rate("SBI", 365), 365)]),
    ("How has SBI's 1 year FD rate changed?", {"rate_history"}, lambda: first_and_last("SBI", 365)),
    ("What is HDFC's penalty for closing an FD early?", {"search_tc_policies"}, lambda: [1]),
    ("What is ICICI's penalty for breaking an FD within one year?", {"search_tc_policies"}, lambda: [0.5]),
    ("How many nominees can I add to an ICICI FD?", {"search_tc_policies"}, lambda: [("4", "four")]),
    ("What is Punjab National Bank's early withdrawal penalty?", {"search_tc_policies"},
     lambda: [("no t&c", "not available", "no terms", "don't have", "do not have", "unavailable", "no documents")]),
    ("What is the difference between an FD and an RD?", set(), lambda: ["recurring"]),
]


def contains(answer, expected):
    """A number (within 1 rupee for amounts), some text, or any of several texts."""
    text = answer.lower().replace("’", "'")
    if isinstance(expected, tuple):
        return any(option in text for option in expected)
    if isinstance(expected, str):
        return expected.lower() in text
    numbers = [float(n) for n in re.findall(r"\d+(?:\.\d+)?", text.replace(",", ""))]
    return any(abs(n - expected) <= (1 if expected > 1000 else 0.001) for n in numbers)


def grade(answer, calls, tools, expected):
    used = {call["tool"] for call in calls}
    return {
        "tool_ok": tools <= used if tools else not used,
        "answer_ok": all(contains(answer, e) for e in expected),
    }


def run(ask, results):
    """Ask the unanswered questions. ask(question, trace) returns the answer."""
    for question, tools, get_expected in CASES:
        if question in results:
            continue
        trace = []
        try:
            answer = ask(question, trace)
        except Exception as e:
            print(f"\nStopped: {e}\nRun this again later to continue.")
            break
        expected = get_expected()
        results[question] = {
            **grade(answer, trace, tools, expected),
            "expected": expected, "calls": trace, "answer": answer,
        }
        RESULTS.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
        print(".", end="", flush=True)
    return results


def main():
    from backend.llm.gemini_client import run_query

    results = {}
    if RESULTS.exists() and "--fresh" not in sys.argv:
        results = json.loads(RESULTS.read_text(encoding="utf-8"))
    run(run_query, results)

    print(f"\n\n{'tool':<6}{'answer':<8}question")
    for question, r in results.items():
        print(f"{'ok' if r['tool_ok'] else 'FAIL':<6}{'ok' if r['answer_ok'] else 'FAIL':<8}{question}")
    n = len(results)
    if n:
        print(f"\nRight tool: {sum(r['tool_ok'] for r in results.values())}/{n}"
              f"   Right answer: {sum(r['answer_ok'] for r in results.values())}/{n}"
              f"   Asked: {n} of {len(CASES)}")
        print(f"Full answers: {RESULTS}")


if __name__ == "__main__":
    main()
