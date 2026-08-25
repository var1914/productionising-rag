# `src/ingest/` — Stages 1–2: Acquisition & Parsing

**Owner surface:** the boundary between the outside world and your pipeline. Everything
downstream inherits the quality, coverage, and provenance decided here. If retrieval is
wrong six stages later, the root cause is very often in this folder.

| Module | Stage | Input | Output |
|--------|-------|-------|--------|
| `download.py` | 1 · Acquire | source URLs (hardcoded seed list) | `data/raw/{pdf,html,txt}/`, `data/manifest.jsonl` |
| `parse.py`    | 2 · Parse   | `data/manifest.jsonl` + raw files | `data/parsed/*.txt`, `data/parsed.jsonl` |

---

## Stage 1 — `download.py`

### Contract
- **In:** `ARXIV / WIKI / GUTENBERG` id lists → `build_targets()` → `(doc_id, fmt, url, dest)`.
- **Out (`manifest.jsonl`, one JSON/line):**
  ```json
  {"doc_id":"arxiv_1706.03762","format":"pdf","source_url":"https://…","local_path":"data/raw/pdf/…","bytes":2215244}
  ```
- **Invariant:** a row exists **iff** the file is on disk with `size > 0`. Failures are
  logged and *excluded* from the manifest — the manifest is the honest inventory.

### Design decisions (why)
- **Mixed formats on purpose.** PDF/HTML/TXT exercise three different failure surfaces so
  we hit real extraction problems at small scale, not in prod.
- **`doc_id` is the primary key** carried through *every* downstream stage
  (`doc_id → chunk_id → embedding row → retrieved hit`). This is the spine of provenance.
- **Stdlib-only** (`urllib`) — the acquisition layer shouldn't drag in heavy deps.

### Failure modes & how they're handled
| Mode | Handling | Prod gap to close |
|------|----------|-------------------|
| Transient network / rate-limit | `fetch()` retries `2×` with linear backoff | jittered exponential backoff; per-host rate limiting |
| Permanent failure (dead URL) | logged `FAIL`, skipped, run continues (**fault tolerance**) | dead-letter list + alert on failure-rate SLO |
| Re-run | skips existing non-empty files (**idempotency**) | key on **content hash**, not existence, to detect upstream changes |
| Crash mid-run | manifest rewritten wholesale at end → risk of truncation | write to temp + atomic rename; or append-only per-doc records |

### Scale characteristics
- Serial, I/O-bound; wall-clock ≈ Σ download latency. At 10k+ docs this is the first thing
  to parallelize (thread/async pool, bounded concurrency per host).
- Memory: reads each file fully into RAM before writing — fine for docs, **not** for
  multi-GB files; stream to disk at scale.

### What a platform engineer should monitor
`fetch_success_rate`, `bytes_ingested`, p50/p99 fetch latency, per-source failure counts,
corpus size drift (sudden shrink = upstream breakage).

---

## Stage 2 — `parse.py`

### Contract
- **In:** each manifest row → dispatch by `format` to `EXTRACTORS[fmt]`.
- **Out (`parsed.jsonl`):** `{"doc_id","format","parsed_path","char_count"}` + a
  `data/parsed/<doc_id>.txt` of clean UTF-8 text.
- **Invariant:** row order and `doc_id` preserved from Stage 1; text is plain (no markup).

### Design decisions (why)
- **One extractor per format** — `pypdf` (PDF), `BeautifulSoup/lxml` (HTML strip to
  `#mw-content-text`), regex marker-strip (Gutenberg TXT). A polymorphic dispatch keeps
  the driver format-agnostic.
- **`char_count < 200 ⇒ EMPTY?` flag.** Cheap guard against the classic *scanned-PDF /
  no-text-layer* silent failure. It's a heuristic, not a guarantee (see below).
- **Deliberately imperfect cleaning.** We don't strip every citation marker / running
  header. Rationale: **don't optimize what you can't measure** — the eval harness (later)
  decides whether these artifacts hurt answers.

### Failure modes & edge cases (the important part for ML eng)
- **Silent failures are the real risk.** A parse can "succeed" (no exception, plausible
  length) yet emit garbage. We hit this live: the Gutenberg header-strip regex missed
  *Sherlock Holmes* because a long title wrapped the `*** START ***` marker onto a second
  line → license boilerplate leaked into "clean" text. Fix was `re.DOTALL`. **Lesson: the
  `char_count` guard would never have caught it — only reading the data did.**
- **Known residual artifacts:** arXiv PDFs still carry a Google/arXiv license preamble at
  the top and interleave page numbers / figure captions; HTML leaves `[1]` citation
  markers and fragments sentences across lines. Documented, not yet cleaned.
- **Per-doc exceptions are caught** — one unparseable file doesn't kill the batch.

### Scale characteristics
- CPU-bound, embarrassingly parallel (per-doc). Map over a process pool at scale.
- `pypdf` is pure-Python and slow on large PDFs; consider `pymupdf` for throughput.

### To production (platform-eng checklist)
- **Data-quality validation as code:** assert `"PROJECT GUTENBERG LICENSE" not in text`,
  language/encoding checks, min/max length distributions, % non-ASCII. Fail loudly.
- **Versioned extractors:** record which parser+version produced each doc (parsers change;
  outputs must be reproducible/diffable).
- **Sampling dashboard:** surface N random parsed docs per run for human eyeball — the only
  reliable defense against silent failures.
- **Metrics:** `parse_empty_rate`, char-count histogram per format, extractor error rate.

### Run
```bash
python run.py ingest   # stage 1
python run.py parse    # stage 2
python run.py inspect  # see samples + handoffs
```
