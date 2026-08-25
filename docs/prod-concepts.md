# Production Concepts Log

Running notebook of production ideas we hit while building, one entry each.
Format per concept: **what it is → why prod cares → where we used it → how to level it up**.

> Add to this after every step. When you interview or design a real system,
> this file is your cheat sheet.

---

## From Step 1 — Dataset acquisition

### 1. Fault tolerance
- **What:** One failing input must not kill the whole run. Log the failure, keep going.
- **Why prod cares:** At scale, *something always fails* — a dead URL, a corrupt file,
  a rate-limited host. A pipeline that crashes on the first error never finishes.
- **Where we used it:** `download.py` caught the 2 Gutenberg `RemoteDisconnected`
  errors, logged `FAIL`, and still delivered the other 28 docs.
- **Level up:** retry with exponential backoff, a "dead-letter" list of permanent
  failures to inspect later, alerting when failure rate crosses a threshold.

### 2. Provenance
- **What:** Record where every piece of data came from and how it flowed through the system.
- **Why prod cares:** When a RAG answer is wrong, you must trace it back:
  which chunk → which document → which source. No provenance = no debugging, no trust.
- **Where we used it:** `data/manifest.jsonl` — one line per doc with id, format,
  source URL, local path, size.
- **Level up:** carry the doc_id through every later stage (chunk → embedding → answer)
  so the final answer can cite its exact source. Add ingestion timestamp + content hash.

### 3. Idempotency
- **What:** Running the same job twice produces the same result and does no duplicate work.
- **Why prod cares:** Jobs get retried, resumed, and re-run constantly. Non-idempotent
  jobs create duplicates (double-embedded chunks, inflated costs) or corrupt state.
- **Where we used it:** `download.py` skips files already on disk instead of re-fetching.
- **Level up:** key work by content hash so unchanged docs are skipped even if renamed;
  makes incremental re-indexing cheap when only a few docs change.

---

## From Step 2 — Parsing

### 4. Silent failures & data validation
- **What:** A stage that "succeeds" (no error, plausible output) but produces subtly
  wrong data. Far more dangerous than a loud crash.
- **Why prod cares:** Bad data flows downstream unnoticed and quietly poisons retrieval
  quality. You only find out when answers are wrong — and by then it's hard to trace.
- **Where we hit it:** The Gutenberg header-strip regex silently failed on *Sherlock
  Holmes* (marker wrapped onto a second line). No crash, `char_count` looked normal —
  the license header just leaked into "clean" text. Caught only by eyeballing output.
- **Level up:** validation checks that assert data-quality invariants (e.g. "parsed text
  must not contain 'PROJECT GUTENBERG LICENSE'"), sample-and-inspect dashboards, and
  treating parser heuristics as fallible — expect format variance (wrapped markers,
  scanned PDFs, tag soup).

## From Step 3 — Chunking

### 5. Chunking is the highest-leverage decision in the pipeline
- **The one-liner:** *Chunks too big → retrieval drowns in irrelevant text.
  Chunks too small → you lose the context that makes an answer correct.*
- **What:** How you split documents into retrievable pieces. The chunk is the unit
  that gets embedded, retrieved, and fed to the LLM — so its size and boundaries
  cap the quality of everything downstream.
- **Why prod cares:** You can have a perfect embedding model and a perfect LLM and
  still get bad answers purely because of bad chunks. It's the cheapest thing to get
  wrong and one of the highest-impact things to get right. Most "our RAG is bad"
  problems trace back here, not to the model.
- **The two knobs:**
  - **Chunk size** — the topical focus of each embedding. Big = blurry/multi-topic
    vector that matches everything weakly. Small = sharp but context-starved.
  - **Overlap** — text repeated between neighbors so an idea spanning a boundary
    survives in both chunks and can always be retrieved.
- **The principle:** cut on natural boundaries (paragraph → sentence → hard cut as
  last resort), never blindly mid-word, so every chunk reads as a coherent unit.
- **Where we used it:** `chunker.py`, 1000-char target / 150-char overlap →
  6,700 chunks from 28 docs. Verified overlap by eye: a sentence straddling a cut
  appears in both neighboring chunks.
- **Level up:** measure token counts against the embedding model's real limit;
  try semantic / structure-aware chunking (split on headings, keep tables whole);
  and — the prod discipline — let **evaluation** pick the size, don't guess it.

## From Step 4 — Embeddings

### 6. Embeddings turn meaning into geometry
- **The one-liner:** *An embedding turns text into a point in space, so "is this
  relevant?" becomes "are these two points close?" — which a computer answers instantly.*
- **What:** A model maps each chunk to a fixed-length vector (here 384 numbers) such
  that similar meaning ⇒ nearby vectors. Search by meaning, not keywords.
- **Why prod cares:** This is what makes RAG "smart." A user asking "how does
  self-attention work" finds the right passage even if it never uses those exact words.
  Keyword search can't do that; embeddings can.
- **Where we used it:** `embed.py` with local `all-MiniLM-L6-v2` → a (6700, 384) matrix.
  Sanity-checked: the self-attention query pulled the Transformer article + the original
  Attention paper, none of which repeated the query's wording.
- **Two details that matter in prod:**
  - **Normalize the vectors** (unit length) so cosine similarity == a plain dot product —
    faster search, simpler code.
  - **Vectors ↔ ids alignment IS the provenance.** Row *i* of the matrix must map to
    chunk *i*'s id, forever. Lose the alignment and every search result is mislabeled.
- **Level up:** bigger/better models trade quality for cost & speed; the embedding model
  used to index MUST also be used to embed queries (same space), or retrieval is garbage.

### 7. Keep heavy artifacts off constrained resources (ops hygiene)
- **What:** Model weights, caches, and temp files default to hidden locations
  (`~/.cache`, pip cache, `/tmp`). At scale those quietly fill a disk and break the box.
- **Why prod cares:** "It worked on my machine until the disk filled" is a real outage
  class. Know where every heavy byte lands and put it somewhere with room and a lifecycle.
- **Where we hit it:** Mac disk had only 28GB free; we redirected HF model cache
  (`HF_HOME`), pip cache, and TMPDIR to the 900GB external drive *before* importing the
  library. 87MB of weights + torch all landed on the T7, zero on the system disk.
- **Level up:** pin cache dirs in config/env explicitly (never rely on defaults),
  set eviction/retention, and in containers mount a sized volume for model caches.

## From Step 5 — Vector store

### 8. The vector store = a search index + a metadata sidecar
- **The one-liner:** *The index finds fast; the sidecar remembers what was found.
  A vector DB returns row numbers — you still need a map back to real content.*
- **What:** FAISS holds the vectors and does nearest-neighbour search, returning row
  numbers + scores. A separate metadata store (our `embedding_ids.json` → `chunks.jsonl`)
  turns each row number back into "this chunk text, from this document."
- **Why prod cares:** People think "vector database" is the whole retrieval system. It
  isn't — half the system is the boring sidecar that preserves provenance and content.
  Get the alignment wrong and every result is confidently mislabeled.
- **Where we used it:** `IndexFlatIP` over 6,700 unit vectors (inner product == cosine),
  ~13ms/query (mostly the query-embed, not the search). `VectorStore.search()` returns
  `Hit(score, chunk_id, doc_id, text)`.

### 9. Exact vs approximate (ANN) — don't approximate before you must
- **The one-liner:** *Flat search is exact but checks everything; ANN skips most vectors
  for huge speed — at the cost of occasionally missing the true nearest. Pay that cost
  only when scale forces you to.*
- **What:** A "flat" index compares the query to all N vectors (exact). Approximate
  Nearest Neighbour indexes (IVF, HNSW) check only a fraction — massively faster at
  millions of vectors, but they can miss true matches (recall < 100%).
- **Why prod cares:** ANN is the headline feature of vector DBs, but it trades away
  correctness. At 6,700 vectors exact search is ~13ms — adding ANN here would *lose*
  recall to solve a speed problem we don't have. Premature approximation is a real
  anti-pattern.
- **Where we used it:** we deliberately chose the EXACT `IndexFlatIP` and **validated it
  against the numpy brute-force baseline** (all queries matched). The ANN upgrade is a
  measured swap for later, when N and query volume actually demand it.
- **Level up:** at scale, swap to `IndexHNSWFlat`/`IndexIVFFlat`, then measure recall@k
  vs the flat baseline so you know exactly what accuracy you traded for speed.

### 10. Validate new infra against a known-correct baseline
- **What:** When you introduce a faster/fancier component, prove it agrees with a simple
  reference implementation before trusting it.
- **Why prod cares:** Fast-but-wrong is worse than slow-but-right, and silently so.
- **Where we used it:** FAISS flat top-k == numpy `argsort` top-k on every test query
  before we built anything on top of the store.

## Format failure modes we observed (reference)
- **PDF:** page numbers, running headers, and figure captions interleave into the body
  text; license lines land at the top. Tables & math scramble worst. (pypdf keeps rough
  reading order but mixes in this furniture.)
- **HTML:** over-fragmentation — inline tags split sentences across many short lines, and
  citation markers (`[1]`, `[2]`) become standalone noise lines.
- **TXT:** boilerplate header/footer must be stripped; the marker heuristic is brittle.
