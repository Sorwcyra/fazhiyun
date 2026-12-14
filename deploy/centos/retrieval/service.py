"""CPU embedding and reranking endpoints for the local knowledge base."""

from math import exp
from threading import Lock

from fastapi import FastAPI, HTTPException
from fastembed import TextEmbedding
from fastembed.rerank.cross_encoder import TextCrossEncoder
from pydantic import BaseModel, Field

EMBEDDING_MODEL = "BAAI/bge-small-zh-v1.5"
RERANKER_MODEL = "BAAI/bge-reranker-v2-m3"
RERANKER_VARIANT = "BAAI/bge-reranker-v2-m3-int8"
app = FastAPI(title="法智云检索模型")
lock = Lock()
embedding_model = None
reranker_model = None


class EmbeddingRequest(BaseModel):
    model: str
    input: list[str] = Field(min_length=1, max_length=64)


class RerankRequest(BaseModel):
    model: str
    query: str = Field(min_length=1)
    documents: list[str] = Field(min_length=1, max_length=64)
    top_n: int = Field(default=64, ge=1, le=64)


@app.get("/health")
def health():
    return {
        "embedding_loaded": embedding_model is not None,
        "reranker_loaded": reranker_model is not None,
        "reranker_variant": RERANKER_VARIANT,
    }


@app.post("/v1/embeddings")
def embed(request: EmbeddingRequest):
    global embedding_model
    if request.model != EMBEDDING_MODEL:
        raise HTTPException(404, "Unsupported embedding model")
    with lock:
        if embedding_model is None:
            embedding_model = TextEmbedding(model_name=EMBEDDING_MODEL, threads=2)
        vectors = list(embedding_model.embed(request.input, batch_size=8))
    return {
        "object": "list",
        "model": request.model,
        "data": [
            {"object": "embedding", "index": index, "embedding": vector.tolist()}
            for index, vector in enumerate(vectors)
        ],
    }


@app.post("/v1/rerank")
def rerank(request: RerankRequest):
    global reranker_model
    if request.model != RERANKER_MODEL:
        raise HTTPException(404, "Unsupported reranking model")
    with lock:
        if reranker_model is None:
            reranker_model = TextCrossEncoder(model_name=RERANKER_VARIANT, threads=2)
        scores = list(reranker_model.rerank(request.query, request.documents, batch_size=4))
    ranked = sorted(enumerate(scores), key=lambda item: item[1], reverse=True)
    return {
        "results": [
            {"index": index, "relevance_score": 1 / (1 + exp(-max(-60, min(60, float(score)))))}
            for index, score in ranked[:request.top_n]
        ]
    }
