# Production RAG — from scratch

A learning replica of a production Retrieval-Augmented Generation pipeline.
Built one component at a time, minimal libraries, so every piece is understood.

## Our method
One box at a time. For each: understand the concept → why prod cares → write code →
run it on real data → only then move on. Prove it small, then scale to 10k+ docs.

## Roadmap
| # | Stage | Half | Status |
|---|-------|------|--------|
| 1 | Dataset: get mixed real docs locally | setup   | ✅ done (28 docs) |
| 2 | Parsing / text extraction            | offline | ✅ done |
| 3 | Chunking                             | offline | ✅ done (6,700 chunks) |
| 4 | Embeddings (chunks → vectors)        | offline | ✅ done (6700×384) |
| 5 | Vector store (FAISS flat index)      | offline | ✅ done, validated vs brute-force |
| 6 | Retrieval                            | online  | 🔨 next |
| 7 | Re-ranking                           | online  | ⬜ |
| 8 | Prompt assembly + generation         | online  | ⬜ |
| 9 | Evaluation                           | prod    | ⬜ |

## Quickstart — run it and see every stage
Just plain Python — one runner, [run.py](run.py):
```bash
python run.py setup      # once: create .venv + install deps (all caches on external disk)
python run.py offline    # run the whole build: ingest → parse → chunk → embed → index
python run.py inspect    # show each stage's output + what it hands to the next step
python run.py demo       # run a sample semantic search against the store
python run.py            # list all commands
```
Every stage is also runnable on its own: `python run.py ingest | parse | chunk | embed | index`.
Re-running is safe (idempotent). `python run.py inspect`
([tools/show_pipeline.py](tools/show_pipeline.py)) is the best way to *see* the data
flow — it prints a real sample record per stage and the exact field passed onward.

See [docs/walkthrough.md](docs/walkthrough.md) for the narrative + why, and
[docs/system-design.html](docs/system-design.html) for the architecture diagram.

## Corpus
Mixed formats to mimic a real, messy knowledge base:
- **PDF**  — arXiv papers (columns, tables, math)
- **HTML** — Wikipedia articles (nested structure, tables)
- **TXT**  — Project Gutenberg books (long-form prose, encoding quirks)

## Stack
Python 3.13, minimal libs. Local/open-source embeddings + LLM (no API keys).

## Layout
```
config.py                  all paths + settings (single source of truth)
run.py                     run any stage; `python run.py` lists commands
src/ingest/                Step 1-2  download.py, parse.py    (see its README.md)
src/chunk/                 Step 3    chunker.py               (see its README.md)
src/embed/                 Step 4    embed.py                 (see its README.md)
src/store/                 Step 5    build_index.py, vector_store.py  (see its README.md)
tools/show_pipeline.py     inspector: per-stage output + handoffs
data/raw/{pdf,html,txt}/   raw downloaded files
data/manifest.jsonl        provenance: what we have, where it came from
data/parsed/ parsed.jsonl  Step 2 output (clean text)
data/chunks.jsonl          Step 3 output
data/embeddings.npy        Step 4 output (+ embedding_ids.json)
data/faiss.index           Step 5 output (the vector store)
docs/                      walkthrough.md, prod-concepts.md, *.html diagrams
```
