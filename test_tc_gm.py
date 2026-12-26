import sys
sys.stdout.reconfigure(encoding="utf-8")  # fixes the Γé╣ mojibake

from backend.llm.gemini_client import run_query

# print(run_query("What is HDFC's penalty for premature withdrawal of a fixed deposit?"))

# import sys
# sys.stdout.reconfigure(encoding="utf-8")
# from backend.tools.schemas import SearchTcArgs
# from backend.tools.search_tc import search_tc_policies

# r = search_tc_policies(SearchTcArgs(
#     question="What is HDFC's penalty for premature withdrawal of a fixed deposit?",
#     banks=["HDFC Bank"]))
# text = " ".join(x["text"] for x in r["results"]).lower()

# for s in ["1%", "7 days", "fcnr", "1 year", "death", "sweep"]:
#     print("OK  " if s in text else "MISS", s)
print(run_query("Compare HDFC and SBI premature withdrawal penalties"))