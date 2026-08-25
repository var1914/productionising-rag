# `deploy/` — the pipeline as containers + Prometheus + Grafana

The same RAG pipeline, now as **microservices** with real observability. Offline
stages run as **ordered batch jobs** that push metrics to a **Pushgateway**; the
online **query-api** stays up and is scraped directly. **Prometheus** collects,
**Grafana** visualizes.

```
ingest → parse → chunk → embed → index      (batch jobs, run once, push metrics)
                                   │
                                   └── shared volume ──▶ query-api  (stays up, /metrics scraped)

        push ▼                                    ▲ scrape
        pushgateway ──────── scrape ──────── prometheus ──────── datasource ──────── grafana
```

## Why these choices (the MLOps reasoning)
- **Batch jobs + Pushgateway.** Offline stages run once and exit — you can't *scrape* a
  dead container, so each stage **pushes** its metrics as it finishes. The query service is
  long-running, so it's scraped normally. Two patterns, one dashboard.
- **One image, one container per stage.** Shared code = one image to build and patch; each
  stage is still its own container that fails/scales independently. Split into per-stage
  images later only if a stage's dependencies diverge.
- **Ordered DAG via `depends_on: service_completed_successfully`.** `parse` won't start
  until `ingest` exits 0 — a real pipeline, and if a stage fails the downstream stops
  (fault isolation you can see in `docker compose ps`).
- **Shared volumes.** `ragdata` carries each stage's output to the next; `hfcache` holds the
  embedding model so `embed` downloads it once and `query-api` reuses it.

## Prerequisite — move Docker's disk to the external drive
Docker's disk image defaults to the (near-full) Mac disk. Before running:
> Docker Desktop → **Settings → Resources → Advanced → "Disk image location"** →
> set to e.g. `/Volumes/T7Shield/docker` → **Apply & Restart**.
The torch-based image is several GB; keep it off the system disk (same rule as the rest of
this project). `docker builder prune` reclaims build cache if you need space fast.

## Run it
```bash
cd deploy
docker compose up --build          # builds image, runs the pipeline, starts monitoring
```
- **Grafana:**    http://localhost:3000  (dashboard "RAG Pipeline — Overview", anonymous admin)
- **Prometheus:** http://localhost:9090
- **Pushgateway:** http://localhost:9091  (see the raw pushed metrics)
- **Query API:**  http://localhost:8000/health

The offline jobs run in order and exit; `query-api` comes up once `index` finishes.

## See the real logs
```bash
docker compose logs -f              # everything, interleaved
docker compose logs -f embed        # one stage (watch the model download + throughput)
docker compose ps                   # DAG state: which stages completed / failed
```
Each stage logs `[stage] starting` → `[stage] done in Xs → {metrics}` → `metrics pushed`.

## Fire queries by hand (drives the latency panels)
```bash
curl 'http://localhost:8000/query?q=how+does+self-attention+work&k=3'
curl 'http://localhost:8000/query?q=what+is+retrieval+augmented+generation'   # retrieval only (fast)
curl 'http://localhost:8000/answer?q=what+is+retrieval+augmented+generation'  # full RAG: grounded, cited answer
# /query updates rag_query_* ; /answer updates rag_answer_* → both visible in Grafana
```
The first `/answer` call downloads the local LLM (~3 GB) into the `hfcache` volume, so it's
slow once; after that it's cached. CPU generation in the container is unhurried — fine for a
demo, and the macOS-only crashes (xet / faiss+torch OpenMP / MPS) can't happen inside Linux.

## Metrics reference
| Metric | Source | Meaning |
|--------|--------|---------|
| `rag_stage_duration_seconds{stage}` | pushgateway | wall-clock per stage |
| `rag_stage_items{stage}` | pushgateway | docs / chunks / vectors produced |
| `rag_stage_failures{stage}` | pushgateway | failures (e.g. dead Gutenberg downloads) |
| `rag_stage_success{stage}` | pushgateway | 1 = completed, 0 = failed |
| `rag_query_requests_total{status}` | query-api | retrieval count by ok/error |
| `rag_query_latency_seconds` | query-api | retrieval histogram → p50/p95/p99 |
| `rag_answer_requests_total{status}` | query-api | full-RAG answer count by ok/error |
| `rag_answer_latency_seconds` | query-api | answer histogram (retrieve + generate) |

## Re-run / clean up
```bash
docker compose up ingest parse chunk embed index   # re-run just the offline pipeline
docker compose down                                # stop services (keep volumes/data)
docker compose down -v                             # also wipe ragdata + hfcache
```

## Publishing a public image (multi-arch)
Locally we build **natively** (fast: arm64 on Apple Silicon, amd64 on Intel). For a public
release, publish a **multi-arch** image so it runs natively for everyone — no emulation:
```bash
IMAGE=docker.io/youruser/rag-pipeline ./deploy/publish.sh v1   # builds + pushes amd64 + arm64
```
`buildx` builds in an isolated builder and pushes straight to the registry, so a flaky local
image store never blocks a release. Users then run it by referencing `image: <that>` in compose
(dropping the `build:` block) — the Linux image sidesteps all the host-specific crashes.
