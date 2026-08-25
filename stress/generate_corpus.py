#!/usr/bin/env python3
"""
Generate an ADVERSARIAL corpus (~125 files) designed to break each pipeline stage.

This is chaos engineering for a data pipeline: instead of hoping our parser/chunker
are robust, we manufacture the pathological inputs production will eventually send us
— corrupt PDFs, empty pages, wrong extensions, bad encodings, giant files, no-whitespace
walls of text — and see exactly what breaks (loudly) and what corrupts silently.

Writes to  stress/corpus/  + a stress_manifest.jsonl recording each file's intended
failure. Separate folder — never touches the real data/ pipeline.

Run:  ./.venv/bin/python stress/generate_corpus.py
"""
import json
import os
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import config  # noqa: E402

random.seed(42)  # reproducible corpus
CORPUS = ROOT / "stress" / "corpus"
MANIFEST = ROOT / "stress" / "stress_manifest.jsonl"

rows = []


def emit(name, fmt, category, data: bytes, note=""):
    CORPUS.mkdir(parents=True, exist_ok=True)
    p = CORPUS / name
    p.write_bytes(data)
    rows.append({"doc_id": name, "format": fmt, "category": category,
                 "bytes": len(data), "expected": category, "note": note})


def real_pdfs():
    d = config.RAW_PDF
    return sorted(d.glob("*.pdf")) if d.exists() else []


# ---- generators (each returns nothing; they call emit) --------------------
def gen_empty():
    for i, fmt in enumerate(["pdf", "pdf", "html", "html", "txt", "txt"]):
        emit(f"empty_{i:02d}.{fmt}", fmt, "empty_file", b"", "0 bytes")


def gen_tiny_and_blank():
    for i in range(8):
        emit(f"tiny_{i:02d}.txt", "txt", "tiny", (f"doc {i}").encode(), "<200 chars")
    for i in range(4):
        emit(f"whitespace_{i:02d}.txt", "txt", "whitespace_only",
             (" \n\t  \n" * 50).encode(), "only whitespace")


def gen_pdf_corruption():
    pdfs = real_pdfs()
    # truncated: keep only the first ~15% of a real PDF
    for i in range(10):
        if pdfs:
            raw = pdfs[i % len(pdfs)].read_bytes()
            emit(f"truncated_{i:02d}.pdf", "pdf", "truncated_pdf",
                 raw[: max(200, len(raw) // 7)], "cut mid-file")
        else:
            emit(f"truncated_{i:02d}.pdf", "pdf", "truncated_pdf",
                 b"%PDF-1.5\n1 0 obj<< /Type /Catalog", "synthetic stub")
    # bit-flipped: corrupt random bytes of a real PDF
    for i in range(10):
        if pdfs:
            raw = bytearray(pdfs[i % len(pdfs)].read_bytes())
            for _ in range(max(50, len(raw) // 500)):
                raw[random.randrange(len(raw))] = random.randrange(256)
            emit(f"bitflip_{i:02d}.pdf", "pdf", "bitflip_pdf", bytes(raw), "random byte corruption")
        else:
            emit(f"bitflip_{i:02d}.pdf", "pdf", "bitflip_pdf", os.urandom(2000), "random")
    # header-only: valid magic, nothing else
    for i in range(4):
        emit(f"headeronly_{i:02d}.pdf", "pdf", "header_only_pdf", b"%PDF-1.4\n%%EOF", "no body")


def gen_fake_extension():
    html = b"<html><body><h1>I am HTML pretending to be a PDF</h1><p>surprise</p></body></html>"
    pdfs = real_pdfs()
    pdfbytes = pdfs[0].read_bytes()[:5000] if pdfs else b"%PDF-1.5 fake"
    for i in range(3):
        emit(f"htmlaspdf_{i:02d}.pdf", "pdf", "fake_extension", html, "HTML content, .pdf ext")
    for i in range(3):
        emit(f"pdfastxt_{i:02d}.txt", "txt", "fake_extension", pdfbytes, "PDF bytes, .txt ext")
    for i in range(3):
        emit(f"txtashtml_{i:02d}.html", "html", "fake_extension",
             b"just plain text, no tags at all, nothing to strip here " * 3, "text, .html ext")


def gen_binary_garbage():
    for fmt in ["pdf", "txt", "html"]:
        for i in range(3):
            emit(f"garbage_{fmt}_{i:02d}.{fmt}", fmt, "binary_garbage", os.urandom(4096), "random bytes")


def gen_bad_encoding():
    for i in range(4):
        # Latin-1 / Windows-1252 high bytes, invalid as UTF-8
        emit(f"latin1_{i:02d}.txt", "txt", "bad_encoding",
             bytes(range(0x80, 0x100)) * 40, "high bytes, not utf-8")
    for i in range(4):
        # UTF-16 without BOM read as UTF-8
        emit(f"utf16_{i:02d}.txt", "txt", "bad_encoding",
             ("café münchen über naïve façade " * 30).encode("utf-16-le"), "utf-16-le no BOM")


def gen_unicode_edge():
    samples = [
        "😀🔥🎉 " * 200,                          # emoji
        "مرحبا بالعالم هذا نص عربي طويل جدا " * 40,  # RTL Arabic
        "שלום עולם זהו טקסט עברי ארוך " * 40,       # RTL Hebrew
        "你好世界这是很长的中文文本没有空格" * 60,      # CJK, no spaces
        ("e" + "́") * 3000,                    # combining marks
        "a​b​" * 2000,                    # zero-width spaces
        "\U0001F600\U0001F4A9" * 1500,              # astral plane
        ("normal text ok " * 20) + ("�" * 500),  # already contains replacement chars
        "ﷺ " * 1000,                                # wide ligature
        "𝕳𝖊𝖑𝖑𝖔 " * 500,                             # mathematical alphanumerics
    ]
    for i, s in enumerate(samples):
        emit(f"unicode_{i:02d}.txt", "txt", "unicode_edge", s.encode("utf-8"), "unicode stress")


def gen_control_chars():
    for i in range(5):
        data = b"start" + bytes([0, 1, 2, 7, 8, 11, 12, 27]) * 200 + b"end"
        emit(f"control_{i:02d}.txt", "txt", "control_chars", data, "null + control bytes")


def gen_chunker_stress():
    # one giant "word" — no whitespace, no boundaries to cut on
    for i in range(5):
        emit(f"megaword_{i:02d}.txt", "txt", "megaword",
             ("A" * 2_000_000).encode(), "2M chars, no whitespace")
    # single very long line (10MB) with spaces but no paragraphs
    for i in range(4):
        emit(f"longline_{i:02d}.txt", "txt", "single_long_line",
             (("word" + str(i) + " ") * 2_000_000).encode(), "10MB single line")
    # no blank lines → paragraph splitter sees one giant paragraph
    for i in range(4):
        emit(f"noparagraph_{i:02d}.txt", "txt", "no_paragraph",
             ("sentence number %d. " % 0 + "text " * 100_000).encode(), "no blank lines")


def gen_oversize():
    for i in range(3):
        emit(f"huge_{i:02d}.txt", "txt", "oversize",
             ("The quick brown fox jumps over the lazy dog.\n\n" * 550_000).encode(),
             "~25MB text")


def gen_html_edge():
    empties = [
        b"<html></html>",
        b"<html><head><script>var x=1;</script><style>.a{}</style></head><body></body></html>",
        b"<html><body><nav>menu</nav><header>hdr</header><footer>ft</footer></body></html>",
        b"<!DOCTYPE html><html><body><!-- only a comment --></body></html>",
        b"<html><body><table><tr><td>only a table (we strip tables)</td></tr></table></body></html>",
        b"",
    ]
    for i, h in enumerate(empties):
        emit(f"emptyhtml_{i:02d}.html", "html", "empty_html", h, "no extractable content")
    malformed = [
        b"<html><body><p>unclosed paragraph <div>nested <span>oops",
        b"<html<body><<<p>>>garbage<</p>",
        b"<html><body>" + b"<b>" * 5000 + b"deep",
        b"<html><body>" + b"<p>tag</p>" * 100_000 + b"</body></html>",  # 100k siblings
        b"<html><body><p>text</p></wrongtag></body>",
        b"\xff\xfe<html><body>bom garbage</body></html>",
    ]
    for i, h in enumerate(malformed):
        emit(f"malformed_{i:02d}.html", "html", "malformed_html", h, "broken/huge markup")


def gen_duplicates():
    payload = ("This is the exact same paragraph repeated across many documents.\n\n" * 20).encode()
    for i in range(8):
        emit(f"dupe_{i:02d}.txt", "txt", "duplicate", payload, "identical content")


def gen_gutenberg_no_markers():
    for i in range(3):
        emit(f"nomarkers_{i:02d}.txt", "txt", "no_gutenberg_markers",
             ("Once upon a time, with no START or END markers at all. " * 500).encode(),
             "license-strip finds nothing")


def main():
    if MANIFEST.exists():
        MANIFEST.unlink()
    for g in (gen_empty, gen_tiny_and_blank, gen_pdf_corruption, gen_fake_extension,
              gen_binary_garbage, gen_bad_encoding, gen_unicode_edge, gen_control_chars,
              gen_chunker_stress, gen_oversize, gen_html_edge, gen_duplicates,
              gen_gutenberg_no_markers):
        g()
    MANIFEST.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    by_cat = {}
    total_bytes = 0
    for r in rows:
        by_cat[r["category"]] = by_cat.get(r["category"], 0) + 1
        total_bytes += r["bytes"]
    print(f"Generated {len(rows)} adversarial files "
          f"({total_bytes/1e6:.1f} MB) → {CORPUS.relative_to(ROOT)}")
    for c, n in sorted(by_cat.items()):
        print(f"  {n:>3}  {c}")
    print(f"Manifest: {MANIFEST.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
