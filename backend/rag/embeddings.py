"""
Shared embedding model for the query side of RAG retrieval.
Must use the same model as the ingestion pipeline
(scrape_terms_and_conditions.py) so query embeddings and
stored chunk embeddings live in the same vector space.
"""
from sentence_transformers import SentenceTransformer

EMBEDDING_MODEL_NAME = "all-MiniLM-L6-v2"

_model = None


def get_embedding_model():
    global _model
    if _model is None:
        _model = SentenceTransformer(EMBEDDING_MODEL_NAME)
    return _model


def embed_text(text: str) -> list[float]:
    model = get_embedding_model()
    return model.encode([text], show_progress_bar=False)[0].tolist()