# `src/embed/` — Stage 4: Embeddings

**One-liner:** turn each chunk into a vector so *"is this relevant?"* becomes *"are these
two points close?"* — a geometry question answerable in milliseconds. This is the stage
that makes retrieval semantic instead of lexical.

| Module | Input | Output |
|--------|-------|--------|
| `embed.py` | `data/chunks.jsonl` | `data/embeddings.npy` (6700×384 f32) + `data/embedding_ids.json` |

---

## Contract / schema
- **`embeddings.npy`** — dense `float32` matrix, shape `(n_chunks, EMBED_DIM=384)`,
  **L2-normalized** (‖v‖≈1).
- **`embedding_ids.json`** — `list[str]`; `ids[i]` is the `chunk_id` of matrix **row `i`**.
- **The critical invariant:** `embeddings[i]` ↔ `ids[i]` ↔ `chunks.jsonl[chunk_id]`.
  This row alignment **is the provenance** — there is no foreign key, just position.
  Any reorder/filter that touches one array must touch all three.

## Design decisions (why)
- **Local model** (`sentence-transformers/all-MiniLM-L6-v2`, 384-dim, ~90MB). No API keys,
  zero marginal cost, reproducible. Small + fast enough for CPU.
- **`normalize_embeddings=True`.** Unit vectors make cosine similarity ≡ dot product, which
  lets Stage 5 use a plain inner-product index (`IndexFlatIP`) — simpler and faster.
- **Dense `.npy` + sidecar ids** (not a DB). Transparent, memory-mappable, and forces the
  alignment discipline to be explicit rather than hidden behind an ORM.
- **Batch encode** (`batch_size=64`) with progress — the compute-heavy stage; batching keeps
  the model's forward passes saturated.

## The two rules ML engineers break and regret
1. **Symmetry:** the model that embeds the *corpus* MUST embed the *query* (Stage 5 reuses
   `EMBED_MODEL`). Different model or different normalization ⇒ different vector space ⇒
   garbage retrieval that still "runs."
2. **Normalization consistency:** if you normalize here, normalize the query too, and use an
   inner-product metric. Mixing normalized/unnormalized silently corrupts scores.

## Failure modes & edge cases
- **Truncation:** MiniLM has a 256-token max; chunks longer than that are silently truncated
  by the tokenizer. Our ~1000-char chunks (~250 tok) sit near that limit — a real reason to
  move Stage 3 to token-based sizing.
- **OOM / throughput:** batch size × seq length drives memory. On GPU, raise batch size; on
  CPU it's latency-bound.
- **Model/version drift:** upgrading the model changes every vector → the whole index must be
  rebuilt. Treat the model id + version as part of the data contract.

## Scale & resource characteristics
- Throughput here: 6,700 chunks in ~93s on CPU (~72 chunks/s). Linear in chunk count.
- Output size: `n × dim × 4 bytes` (10.3 MB here; 384-dim is deliberately compact).
- **Ops hygiene we applied:** model weights default to `~/.cache` (the near-full Mac disk).
  We set `HF_HOME`/`TMPDIR` to the external drive **before importing** the library so 87MB
  of weights + torch never touch the system disk. Know where every heavy byte lands.

## To production (platform-eng checklist)
- **Dedicated embedding service / batch job** on GPU; decouple from the online path.
- **Idempotent, incremental:** cache embeddings keyed by `hash(text) + model_version`; only
  re-embed changed chunks. (Currently we re-embed everything — fine at 6,700, not at 10M.)
- **Backpressure & retries** for a hosted model; **quantization** (fp16/int8) for footprint.
- **Store `model_id`, `dim`, `normalized`, `created_at`** alongside the matrix for lineage.
- **Metrics:** embed throughput, batch latency, truncation rate, ‖v‖ sanity (should ≈1),
  NaN/zero-vector count.

## Run
```bash
python run.py embed
python run.py inspect   # prints matrix shape, a row↔chunk_id mapping, ‖v‖≈1 check
```
