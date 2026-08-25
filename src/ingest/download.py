"""
Step 1 — Acquire a small MIXED corpus (PDF + HTML + TXT).

Prod concepts shown here:
  * Provenance    : we record where every file came from (manifest.jsonl).
  * Fault tolerant: one bad URL must not kill the whole run — we log & continue.
  * Idempotent    : re-running skips files already downloaded (no dup work).

Stdlib only — nothing to install. Run:  python -m src.ingest.download
"""
import json
import sys
import time
import urllib.request
import urllib.error
from pathlib import Path

# config.py lives at the project root; make sure it's importable.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import config  # noqa: E402

# A real browser-ish UA — some hosts block the default Python agent.
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) rag-learning/0.1"

# --- The seed corpus: ~10 of each format ------------------------------------
# (doc_id, format, url, dest_dir)
ARXIV = [  # arXiv PDFs — messy 2-column scientific layout
    "1706.03762", "1810.04805", "2005.11401", "1512.03385", "2203.02155",
    "1907.11692", "2010.11929", "2005.14165", "1301.3781", "1409.0473",
]
WIKI = [  # Wikipedia articles — nested HTML, tables, infoboxes
    "Retrieval-augmented_generation", "Natural_language_processing",
    "Machine_learning", "Vector_database", "Information_retrieval",
    "Word_embedding", "Deep_learning", "Artificial_intelligence",
    "Question_answering", "Transformer_(deep_learning_architecture)",
]
GUTENBERG = [  # Project Gutenberg plain-text books — long prose, encoding quirks
    "1342", "84", "1661", "2701", "11", "98", "1080", "74", "1952", "5200",
]


def build_targets():
    """Return list of (doc_id, fmt, url, dest_path) for everything we want."""
    t = []
    for aid in ARXIV:
        t.append((f"arxiv_{aid}", "pdf",
                  f"https://arxiv.org/pdf/{aid}.pdf",
                  config.RAW_PDF / f"arxiv_{aid}.pdf"))
    for title in WIKI:
        t.append((f"wiki_{title}", "html",
                  f"https://en.wikipedia.org/wiki/{title}",
                  config.RAW_HTML / f"wiki_{title}.html"))
    for gid in GUTENBERG:
        t.append((f"gutenberg_{gid}", "txt",
                  f"https://www.gutenberg.org/files/{gid}/{gid}-0.txt",
                  config.RAW_TXT / f"gutenberg_{gid}.txt"))
    return t


def fetch(url: str, dest: Path, retries: int = 2) -> int:
    """Download url -> dest. Returns bytes written. Raises on final failure."""
    last_err = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = resp.read()
            dest.write_bytes(data)
            return len(data)
        except (urllib.error.URLError, TimeoutError) as e:
            last_err = e
            time.sleep(1.5 * (attempt + 1))  # simple backoff
    raise last_err


def main():
    config.ensure_dirs()
    targets = build_targets()
    manifest_lines = []
    ok = skip = fail = 0

    print(f"Corpus target: {len(targets)} docs "
          f"({len(ARXIV)} pdf / {len(WIKI)} html / {len(GUTENBERG)} txt)\n")

    for doc_id, fmt, url, dest in targets:
        if dest.exists() and dest.stat().st_size > 0:
            print(f"  skip  {doc_id} (already have it)")
            skip += 1
            n = dest.stat().st_size
        else:
            try:
                n = fetch(url, dest)
                print(f"  ok    {doc_id:<45} {n:>9,} bytes")
                ok += 1
            except Exception as e:  # noqa: BLE001 — log & keep going
                print(f"  FAIL  {doc_id:<45} {type(e).__name__}: {e}")
                fail += 1
                continue

        manifest_lines.append(json.dumps({
            "doc_id": doc_id,
            "format": fmt,
            "source_url": url,
            "local_path": str(dest.relative_to(config.ROOT)),
            "bytes": n,
        }))

    config.MANIFEST.write_text("\n".join(manifest_lines) + "\n")
    print(f"\nDone. ok={ok} skip={skip} fail={fail}")
    print(f"Manifest: {config.MANIFEST.relative_to(config.ROOT)} "
          f"({len(manifest_lines)} docs recorded)")


if __name__ == "__main__":
    main()
