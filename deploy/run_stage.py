#!/usr/bin/env python3
"""
Batch entrypoint for ONE offline pipeline stage, run inside its container.

Why this exists: our offline stages are batch — they run once and exit. Prometheus
*scrapes* (pull), and you can't scrape a container that already exited. So each stage
runs its existing code (unchanged, from src/), derives metrics from the output
artifacts, and PUSHES them to the Prometheus Pushgateway. Structured logs go to
stdout, so `docker compose logs <stage>` shows exactly what happened.

Usage (inside container):  python deploy/run_stage.py <ingest|parse|chunk|embed|index>
"""
import json
import os
import sys
import time

sys.path.insert(0, "/app")
import config  # noqa: E402
from prometheus_client import CollectorRegistry, Gauge, push_to_gateway  # noqa: E402

PUSHGATEWAY = os.environ.get("PUSHGATEWAY", "pushgateway:9091")


def _jsonl(path):
    return [json.loads(l) for l in path.read_text().splitlines() if l.strip()]


# Each stage: run the existing code, then read its artifacts to derive metrics.
def run_ingest():
    from src.ingest.download import main, build_targets
    main()
    total = len(build_targets())
    ok = len(_jsonl(config.MANIFEST))
    return {"items": ok, "failures": total - ok, "targets": total}


def run_parse():
    from src.ingest.parse import main
    main()
    rows = _jsonl(config.PARSED_MANIFEST)
    empty = sum(1 for r in rows if r.get("char_count", 0) < 200)
    return {"items": len(rows), "empty": empty, "failures": empty}


def run_chunk():
    from src.chunk.chunker import main
    main()
    rows = _jsonl(config.CHUNKS)
    avg = sum(r["n_chars"] for r in rows) / max(1, len(rows))
    return {"items": len(rows), "avg_chunk_chars": round(avg, 1), "failures": 0}


def run_embed():
    from src.embed.embed import main
    main()
    import numpy as np
    vecs = np.load(config.EMBEDDINGS, mmap_mode="r")
    return {"items": int(vecs.shape[0]), "dim": int(vecs.shape[1]), "failures": 0}


def run_index():
    from src.store.build_index import main
    main()
    ids = json.loads(config.EMBED_IDS.read_text())
    return {"items": len(ids), "failures": 0}


STAGES = {"ingest": run_ingest, "parse": run_parse, "chunk": run_chunk,
          "embed": run_embed, "index": run_index}


def push(stage, duration, metrics, ok=True):
    """Push one CollectorRegistry to the gateway under job=rag_<stage>."""
    reg = CollectorRegistry()
    Gauge("rag_stage_duration_seconds", "Wall-clock seconds for the stage",
          ["stage"], registry=reg).labels(stage).set(duration)
    Gauge("rag_stage_success", "1 if the stage completed, else 0",
          ["stage"], registry=reg).labels(stage).set(1 if ok else 0)
    Gauge("rag_stage_last_run_timestamp_seconds", "Unix time of last run",
          ["stage"], registry=reg).labels(stage).set(time.time())
    for k, v in metrics.items():
        Gauge(f"rag_stage_{k}", f"Stage metric: {k}",
              ["stage"], registry=reg).labels(stage).set(v)
    push_to_gateway(PUSHGATEWAY, job=f"rag_{stage}", registry=reg)


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in STAGES:
        sys.exit(f"usage: run_stage.py <{'|'.join(STAGES)}>")
    stage = sys.argv[1]
    print(f"[{stage}] starting", flush=True)
    t = time.time()
    try:
        metrics = STAGES[stage]()
    except Exception as e:  # noqa: BLE001 — record the failure, then fail the job
        dur = time.time() - t
        print(f"[{stage}] FAILED after {dur:.1f}s: {type(e).__name__}: {e}", flush=True)
        try:
            push(stage, dur, {"failures": 1}, ok=False)
        except Exception as pe:  # noqa: BLE001
            print(f"[{stage}] metric push also failed: {pe}", flush=True)
        raise
    dur = time.time() - t
    print(f"[{stage}] done in {dur:.1f}s → {metrics}", flush=True)
    push(stage, dur, metrics, ok=True)
    print(f"[{stage}] metrics pushed to {PUSHGATEWAY} (job=rag_{stage})", flush=True)


if __name__ == "__main__":
    main()
