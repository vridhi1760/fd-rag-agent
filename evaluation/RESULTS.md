# Evaluation results

## Policy search: baseline
36 bank questions, `python -m evaluation.retrieval`. Questions were written from the
documents, so treat these scores as a way to compare versions, not as accuracy on real users.

| Bank | Questions | hit@1 | hit@3 | hit@5 | MRR |
|---|---|---|---|---|---|
| HDFC Bank | 8 | 25% | 75% | 100% | 0.51 |
| SBI | 7 | 100% | 100% | 100% | 1.00 |
| Kotak Mahindra Bank | 8 | 62% | 62% | 88% | 0.68 |
| ICICI Bank | 13 | 31% | 54% | 69% | 0.44 |
| **All** | **36** | **50%** | **69%** | **86%** | **0.62** |

When no bank is named, the top 5 results cover only 2 of the 4 banks.

The 5 misses include both questions about ICICI's early withdrawal penalty: its penalty table
became a chunk of its own, with no mention of "penalty" or "premature".
