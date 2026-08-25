# `src/store/` — Stage 5: Vector Store

**One-liner:** the searchable knowledge base where the offline and online pipelines meet.
A vector store is **two things**: an **index** (finds nearest neighbours fast) + a
**metadata sidecar** (turns a row number back into real text + its source). The DB is only
half the system.

| Module | Role | Input | Output |
|--------|------|-------|--------|
| `build_index.py` | offline: build & persist the index | `embeddings.npy` | `data/faiss.index` |
| `vector_store.py` | online: reusable `VectorStore.search()` | `faiss.index` + `embedding_ids.json` + `chunks.jsonl` | ranked `Hit`s |

---

## Contract / interface
```python
VectorStore().search(query: str, k: int = 5) -> list[Hit]
Hit(rank: int, score: float, chunk_id: str, doc_id: str, text: str)
```
- `score` = cosine similarity ∈ [-1, 1] (inner product of unit vectors); higher = closer.
- The store **joins three aligned sources**: FAISS returns `(score, row)` → `ids[row]` →
  `chunks.jsonl[chunk_id]` → text + `doc_id`. Lose the alignment and every hit is mislabeled.

## Design decisions (why)
- **FAISS, local.** Industry-standard ANN library, no server/API, runs on the external disk.
- **`IndexFlatIP` (exact) — chosen deliberately over ANN.** Flat = compares the query to
  *every* vector, so it's exact and mathematically identical to a numpy brute-force scan.
  At 6,700 vectors it's ~13 ms/query (mostly the query-embed). Adding an approximate index
  here would **trade away recall to fix a speed problem we don't have** — premature
  approximation is an anti-pattern.
- **Index / metadata split.** FAISS stores *only* vectors + does search. Content and
  provenance live in the sidecar (`chunks.jsonl`). This mirrors real systems (vectors in the
  ANN engine, metadata in a KV/SQL store) and keeps each swappable.
- **Lazy model load.** `VectorStore` loads the embedder only on first query — cheap to
  construct, so it's safe to import in tooling (`show_pipeline.py`) without paying for torch.

## Validation (why you can trust it)
We asserted **FAISS-flat top-k == numpy `argsort` top-k** on multiple queries before building
anything on top. *Fast-but-wrong infra is worse than slow-but-right, silently* — always
validate a new index against a known-correct baseline.

## Exact vs Approximate (the decision you'll revisit at scale)
| | Flat (`IndexFlatIP`) — now | ANN (`IndexHNSWFlat` / `IVFFlat`) — later |
|-|-----|-----|
| Recall | 100% (exact) | < 100%, tunable |
| Latency | O(N) per query | ~O(log N) / sublinear |
| When | ≤ ~10⁵–10⁶ vectors | millions+, high QPS |
| Cost of switch | — | one-line index swap + **measure recall@k vs flat** |

## Failure modes & edge cases
- **Query-model mismatch:** embedding the query with a different model/normalization than the
  corpus ⇒ meaningless neighbours. `VectorStore` reuses `config.EMBED_MODEL` to prevent this.
- **Alignment drift:** re-running embed without rebuilding the index (or vice-versa) desyncs
  rows ↔ ids. Rebuild both together; version them.
- **`k` too large / small:** small `k` misses relevant chunks; large `k` floods the LLM
  context with noise (tuned in retrieval, Stage 6).
- **Popularity bias:** long docs contribute many chunks → can dominate top-k (see chunk skew).

## Scale & resource characteristics
- `faiss.index` ≈ embeddings size (10.3 MB flat). Flat index memory = full matrix in RAM.
- ANN indexes trade extra memory (graph/lists) for speed; IVF needs a `train()` step.
- At high QPS, batch queries and/or move to a served vector DB (Qdrant/Milvus/pgvector).

## To production (platform-eng checklist)
- **Swap to ANN when N or QPS demands it**, then gate the change on a recall@k regression test.
- **Persistence & versioning:** tag the index with `model_id`, `dim`, `metric`, `built_at`,
  and the chunk-strategy version; keep index and sidecar in lockstep.
- **Metadata store:** replace the in-memory `chunks.jsonl` dict (loads all chunks into RAM)
  with a real KV/columnar store at scale.
- **Serving:** wrap `search()` behind an API with timeouts, concurrency limits, and metrics:
  `recall@k` (vs flat baseline), query p50/p99, `ntotal`, empty-result rate, score distribution.

## Run
```bash
python run.py index    # build data/faiss.index
python run.py demo     # sample semantic search
python run.py inspect  # index stats + a live query end-to-end
```
