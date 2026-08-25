# Building a Production RAG Pipeline — Walkthrough (Steps 1–5)

> **Audience:** you know *roughly* what RAG is ("retrieve relevant text, feed it to an
> LLM") but haven't built one end-to-end. This walks through what we built, the code,
> and — most importantly — *why* each choice was made.
>
> **Guiding principle:** **prove it on a small scale first, then scale the same code.**
> We built the whole pipeline on **28 documents / 6,700 chunks**. Every design decision
> is made with the 10k+ (and eventually millions) scale in mind, but validated cheaply
> first. See [Architecture diagram](architecture.html) for the visual.

---

## The one mental model: Offline vs Online

A RAG system is **two pipelines** that meet at the vector store:

- **Offline (indexing)** — done once (and on updates): take raw documents and turn them
  into a searchable index. *Slow, batch, run-it-and-forget.* **Steps 1–5 below.**
- **Online (query)** — done per user question: embed the question, retrieve the best
  chunks, feed them to an LLM, return an answer. *Fast, latency-sensitive.* **Steps 6+.**

Everything we've built so far is the **offline** half. It ends with a vector store that
the online half will query.

```
DOCUMENTS ─▶ parse ─▶ chunk ─▶ embed ─▶ [ VECTOR STORE ] ◀─ embed query ◀─ USER QUESTION
            └──────────── OFFLINE (build once) ──────────┘   └──── ONLINE (per query) ────┘
```

All paths are centralised in [`config.py`](../config.py) so every stage agrees on where
data lives — no hardcoded paths scattered across files.

---

## Step 1 — Get a real, messy dataset
**Code:** [`src/ingest/download.py`](../src/ingest/download.py) → **Output:** `data/raw/{pdf,html,txt}/`, `data/manifest.jsonl`

**What:** Download 28 real documents in **three formats on purpose** — arXiv PDFs,
Wikipedia HTML, Project Gutenberg TXT.

**Why this approach:** Toy tutorials use one clean `.txt` and hide every real problem.
Production ingestion deals with mixed formats, flaky sources, and partial failures. We
wanted those problems *now*, at small scale, where they're cheap to solve.

**What it taught us (and handled):**
- **Fault tolerance** — 2 of 30 downloads failed (Gutenberg rate-limiting). The run logged
  them and delivered the other 28 instead of crashing.
- **Provenance** — `manifest.jsonl` records every doc's id, format, source URL, and size.
  This is our source of truth; we never guess what's in the corpus.
- **Idempotency** — re-running skips files already on disk; only missing ones re-download.

---

## Step 2 — Parse each format into clean text
**Code:** [`src/ingest/parse.py`](../src/ingest/parse.py) → **Output:** `data/parsed/*.txt`, `data/parsed.jsonl`

**What:** One extractor per format — `pypdf` for PDFs, `BeautifulSoup` for HTML,
marker-stripping for Gutenberg TXT — all producing plain text.

**Why this approach:** The chunker/embedder downstream only understand plain text. A PDF
is binary; an HTML file is 90% tags and navigation. Each format has to be *decoded*, and
each one lies to you differently:
- **PDF** interleaves page numbers, headers, and figure captions into the body text.
- **HTML** fragments sentences across lines and leaves citation markers (`[1]`) as noise.
- **TXT** wraps the real content in a license header/footer.

**The lesson that mattered most — silent failures:** our Gutenberg header-stripper
*silently* failed on *Sherlock Holmes* because its title wrapped the marker onto a second
line. No crash, plausible output — the license text just leaked into "clean" data. We only
caught it by **reading the actual output**. Fix was one flag (`re.DOTALL`). Takeaway: the
dangerous bugs in data pipelines are the quiet ones; always eyeball your data.

**Deliberate non-goal:** we did *not* gold-plate the text (strip every citation bracket,
etc.). We noted the artifacts and moved on — because you shouldn't optimize what you can't
yet measure. Evaluation (a later step) will tell us if these actually hurt answers.

---

## Step 3 — Chunk the documents
**Code:** [`src/chunk/chunker.py`](../src/chunk/chunker.py) → **Output:** `data/chunks.jsonl` (6,700 chunks)

**What:** Split each document into ~1000-character pieces (`CHUNK_SIZE`) with 150-character
`CHUNK_OVERLAP`, cutting on paragraph → sentence boundaries.

**Why this approach — this is the highest-leverage decision in the whole pipeline:**
> Chunks too big → the embedding is "blurry" (many topics) and retrieval drowns in
> irrelevant text. Chunks too small → you retrieve a fragment with no context.

The chunk is the unit that gets embedded, retrieved, and shown to the LLM, so its size caps
the quality of *everything* downstream. Two knobs:
- **Size** = the topical focus of each vector.
- **Overlap** = insurance so an idea spanning a boundary survives in both neighbours (we
  verified this by eye: a sentence at a cut appears in both adjacent chunks).

Every chunk carries `doc_id` + `chunk_index`, so a retrieved chunk always traces back to
its source. (Note we saw *Moby Dick* alone make 1,761 chunks vs 23 for the RAG article —
that lopsidedness will matter for retrieval fairness later; we left it visible.)

---

## Step 4 — Embed the chunks
**Code:** [`src/embed/embed.py`](../src/embed/embed.py) → **Output:** `data/embeddings.npy` (6700×384), `data/embedding_ids.json`

**What:** Run every chunk through a **local** model (`all-MiniLM-L6-v2`, 384-dim) to get a
vector, producing a `(6700, 384)` matrix.

**Why this approach:**
- **An embedding turns meaning into geometry** — similar meaning ⇒ nearby vectors. That's
  what lets us search by *meaning* rather than keywords. We proved it: a query about
  "self-attention" retrieved the right passages *without sharing their exact words*.
- **Local, no API** — fits the "build it ourselves, no keys" goal and keeps costs at zero.
- **Normalized vectors** (unit length) so cosine similarity becomes a plain dot product —
  simpler, faster search later.
- **Vectors ↔ ids alignment IS the provenance** — row *i* of the matrix maps to
  `embedding_ids.json[i]`. Lose that alignment and every result is mislabeled.

**Ops lesson — keep heavy artifacts off a full disk:** model weights default to `~/.cache`
(the near-full Mac disk). We redirected `HF_HOME`, pip cache, and `TMPDIR` to the external
drive *before* importing the library. 87MB of weights landed on the T7, 0 on the system disk.

---

## Step 5 — Build the vector store
**Code:** [`src/store/build_index.py`](../src/store/build_index.py), [`src/store/vector_store.py`](../src/store/vector_store.py) → **Output:** `data/faiss.index`

**What:** Load the vectors into a **FAISS** `IndexFlatIP` and expose a reusable
`VectorStore.search(query, k)` that returns ranked `Hit(score, chunk_id, doc_id, text)`.

**Why FAISS (and why the *flat/exact* index):**
- FAISS is the industry-standard **local** ANN library — no server, no API.
- We chose `IndexFlatIP` (**exact**, checks every vector) on purpose. It's mathematically
  identical to a brute-force scan, so nothing is magic — and we **validated it against a
  numpy brute-force baseline** (every test query matched). Fast-but-wrong infra is worse
  than slow-but-right, so we proved agreement before building on it.
- At 6,700 vectors, exact search is **~13ms/query** (mostly the query-embed). Adding an
  approximate index here would *lose accuracy to fix a speed problem we don't have* —
  premature approximation is an anti-pattern.

**The pattern to remember — a vector store is *two* things:**
- the **index** (FAISS) that finds nearest neighbours and returns row numbers, and
- the **metadata sidecar** (`embedding_ids.json` → `chunks.jsonl`) that turns a row number
  back into real text + its source document.

"Vector database" is only half the system; the boring sidecar that preserves content and
provenance is the other half.

---

## The production scaling plan

The whole point of building small was to make scaling a *known* path, not a rewrite.
Same code, bigger inputs — here's what changes at each stage when we go to 10k+ docs:

| Stage | What we did (28 docs) | What changes at prod scale |
|-------|-----------------------|-----------------------------|
| **Ingest** | best-effort loop, 2 failures logged | retries + backoff, dead-letter queue, alert on failure-rate; incremental (hash-based) re-ingest |
| **Parse** | one extractor per format, eyeball output | data-quality **validation checks** (assert no license text leaked), sampling dashboards |
| **Chunk** | 1000-char / 150 overlap, guessed | let **evaluation** pick size/overlap; token-aware, structure-aware (split on headings) |
| **Embed** | local MiniLM, single machine, ~90s | batched on GPU / dedicated service; the index-time model **must** match the query-time model |
| **Store** | FAISS **flat/exact**, ~13ms | swap to **ANN** (`IndexHNSWFlat`/`IVF`) and **measure recall@k** vs the flat baseline; consider a served vector DB |
| **Everything** | paths in `config.py`, provenance carried through | config → env/secrets, observability, and an **eval harness** that gates changes |

**The discipline:** don't approximate before you must, don't optimize what you can't
measure, and let an evaluation harness — not vibes — drive tuning. Every decision above was
made small and cheap so that scaling is a dial we turn, not a system we rebuild.

---

## Where this is going next

- **Step 6 — Retrieval (online):** turn `search()` into a real retrieval step — take a
  question, fetch top-k chunks, assemble a clean **context** for the LLM.
- **Step 7 — Reranking:** a second, sharper pass to reorder the top candidates.
- **Step 8 — Generation:** feed context + question to a local LLM for a grounded, cited answer.
- **Step 9–10 — Evaluation:** measure retrieval + answer quality, then let it drive the
  tuning we deliberately deferred (chunk size, model choice, exact-vs-ANN).

Every production concept we hit is logged one-per-entry in
[`docs/prod-concepts.md`](prod-concepts.md) (10 so far).
