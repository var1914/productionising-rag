"""
Step 2 — Parse each raw file into CLEAN PLAIN TEXT.

Each format lies to you differently:
  * PDF  : text is stored by visual position, not reading order → columns/tables scramble.
  * HTML : real content is buried in tag soup (nav, scripts, infoboxes, footers).
  * TXT  : Gutenberg wraps the real book in a big license header + footer.

We write one .txt per doc to data/parsed/ and a parsed.jsonl carrying doc_id
(provenance) + char_count so we can spot extraction failures.

Run:  ./.venv/bin/python -m src.ingest.parse
"""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import config  # noqa: E402

from pypdf import PdfReader          # noqa: E402
from bs4 import BeautifulSoup        # noqa: E402


def extract_pdf(path: Path) -> str:
    """Concatenate text from every page. pypdf gives us reading-order-ish text."""
    reader = PdfReader(str(path))
    pages = [(page.extract_text() or "") for page in reader.pages]
    return "\n\n".join(pages)


def extract_html(path: Path) -> str:
    """Strip tag soup down to the article body."""
    soup = BeautifulSoup(path.read_bytes(), "lxml")

    # Kill the obvious non-content tags outright.
    for tag in soup(["script", "style", "nav", "header", "footer",
                     "noscript", "table"]):
        tag.decompose()

    # Wikipedia's real article text lives under #mw-content-text; fall back to <body>.
    main = soup.select_one("#mw-content-text") or soup.body or soup
    text = main.get_text(separator="\n")

    # Collapse the runs of blank lines get_text leaves behind.
    return re.sub(r"\n\s*\n\s*\n+", "\n\n", text).strip()


# Gutenberg wraps books between these two markers. DOTALL because long titles
# wrap the marker onto a second line (e.g. Sherlock Holmes) — without it the
# header silently leaks into the "clean" text.
_GUT_START = re.compile(r"\*\*\* ?START OF TH[EIS].*?\*\*\*", re.IGNORECASE | re.DOTALL)
_GUT_END = re.compile(r"\*\*\* ?END OF TH[EIS].*?\*\*\*", re.IGNORECASE | re.DOTALL)


def extract_txt(path: Path) -> str:
    """Drop the Gutenberg license header/footer, keep the actual book."""
    raw = path.read_text(encoding="utf-8", errors="replace")
    if (m := _GUT_START.search(raw)):
        raw = raw[m.end():]
    if (m := _GUT_END.search(raw)):
        raw = raw[:m.start()]
    return raw.strip()


EXTRACTORS = {"pdf": extract_pdf, "html": extract_html, "txt": extract_txt}


def main():
    config.ensure_dirs()
    docs = [json.loads(line) for line in
            config.MANIFEST.read_text().splitlines() if line.strip()]

    out_lines = []
    ok = empty = fail = 0

    for d in docs:
        doc_id, fmt = d["doc_id"], d["format"]
        src = config.ROOT / d["local_path"]
        try:
            text = EXTRACTORS[fmt](src)
        except Exception as e:  # noqa: BLE001 — fault tolerance again
            print(f"  FAIL  {doc_id:<45} {type(e).__name__}: {e}")
            fail += 1
            continue

        n = len(text)
        # A parse that returns almost nothing is a silent failure — flag it loudly.
        # (Scanned PDFs with no text layer do exactly this.)
        flag = "EMPTY?" if n < 200 else "ok"
        if n < 200:
            empty += 1
        else:
            ok += 1

        dest = config.PARSED / f"{doc_id}.txt"
        dest.write_text(text, encoding="utf-8")
        out_lines.append(json.dumps({
            "doc_id": doc_id,
            "format": fmt,
            "parsed_path": str(dest.relative_to(config.ROOT)),
            "char_count": n,
        }))
        print(f"  {flag:<6} {doc_id:<45} {n:>9,} chars")

    config.PARSED_MANIFEST.write_text("\n".join(out_lines) + "\n")
    print(f"\nDone. ok={ok} empty={empty} fail={fail} "
          f"→ {config.PARSED_MANIFEST.relative_to(config.ROOT)}")


if __name__ == "__main__":
    main()
