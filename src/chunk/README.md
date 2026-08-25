# `src/chunk/` — Stage 3: Chunking

**One-liner:** split parsed documents into the retrievable unit. **This is the
highest-leverage decision in the pipeline** — the chunk is what gets embedded, retrieved,
and shown to the LLM, so its size and boundaries cap the quality of *everything* downstream.

| Module | Input | Output |
|--------|-------|--------|
| `chunker.py` | `data/parsed/*.txt` (via `parsed.jsonl`) | `data/chunks.jsonl` (6,700 records) |

---

## Contract / schema
```json
{"chunk_id":"arxiv_1706.03762::0004","doc_id":"arxiv_1706.03762",
 "format":"pdf","chunk_index":4,"n_chars":968,"text":"parallelization within…"}
```
- `chunk_id = f"{doc_id}::{index:04d}"` — stable, sortable, and **carries provenance**.
- Invariant: chunks of a doc are contiguous in `chunk_index` and reconstruct the doc
  (minus intentional overlap).

## Algorithm (what the code does)
1. `split_paragraphs()` — break text on blank lines (semantic units).
2. `hard_wrap()` — any paragraph > `CHUNK_SIZE` is cut on sentence boundaries, falling
   back to a raw character cut for pathological single sentences.
3. `chunk_text()` — **greedily pack** paragraphs until adding the next would exceed
   `CHUNK_SIZE`, then emit; seed the next chunk with the trailing `CHUNK_OVERLAP` chars of
   the previous one (snapped to a space) so ideas spanning a boundary survive in both.

## Knobs (`config.py`)
| Param | Value | Effect if too **high** | Effect if too **low** |
|-------|-------|------------------------|-----------------------|
| `CHUNK_SIZE` | 1000 chars (~250 tok) | blurry multi-topic embeddings, irrelevant text in context, wasted LLM tokens | fragments lose the context that makes them answerable |
| `CHUNK_OVERLAP` | 150 chars | storage/compute bloat, duplicate hits | ideas severed at boundaries → recall misses |

> **Units caveat for ML eng:** we chunk in **characters** now for simplicity. The unit
> that actually matters is **tokens** (the embedding model's real limit). `chars/4` is a
> rough proxy; switch to the model's tokenizer before you trust the size (see Stage 4).

## Design decisions (why)
- **Boundary-aware, not fixed-window.** Cutting on paragraph→sentence boundaries keeps each
  chunk coherent; a naive `text[i:i+N]` slices mid-sentence and pollutes embeddings.
- **Overlap as recall insurance.** Verified empirically: a sentence at a cut appears in both
  neighbors, so a query matching it retrieves regardless of which side it lands on.
- **Provenance-first.** Every chunk knows its `doc_id`/`index` so a retrieved hit is always
  traceable to a source location — non-negotiable for debuggability and citations.

## Failure modes & edge cases
- **Chunk-count skew.** *Moby Dick* → 1,761 chunks vs the RAG article → 23. A brute-force
  top-k then over-represents long docs (**retrieval fairness / popularity bias**). Mitigations
  later: per-doc caps, MMR diversity, or score normalization.
- **Structure blindness.** Tables, code blocks, and math get split like prose; a table row
  can be severed from its header. Structure-aware chunking is the prod upgrade.
- **Garbage-in.** Stage-2 artifacts (license preambles, `[1]` markers) become chunk text and
  get embedded verbatim.

## Scale characteristics
- O(total_chars), single pass, streaming-friendly, trivially parallel per doc. Cheap —
  6,700 chunks in well under a second. Not a bottleneck; correctness > speed here.

## To production (platform-eng checklist)
- **Make size/overlap eval-driven, not guessed.** Sweep them and pick by retrieval@k on a
  labeled set — this folder's params are the single biggest quality lever, so tune them last
  with data, not vibes.
- **Token-aware + structure-aware** splitting (respect headings, keep tables/code atomic).
- **Chunk-schema versioning:** bump a `chunk_strategy` field so re-chunking invalidates the
  right downstream embeddings for incremental re-index.
- **Metrics:** chunk-size distribution, chunks/doc, % chunks hitting the hard-cut fallback,
  overlap ratio.

## Run
```bash
python run.py chunk
python run.py inspect   # shows a sample chunk + the handoff to embedding
```
