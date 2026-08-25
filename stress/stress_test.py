#!/usr/bin/env python3
"""
Run the REAL parser + chunker against the adversarial corpus and classify what
breaks. Distinguishes LOUD failures (exceptions) from SILENT ones (empty/garbled
output that "succeeds") — the silent ones are the dangerous class.

Outputs (stress/out/):
  * failures.jsonl  — one line per problem doc (for a logs panel / triage)
  * summary.json    — counts per failure category
  * metrics.prom    — Prometheus text exposition (for scraping / reference)
Also PUSHES to the Pushgateway if PUSHGATEWAY is set + reachable, so the Grafana
"chaos" dashboard lights up with real data.

Run:  ./.venv/bin/python stress/stress_test.py
"""
import hashlib
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import config  # noqa: E402
from src.ingest.parse import extract_pdf, extract_html, extract_txt  # noqa: E402
from src.chunk.chunker import chunk_text  # noqa: E402

CORPUS = ROOT / "stress" / "corpus"
OUT = ROOT / "stress" / "out"
MANIFEST = ROOT / "stress" / "stress_manifest.jsonl"

EXTRACTORS = {"pdf": extract_pdf, "html": extract_html, "txt": extract_txt}

# thresholds that define "a failure"
OVERSIZE_BYTES = 10_000_000
SLOW_PARSE_S = 3.0
CHUNK_EXPLOSION = 1500
CHUNK_CAP = 3_000_000          # don't materialize chunks for inputs bigger than this
EMBED_MAX_CHARS = 1024         # ~256 tokens: MiniLM truncates beyond this (silent)
GARBLE_RATIO = 0.02            # >2% U+FFFD replacement chars = mangled encoding

_seen_hashes = {}


def analyze(row):
    """Return (flags:list[str], detail:dict) for one adversarial doc."""
    fmt = row["format"]
    path = CORPUS / row["doc_id"]
    nbytes = row["bytes"]
    flags, detail = [], {"bytes": nbytes}

    if nbytes > OVERSIZE_BYTES:
        flags.append("oversize_input")

    # --- parse (loud failures land here) ---
    t = time.time()
    try:
        text = EXTRACTORS[fmt](path)
    except Exception as e:  # noqa: BLE001
        detail["error"] = f"{type(e).__name__}: {str(e)[:120]}"
        flags.append("parse_error")
        return flags, detail
    parse_s = time.time() - t
    detail["parse_s"] = round(parse_s, 2)
    if parse_s > SLOW_PARSE_S:
        flags.append("slow_parse")

    n = len(text)
    detail["chars"] = n
    # --- silent failures ---
    if n < 200:
        flags.append("empty_extraction")
    repl = text.count("�")
    if n and repl / n > GARBLE_RATIO:
        detail["replacement_chars"] = repl
        flags.append("encoding_garbled")
    h = hashlib.sha1(text.encode("utf-8", "ignore")).hexdigest()
    if h in _seen_hashes:
        detail["duplicate_of"] = _seen_hashes[h]
        flags.append("duplicate")
    else:
        _seen_hashes[h] = row["doc_id"]

    # --- chunk (guarded so a huge input can't hang the runner) ---
    if n > CHUNK_CAP:
        est = n // config.CHUNK_SIZE
        detail["chunks_est"] = est
        if est > CHUNK_EXPLOSION:
            flags.append("chunk_explosion")
    elif n > 0:
        chunks = chunk_text(text, config.CHUNK_SIZE, config.CHUNK_OVERLAP)
        detail["chunks"] = len(chunks)
        if len(chunks) == 0:
            flags.append("empty_chunks")
        if len(chunks) > CHUNK_EXPLOSION:
            flags.append("chunk_explosion")
        if any(len(c) > EMBED_MAX_CHARS for c in chunks):
            flags.append("embed_truncation_risk")
    return flags, detail


# primary category = highest-priority flag (for the one-line triage log)
PRIORITY = ["parse_error", "oversize_input", "slow_parse", "chunk_explosion",
            "encoding_garbled", "empty_extraction", "empty_chunks",
            "embed_truncation_risk", "duplicate"]


def primary(flags):
    for p in PRIORITY:
        if p in flags:
            return p
    return "ok"


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    rows = [json.loads(l) for l in MANIFEST.read_text().splitlines() if l.strip()]
    print(f"Stress-testing {len(rows)} adversarial docs against the real pipeline\n")

    counts, failures, loud, silent = {}, [], 0, 0
    max_parse, max_chunks = 0.0, 0
    LOUD = {"parse_error"}
    SILENT = {"empty_extraction", "encoding_garbled", "duplicate", "empty_chunks",
              "embed_truncation_risk"}

    for r in rows:
        flags, detail = analyze(r)
        cat = primary(flags)
        for f in flags:
            counts[f] = counts.get(f, 0) + 1
        max_parse = max(max_parse, detail.get("parse_s", 0))
        max_chunks = max(max_chunks, detail.get("chunks", detail.get("chunks_est", 0)))

        if cat == "ok":
            tag = "ok    "
        elif cat in LOUD:
            tag, loud = "FAIL  ", loud + 1
        elif set(flags) & SILENT and not (set(flags) - SILENT):
            tag, silent = "SILENT", silent + 1
        else:
            tag = "WARN  "
        if cat != "ok":
            failures.append({"doc_id": r["doc_id"], "format": r["format"],
                             "category": cat, "flags": flags, **detail})
        info = detail.get("error") or f"{detail.get('chars','?')} chars, " \
            f"{detail.get('chunks', detail.get('chunks_est','?'))} chunks"
        print(f"  [{tag}] {cat:<22} {r['doc_id']:<24} {info}")

    ok = len(rows) - len(failures)
    counts["ok"] = ok
    summary = {"docs": len(rows), "ok": ok, "failures": len(failures),
               "loud_failures": loud, "silent_failures": silent,
               "by_category": counts,
               "max_parse_seconds": round(max_parse, 2), "max_chunks": max_chunks}
    (OUT / "summary.json").write_text(json.dumps(summary, indent=2))
    (OUT / "failures.jsonl").write_text("\n".join(json.dumps(f) for f in failures) + "\n")
    write_prom(summary)
    maybe_push(summary)

    print(f"\n{'='*70}")
    print(f"docs={summary['docs']}  ok={ok}  failures={len(failures)}  "
          f"(loud={loud}, silent={silent})")
    print("by category:")
    for c, n in sorted(counts.items(), key=lambda kv: -kv[1]):
        if c != "ok":
            print(f"  {n:>3}  {c}")
    print(f"→ {OUT.relative_to(ROOT)}/ (summary.json, failures.jsonl, metrics.prom)")


def write_prom(s):
    lines = [
        "# HELP rag_stress_docs_total adversarial docs processed",
        "# TYPE rag_stress_docs_total gauge",
        f"rag_stress_docs_total {s['docs']}",
        "# TYPE rag_stress_ok_total gauge",
        f"rag_stress_ok_total {s['ok']}",
        "# TYPE rag_stress_loud_failures_total gauge",
        f"rag_stress_loud_failures_total {s['loud_failures']}",
        "# TYPE rag_stress_silent_failures_total gauge",
        f"rag_stress_silent_failures_total {s['silent_failures']}",
        "# HELP rag_stress_failures_total failures by category",
        "# TYPE rag_stress_failures_total gauge",
    ]
    for cat, n in s["by_category"].items():
        if cat != "ok":
            lines.append(f'rag_stress_failures_total{{category="{cat}"}} {n}')
    lines += [
        "# TYPE rag_stress_max_parse_seconds gauge",
        f"rag_stress_max_parse_seconds {s['max_parse_seconds']}",
        "# TYPE rag_stress_max_chunks gauge",
        f"rag_stress_max_chunks {s['max_chunks']}",
    ]
    (OUT / "metrics.prom").write_text("\n".join(lines) + "\n")


def maybe_push(s):
    gw = os.environ.get("PUSHGATEWAY")
    if not gw:
        print("(PUSHGATEWAY not set — skipping push; metrics written locally)")
        return
    try:
        from prometheus_client import CollectorRegistry, Gauge, push_to_gateway
        reg = CollectorRegistry()
        Gauge("rag_stress_docs_total", "docs", registry=reg).set(s["docs"])
        Gauge("rag_stress_ok_total", "ok", registry=reg).set(s["ok"])
        Gauge("rag_stress_loud_failures_total", "loud", registry=reg).set(s["loud_failures"])
        Gauge("rag_stress_silent_failures_total", "silent", registry=reg).set(s["silent_failures"])
        Gauge("rag_stress_max_parse_seconds", "max parse", registry=reg).set(s["max_parse_seconds"])
        Gauge("rag_stress_max_chunks", "max chunks", registry=reg).set(s["max_chunks"])
        g = Gauge("rag_stress_failures_total", "by category", ["category"], registry=reg)
        for cat, n in s["by_category"].items():
            if cat != "ok":
                g.labels(cat).set(n)
        push_to_gateway(gw, job="rag_stress", registry=reg)
        print(f"pushed chaos metrics to {gw} (job=rag_stress)")
    except Exception as e:  # noqa: BLE001
        print(f"(push to {gw} failed: {e})")


if __name__ == "__main__":
    main()
