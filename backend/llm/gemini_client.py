import json
import os
import time
from dotenv import load_dotenv
from google import genai

from backend.tools.schemas import (
    CalculateMaturityArgs, CompareBanksArgs, LookupRatesArgs, RateHistoryArgs, SearchTcArgs,
)
from backend.tools.lookup import lookup_rates
from backend.tools.compare import compare_banks
from backend.tools.calculate import calculate_maturity
from backend.tools.history import rate_history

from backend.tools.search_tc import search_tc_policies
load_dotenv()

_client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
MODEL_NAME = "gemini-3.6-flash"


# ---------------------------------------------------------------------------
# NOTE: this file was rewritten against the Interactions API
# (client.interactions.create), not the older generateContent + manual
# Content(role=...) pattern. gemini-3.6-flash rejected role="tool" on
# generateContent with a hard 400 (valid roles didn't include "tool" at
# all), and Google's own deprecation notice for gemini-2.5-flash pointed
# directly at the Interactions API as the replacement. Rather than keep
# guessing role strings against an API surface this model doesn't fully
# support anymore, this switches to the API it's actually designed for.
#
# Tool declarations here are plain dicts (the Interactions API's expected
# shape), not types.FunctionDeclaration objects — that's an SDK type from
# the old API. We still build them FROM the pydantic schemas, so the
# single-source-of-truth intent is unchanged.
# ---------------------------------------------------------------------------

def _schema_to_tool_dict(name: str, schema_cls) -> dict:
    json_schema = schema_cls.model_json_schema()
    json_schema.pop("title", None)
    for prop in json_schema.get("properties", {}).values():
        prop.pop("title", None)
    return {
        "type": "function",
        "name": name,
        "description": (schema_cls.__doc__ or "").strip(),
        "parameters": json_schema,
    }


TOOLS = [
    _schema_to_tool_dict("lookup_rates", LookupRatesArgs),
    _schema_to_tool_dict("rate_history", RateHistoryArgs),
    _schema_to_tool_dict("compare_banks", CompareBanksArgs),
    _schema_to_tool_dict("calculate_maturity", CalculateMaturityArgs),
     _schema_to_tool_dict("search_tc_policies", SearchTcArgs),
]

# tool name -> (pydantic schema for re-validation, python function to run)
TOOL_REGISTRY = {
    "lookup_rates": (LookupRatesArgs, lookup_rates),
    "rate_history": (RateHistoryArgs, rate_history),
    "compare_banks": (CompareBanksArgs, compare_banks),
    "calculate_maturity": (CalculateMaturityArgs, calculate_maturity),
    "search_tc_policies": (SearchTcArgs, search_tc_policies),
}

SYSTEM_INSTRUCTION = (
    "You are an assistant that answers questions about Indian bank Fixed "
    "Deposit (FD) rates and policies. For rate lookups, comparisons, "
    "rate changes over time, and maturity calculations, ALWAYS call the matching tool instead of "
    "answering from memory or doing arithmetic yourself. When you quote a "
    "rate, give its `rates_as_of` date.\n\n"
    "For questions about bank policies, terms, conditions, or penalties "
    "(e.g. premature withdrawal rules), ALWAYS call search_tc_policies and "
    "base your answer ONLY on the returned chunks. Never answer policy "
    "questions from memory. Rules for policy answers:\n"
    "- Pass the `banks` argument only when the user names a bank. Use the "
    "exact bank names: 'HDFC Bank', 'ICICI Bank', 'SBI', 'Kotak Mahindra "
    "Bank', 'Punjab National Bank'. Omit it for general questions.\n"
    "- Attribute every claim to the bank whose chunk it came from. Never "
    "apply one bank's policy to another.\n"
    "- If the result lists `no_tc_documents_for`, tell the user plainly "
    "that no T&C documents are available for those banks. Do not fill the "
    "gap from memory.\n"
    "- If the retrieved chunks don't contain the answer, say so explicitly "
    "rather than guessing.\n"
    "- If no bank was specified, say which banks your answer draws from "
    "and that other banks' policies may differ.\n"
    "- Answers are based on retrieved excerpts and may not be exhaustive; "
    "mention this briefly when the question asks for a complete list of "
    "conditions or charges.\n\n"
    "Only answer directly, without a tool call, for general conceptual "
    "questions (e.g. 'what is an FD', 'FD vs RD')."

)


def _create_interaction_with_retry(max_retries=3, **kwargs):
    for attempt in range(max_retries):
        try:
            return _client.interactions.create(**kwargs)
        except Exception as e:
            msg = str(e)
            is_rate_limit = "429" in msg or "RateLimitError" in type(e).__name__
            # Daily cap: retrying can't help, fail immediately
            if is_rate_limit and ("PerDay" in msg or "per day" in msg.lower() or "limit: 20" in msg):
                raise RuntimeError("Daily Gemini quota reached. Try again after the reset.") from e
            if is_rate_limit and attempt < max_retries - 1:
                wait = 15 * (attempt + 1)
                print(f"[rate limit] retrying in {wait}s...")
                time.sleep(wait)
                continue
            raise
    


def run_query(user_question: str, trace: list | None = None, max_rounds: int = 5) -> str:
    """
    Manual tool-calling loop, Interactions API version.

    Runs until the model produces a final text answer, up to max_rounds
    tool-call rounds. A single round is NOT always enough — the model can
    decide it needs another tool call after seeing a previous result (e.g.
    a "not found" result prompting it to try a different lookup), so this
    must loop rather than assume one request -> one tool call -> one
    final answer.

    Each round: re-validate every function call's arguments against the
    matching pydantic schema (never trust raw LLM output directly), run
    the real Python function, and send ALL of that round's results back
    together, chained via previous_interaction_id.

    If trace is a list, each tool call is added to it (used by evaluation/).
    """
    interaction = _create_interaction_with_retry(
        model=MODEL_NAME,
        input=user_question,
        tools=TOOLS,
        system_instruction=SYSTEM_INSTRUCTION,
    )

    for _ in range(max_rounds):
        function_call_steps = [s for s in interaction.steps if s.type == "function_call"]

        if not function_call_steps:
            return interaction.output_text

        function_results_input = []
        for fc_step in function_call_steps:
            tool_name = fc_step.name
            raw_args = dict(fc_step.arguments)

            if tool_name not in TOOL_REGISTRY:
                result = {"error": f"Unknown tool '{tool_name}'"}
            else:
                schema_cls, fn = TOOL_REGISTRY[tool_name]
                try:
                    validated_args = schema_cls(**raw_args)
                    result = fn(validated_args)
                except Exception as e:
                    # Validation failure (bad args) or a DB/runtime error —
                    # hand it back to the model as the tool result so it
                    # can explain or retry, instead of crashing.
                    result = {"error": str(e)}

            if trace is not None:
                trace.append({"tool": tool_name, "args": raw_args, "result": result})

            function_results_input.append({
                "type": "function_result",
                "name": tool_name,
                "call_id": fc_step.id,
                "result": [{"type": "text", "text": json.dumps(result)}],
            })

        interaction = _create_interaction_with_retry(
            model=MODEL_NAME,
            input=function_results_input,
            tools=TOOLS,
            previous_interaction_id=interaction.id,
            system_instruction=SYSTEM_INSTRUCTION,
        )

    # Exhausted max_rounds without a final text answer — surface this
    # instead of silently returning an empty string.
    return interaction.output_text or (
        "I wasn't able to reach a final answer after several tool calls. "
        "Please try rephrasing the question."
    )