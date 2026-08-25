# Production RAG — from scratch

A learning build of a **production** Retrieval-Augmented Generation system — built one
component at a time, minimal libraries, then run as containerized microservices with real
monitoring. The goal isn't "RAG works in a notebook"; it's *operating* a RAG pipeline the way
a platform team would.

**Method:** one box at a time — understand the concept → why prod cares → write it → run it on
real data → only then move on. Prove it small, then productionise and scale.

---

## Phases

Each phase is a shippable milestone (and a video). The repo currently reflects **Phase 1**.

### ▶ Phase 1 — Build the complete RAG, small scale · **current** ✅
The whole pipeline, end to end, on ~30 mixed-format documents, running as containers.
- **Offline (build the index):** ingest → parse → chunk → embed → index (FAISS)
- **Online (answer a question):** retrieve → generate a **grounded, cited** answer with a local LLM
- **Operate it:** Docker Compose microservices, **Prometheus + Grafana** dashboards, and an
  adversarial **chaos / stress test** that shows how it fails on messy input
- *Status: built & running — this repo.*

### Phase 2 — Productionise the compute · next ⬜
- Move generation onto a **GPU** (RunPod) and swap the small demo model for a real one
- Turn ~40 s CPU answers into production latency
- *The bottleneck is the online generator — this phase fixes it.*

### Phase 3 — Scale the pipeline ⬜
- Batch / parallel **embedding on GPU**, **incremental** indexing (no full rebuilds)
- Swap the exact FAISS index for **ANN** (HNSW / IVF) with measured recall; shard toward millions of docs

### Phase 4 — Quality & reliability ⬜
- **Reranking** for sharper retrieval
- An **evaluation harness** (retrieval + answer quality) wired in as a **CI gate**
- **Hardening** guardrails from the chaos findings; **alerting** on SLOs

---

## Architecture (Phase 1)

```mermaid
flowchart LR
  subgraph OFF["Offline · build the index (batch)"]
    A[ingest] --> B[parse] --> C[chunk] --> D[embed] --> E[index]
  end
  E --> S[("Vector store<br/>FAISS + metadata")]
  subgraph ON["Online · answer a question (service)"]
    Q([question]) --> R[retrieve] --> G["generate<br/>grounded + cited"] --> ANS([answer + sources])
  end
  S --> R
```

Offline stages run as **batch jobs** that finish and exit; the query service **stays up**. A
vector store is two things — a **FAISS index** (finds fast) plus a **metadata sidecar** (turns a
row number back into real text + its source document).

---

## Quickstart

**A) Plain Python — build the pipeline and inspect every stage**
```bash
python run.py setup      # once: create .venv + install deps
python run.py offline    # build the index: ingest → parse → chunk → embed → index
python run.py inspect    # show each stage's output + what it hands to the next
python ask.py            # ask your documents anything (grounded, cited answers)
```

**B) Containers — the full stack with monitoring**
```bash
cd deploy
docker compose up --build -d                        # pipeline + query service + Prometheus + Grafana
docker compose logs ingest parse chunk embed index  # per-stage metric lines
curl 'http://localhost:8000/answer?q=what+is+rag'   # full RAG: grounded, cited answer
docker compose --profile chaos run --rm stress      # break it on purpose
```
- Grafana → http://localhost:3000  ·  Prometheus → http://localhost:9090  ·  API → http://localhost:8000
- See [deploy/README.md](deploy/README.md) for the full container walkthrough and metrics reference.

---

## Corpus
Mixed formats on purpose, to mimic a real, messy knowledge base:
- **PDF** — arXiv papers (columns, tables, math)
- **HTML** — Wikipedia articles (nested structure, tables)
- **TXT** — Project Gutenberg books (long-form prose, encoding quirks)

## Stack
Python 3.13, minimal libraries. Local / open-source embeddings + LLM (no API keys). FAISS for
the index; FastAPI + Prometheus + Grafana + Docker Compose for the served, observable stack.

## Layout
```
config.py                  all paths + settings (single source of truth)
run.py                     run any stage locally; `python run.py` lists commands
ask.py                     ask your documents (retrieve → grounded, cited answer)
src/ingest/                download.py, parse.py            (see its README.md)
src/chunk/                 chunker.py                       (see its README.md)
src/embed/                 embed.py                         (see its README.md)
src/store/                 build_index.py, vector_store.py  (see its README.md)
src/generate/              generate.py — the LLM answer step
deploy/                    Docker Compose stack: Dockerfile, run_stage.py, query_service.py,
                           prometheus/, grafana/  (see its README.md)
stress/                    adversarial corpus + chaos test  (see its README.md)
tools/show_pipeline.py     inspector: per-stage output + handoffs
docs/                      walkthrough.md, prod-concepts.md
```

See [docs/walkthrough.md](docs/walkthrough.md) for the narrative and the *why* behind each box,
and [docs/prod-concepts.md](docs/prod-concepts.md) for the running log of production concepts.
