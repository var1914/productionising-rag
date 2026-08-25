"""
Step 5 — The vector store: query in, ranked chunks (with provenance) out.

Ties three aligned pieces together:
  * faiss.index      — the vectors + search
  * embedding_ids    — row i  -> chunk_id
  * chunks.jsonl     — chunk_id -> {text, doc_id, ...}

The query is embedded with the SAME model used to index (else it lands in a
different space and results are garbage). Reused by later steps (retrieve/generate).
"""
import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import config  # noqa: E402

os.environ.setdefault("HF_HOME", str(config.MODEL_CACHE))

import numpy as np   # noqa: E402
import faiss          # noqa: E402


@dataclass
class Hit:
    rank: int
    score: float
    chunk_id: str
    doc_id: str
    text: str


class VectorStore:
    def __init__(self):
        self.index = faiss.read_index(str(config.VECTOR_INDEX))
        self.ids = json.loads(config.EMBED_IDS.read_text())
        # chunk_id -> metadata, loaded once.
        self.meta = {}
        for line in config.CHUNKS.read_text().splitlines():
            if line.strip():
                r = json.loads(line)
                self.meta[r["chunk_id"]] = r
        self._model = None  # lazy — loading the embedder is the slow part

    @property
    def model(self):
        if self._model is None:
            from sentence_transformers import SentenceTransformer
            self._model = SentenceTransformer(
                config.EMBED_MODEL, cache_folder=str(config.MODEL_CACHE))
        return self._model

    def embed_query(self, query: str) -> np.ndarray:
        return self.model.encode(
            [query], normalize_embeddings=True).astype("float32")

    def search(self, query: str, k: int = 5) -> list[Hit]:
        qv = self.embed_query(query)
        scores, rows = self.index.search(qv, k)   # both shape (1, k)
        hits = []
        for rank, (row, score) in enumerate(zip(rows[0], scores[0]), 1):
            cid = self.ids[row]
            m = self.meta[cid]
            hits.append(Hit(rank, float(score), cid, m["doc_id"], m["text"]))
        return hits


if __name__ == "__main__":
    store = VectorStore()
    q = "How does the self-attention mechanism work in transformers?"
    print(f"QUERY: {q}\n")
    for h in store.search(q, k=5):
        snippet = " ".join(h.text.split())[:180]
        print(f"#{h.rank}  {h.score:.3f}  {h.doc_id}  [{h.chunk_id}]")
        print(f"     {snippet}…\n")
