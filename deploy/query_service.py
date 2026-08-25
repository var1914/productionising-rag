#!/usr/bin/env python3
"""
The ONLINE side as a long-running microservice.

Unlike the offline stages (batch, push metrics), this service stays up and is
*scraped* by Prometheus at /metrics. Two endpoints:
  * /query  — retrieval only: the nearest chunks (fast).
  * /answer — full RAG: retrieve + a local LLM writes a grounded, cited answer.

Runs inside Linux — so the macOS-specific faiss/torch/xet crashes never happen here;
that's the whole point of shipping this as a container.

    curl 'http://localhost:8000/query?q=how+does+self-attention+work&k=3'
    curl 'http://localhost:8000/answer?q=what+is+retrieval+augmented+generation'
"""
import sys
import time

sys.path.insert(0, "/app")
from fastapi import FastAPI, HTTPException, Response  # noqa: E402
from prometheus_client import (  # noqa: E402
    Counter, Histogram, generate_latest, CONTENT_TYPE_LATEST)

app = FastAPI(title="RAG Query API")
_rag = None   # RAGGenerator: holds the index (ready at startup) + the LLM (lazy on first /answer)

# retrieval metrics
QREQS = Counter("rag_query_requests_total", "Retrieval requests", ["status"])
QLAT = Histogram("rag_query_latency_seconds", "Retrieval latency (embed + search)",
                 buckets=(.005, .01, .025, .05, .1, .25, .5, 1, 2))
# generation metrics (generation is slow → wider buckets)
AREQS = Counter("rag_answer_requests_total", "Answer (RAG) requests", ["status"])
ALAT = Histogram("rag_answer_latency_seconds", "Answer latency (retrieve + generate)",
                 buckets=(.5, 1, 2, 5, 10, 20, 30, 60, 120))


@app.on_event("startup")
def _load():
    global _rag
    from src.generate.generate import RAGGenerator
    _rag = RAGGenerator()          # loads the vector store now; the LLM loads on first /answer


@app.get("/health")
def health():
    return {"ready": _rag is not None,
            "llm_loaded": _rag is not None and _rag._model is not None}


@app.get("/query")
def query(q: str, k: int = 5):
    if _rag is None:
        raise HTTPException(503, "index not loaded yet")
    t = time.time()
    try:
        hits = _rag.store.search(q, k)
    except Exception:
        QREQS.labels("error").inc()
        raise
    QLAT.observe(time.time() - t)
    QREQS.labels("ok").inc()
    return {"query": q, "k": k, "hits": [
        {"rank": h.rank, "score": round(h.score, 4), "doc_id": h.doc_id,
         "chunk_id": h.chunk_id, "text": h.text[:240]} for h in hits]}


@app.get("/answer")
def answer(q: str, k: int = 5):
    if _rag is None:
        raise HTTPException(503, "index not loaded yet")
    t = time.time()
    try:
        ans = _rag.answer(q, k)     # first call also downloads/loads the LLM
    except Exception:
        AREQS.labels("error").inc()
        raise
    ALAT.observe(time.time() - t)
    AREQS.labels("ok").inc()
    return {"question": ans.question, "answer": ans.answer, "sources": ans.sources}


@app.get("/metrics")
def metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
