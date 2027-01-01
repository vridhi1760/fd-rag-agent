"""
How often does the policy search find the passage that holds the answer?

    python -m evaluation.retrieval

Runs the real search on the real database. Makes no Gemini calls.

Bank questions: the search is limited to the named bank, as the agent does.
  hit@k  share of questions whose answer passage is in the top k results
  MRR    average of 1/rank of that passage (1.0 = always first)
General questions: no bank is named, so a good result covers several banks.
"""
import json
import re
from collections import defaultdict
from pathlib import Path

from backend.tools.schemas import SearchTcArgs
from backend.tools.search_tc import search_tc_policies

QUESTIONS = Path(__file__).with_name("questions.json")


def squash(text):
    """Keep letters and digits only: PDF text has stray spaces inside words."""
    return re.sub(r"[^a-z0-9]", "", text.lower())


def rank_of_evidence(results, evidence):
    """Position (from 1) of the first result containing the evidence, or None."""
    for rank, result in enumerate(results, start=1):
        if squash(evidence) in squash(result["text"]):
            return rank
    return None


def summarise(ranks):
    n = len(ranks)
    return {
        **{f"hit@{k}": sum(r is not None and r <= k for r in ranks) / n for k in (1, 3, 5)},
        "MRR": sum(1 / r for r in ranks if r) / n,
    }


def main():
    data = json.loads(QUESTIONS.read_text(encoding="utf-8"))
    ranks, missed = defaultdict(list), []

    for q in data["bank_questions"]:
        results = search_tc_policies(SearchTcArgs(question=q["question"], banks=[q["bank"]]))["results"]
        rank = rank_of_evidence(results, q["evidence"])
        ranks[q["bank"]].append(rank)
        if rank is None:
            missed.append(q)

    print(f"{'Bank questions':<22}{'n':>4}{'hit@1':>8}{'hit@3':>8}{'hit@5':>8}{'MRR':>8}")
    everything = [r for bank in ranks.values() for r in bank]
    for name, group in [*ranks.items(), ("ALL", everything)]:
        s = summarise(group)
        print(f"{name:<22}{len(group):>4}{s['hit@1']:>8.0%}{s['hit@3']:>8.0%}{s['hit@5']:>8.0%}{s['MRR']:>8.2f}")

    print("\nAnswer passage not in the top 5:")
    for q in missed:
        print(f"  {q['question']}")

    print("\nGeneral questions: banks in the top 5 results")
    for question in data["general_questions"]:
        results = search_tc_policies(SearchTcArgs(question=question))["results"]
        counts = defaultdict(int)
        for r in results:
            counts[r["bank"]] += 1
        print(f"  {len(counts)} of 4  {question}  {dict(counts)}")


if __name__ == "__main__":
    main()
