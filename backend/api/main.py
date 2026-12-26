from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from backend.llm.gemini_client import run_query

app = FastAPI(title="FD Rate Agent")

# Local dev: Streamlit runs on a different port, so CORS needs to be open.
# Tighten allow_origins before any real deployment.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["POST"],
    allow_headers=["*"],
)


class QueryRequest(BaseModel):
    question: str = Field(min_length=1, description="User's natural-language question")


class QueryResponse(BaseModel):
    answer: str


@app.post("/query", response_model=QueryResponse)
def query(req: QueryRequest) -> QueryResponse:
    try:
        answer = run_query(req.question)
    except Exception as e:
        # run_query already catches tool-level errors internally and hands
        # them back to Gemini as tool results. Anything raised up to here
        # is a genuine failure (quota exhaustion, network, auth) — surface
        # it as a 502 rather than a silent empty response.
        raise HTTPException(status_code=502, detail=str(e))
    return QueryResponse(answer=answer)


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}