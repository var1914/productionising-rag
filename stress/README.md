# `stress/` — chaos-testing the pipeline

Production doesn't send you clean PDFs. It sends truncated ones, scanned ones with no
text layer, HTML with the wrong extension, files in five encodings, and the occasional
25 MB wall of text with no spaces. This folder manufactures those inputs on purpose and
runs them through the **real** parser + chunker to see what breaks — *before* production
finds out for us.

## Files
- `generate_corpus.py` → writes ~122 adversarial files to `corpus/` + `stress_manifest.jsonl`.
- `stress_test.py` → runs the real `extract_*` + `chunk_text` on each, classifies the
  outcome, writes `out/{summary.json, failures.jsonl, metrics.prom}`, and (if
  `PUSHGATEWAY` is set) pushes metrics for the Grafana **chaos** dashboard.

## Run it (locally)
```bash
./.venv/bin/python stress/generate_corpus.py
./.venv/bin/python stress/stress_test.py
```
In containers (pushes to Grafana): `docker compose --profile chaos run --rm stress`

## The taxonomy — and why each is here
| Category | Attack | What it exposes |
|----------|--------|-----------------|
| `parse_error` | truncated / bit-flipped / header-only / garbage PDFs, HTML-as-PDF | **loud** failures — the extractor throws |
| `empty_extraction` | 0-byte, whitespace, empty/script-only HTML, tiny text | **silent** — "success" with no content |
| `encoding_garbled` | Latin-1 / UTF-16 / random bytes / PDF-as-txt | **silent** — mojibake flows downstream |
| `duplicate` | identical content across docs (and all empties collide) | **silent** — index poisoned with identical vectors |
| `embed_truncation_risk` | chunks > ~256 tokens | **silent** — MiniLM truncates, meaning lost |
| `chunk_explosion` | no-whitespace megaword, long lines | one doc → thousands of chunks |
| `oversize_input` | 10–25 MB files | memory / time blowups |

## What the first run found (122 docs)
- **6 ok, 116 failures — 30 loud, 74 silent.** The silent ones outnumber the loud ones
  2:1, which is the whole lesson: a crash you'll notice; garbled/empty/duplicate data you
  won't, until answers are quietly wrong.
- Current pipeline has **no validation guards** — everything except hard exceptions flows
  straight through. That's the motivation for the next step: hardening (assert-on-empty,
  encoding detection, size caps, dedup by content hash) — see `docs/prod-concepts.md`.

## Metrics (for Grafana `rag-chaos` dashboard)
`rag_stress_docs_total`, `rag_stress_ok_total`, `rag_stress_loud_failures_total`,
`rag_stress_silent_failures_total`, `rag_stress_failures_total{category}`,
`rag_stress_max_chunks`, `rag_stress_max_parse_seconds`.
