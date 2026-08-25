"""
Walk the pipeline and show, for each stage:
  * what it produced (file + count),
  * a REAL sample record, and
  * the HANDOFF — exactly which field the next stage consumes.

Run:  python run.py inspect   (or directly: ./.venv/bin/python tools/show_pipeline.py)
(Named show_pipeline, not inspect.py — that would shadow the stdlib `inspect`.)

Safe to run at any point — stages that haven't been built yet say so.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config  # noqa: E402


def short(s: str, n: int = 150) -> str:
    s = " ".join(str(s).split())
    return s if len(s) <= n else s[:n] + "…"


def rule(title: str):
    print("\n" + "═" * 78)
    print(title)
    print("═" * 78)


def jsonl(path: Path):
    return [json.loads(l) for l in path.read_text().splitlines() if l.strip()]


def missing(what: str, how: str):
    print(f"  ⨯ not built yet — {what}")
    print(f"    run:  {how}")


def stage1():
    rule("STAGE 1 · INGEST   (src/ingest/download.py)  →  data/manifest.jsonl")
    if not config.MANIFEST.exists():
        return missing("no manifest", "make ingest")
    rows = jsonl(config.MANIFEST)
    fmts = {}
    for r in rows:
        fmts[r["format"]] = fmts.get(r["format"], 0) + 1
    print(f"  {len(rows)} documents  ·  by format: {fmts}")
    print(f"  sample record:\n    {json.dumps(rows[0])}")
    print("  → HANDOFF: each row's `local_path` + `format` tell Step 2 what to parse.")


def stage2():
    rule("STAGE 2 · PARSE   (src/ingest/parse.py)  →  data/parsed/*.txt + parsed.jsonl")
    if not config.PARSED_MANIFEST.exists():
        return missing("no parsed output", "make parse")
    rows = jsonl(config.PARSED_MANIFEST)
    print(f"  {len(rows)} docs parsed to plain text")
    r = rows[0]
    print(f"  sample record: {json.dumps({k: r[k] for k in ('doc_id','format','char_count')})}")
    text = (config.ROOT / r["parsed_path"]).read_text()
    print(f"  first chars of {r['doc_id']}:\n    “{short(text, 160)}”")
    print("  → HANDOFF: the clean .txt content is what Step 3 splits into chunks.")


def stage3():
    rule("STAGE 3 · CHUNK   (src/chunk/chunker.py)  →  data/chunks.jsonl")
    if not config.CHUNKS.exists():
        return missing("no chunks", "make chunk")
    rows = jsonl(config.CHUNKS)
    sizes = [r["n_chars"] for r in rows]
    print(f"  {len(rows)} chunks  ·  size ~{sum(sizes)//len(sizes)} chars "
          f"(min {min(sizes)}, max {max(sizes)})")
    r = rows[4]
    print(f"  sample chunk `{r['chunk_id']}` (from doc {r['doc_id']}):")
    print(f"    text: “{short(r['text'], 160)}”")
    print("  → HANDOFF: `text` is embedded in Step 4; `chunk_id`/`doc_id` are the")
    print("             provenance that ties a future search hit back to its source.")


def stage4():
    rule("STAGE 4 · EMBED   (src/embed/embed.py)  →  data/embeddings.npy + embedding_ids.json")
    if not config.EMBEDDINGS.exists():
        return missing("no embeddings", "make embed")
    import numpy as np
    vecs = np.load(config.EMBEDDINGS)
    ids = json.loads(config.EMBED_IDS.read_text())
    print(f"  matrix shape {vecs.shape}  ·  dtype {vecs.dtype}")
    print(f"  row 4 ↔ chunk id: {ids[4]}")
    print(f"  its vector (first 6 of {vecs.shape[1]} dims): "
          f"{np.round(vecs[4][:6], 4).tolist()} …")
    print(f"  vector length (should be ~1.0, normalized): {float(np.linalg.norm(vecs[4])):.4f}")
    print("  → HANDOFF: this matrix is loaded into FAISS; row i stays aligned to ids[i].")


def stage5():
    rule("STAGE 5 · VECTOR STORE   (src/store/build_index.py)  →  data/faiss.index")
    if not config.VECTOR_INDEX.exists():
        return missing("no index", "make index")
    import faiss
    idx = faiss.read_index(str(config.VECTOR_INDEX))
    print(f"  FAISS {type(idx).__name__}  ·  {idx.ntotal} vectors  ·  dim {idx.d}")
    print("  → HANDOFF: this IS the searchable knowledge base. The ONLINE pipeline")
    print("             embeds a question and calls VectorStore.search() against it. ↓")

    # Show the online handoff end-to-end with one real query.
    try:
        from src.store.vector_store import VectorStore
    except Exception as e:  # noqa: BLE001
        print(f"    (skipping live search demo: {e})")
        return
    print("\n  LIVE QUERY (what Step 6 will do):")
    store = VectorStore()
    q = "How does the self-attention mechanism work in transformers?"
    print(f"    question: “{q}”")
    for h in store.search(q, k=3):
        print(f"      #{h.rank}  score={h.score:.3f}  {h.doc_id}")
        print(f"           “{short(h.text, 120)}”")
    print("  → These top-k chunks become the CONTEXT handed to the LLM (Step 8).")


def main():
    print("RAG pipeline — stage-by-stage outputs and handoffs")
    for fn in (stage1, stage2, stage3, stage4, stage5):
        fn()
    print("\n" + "═" * 78)
    print("Flow: raw → parsed text → chunks → vectors → index → (query) → context → answer")
    print("═" * 78)


if __name__ == "__main__":
    main()
