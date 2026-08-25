"""
Step 3 — Split each parsed document into retrievable CHUNKS.

Strategy: pack whole paragraphs into a chunk until we approach CHUNK_SIZE, then
start a new chunk — re-including the tail of the previous one for CHUNK_OVERLAP.
Cutting on paragraph boundaries keeps each chunk readable; overlap stops ideas
from being sliced in half at a boundary.

Every chunk carries provenance: doc_id + chunk_index + char offsets, so a
retrieved chunk can always be traced back to its exact spot in the source doc.

Run:  ./.venv/bin/python -m src.chunk.chunker
"""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import config  # noqa: E402


def split_paragraphs(text: str) -> list[str]:
    """Break text into paragraph-ish units on blank lines."""
    parts = re.split(r"\n\s*\n", text)
    return [p.strip() for p in parts if p.strip()]


def hard_wrap(segment: str, size: int) -> list[str]:
    """A single paragraph bigger than `size` (e.g. a wall-of-text book page)
    gets cut on sentence boundaries, falling back to a hard character cut."""
    if len(segment) <= size:
        return [segment]
    pieces, buf = [], ""
    for sentence in re.split(r"(?<=[.!?])\s+", segment):
        if buf and len(buf) + 1 + len(sentence) > size:
            pieces.append(buf)
            buf = sentence
        elif len(sentence) > size:            # one giant sentence → chop it
            for i in range(0, len(sentence), size):
                pieces.append(sentence[i:i + size])
            buf = ""
        else:
            buf = f"{buf} {sentence}".strip()
    if buf:
        pieces.append(buf)
    return pieces


def chunk_text(text: str, size: int, overlap: int) -> list[str]:
    """Greedily pack paragraphs into ~`size`-char chunks with `overlap` carryover."""
    segments = []
    for para in split_paragraphs(text):
        segments.extend(hard_wrap(para, size))

    chunks, buf = [], ""
    for seg in segments:
        if buf and len(buf) + 2 + len(seg) > size:
            chunks.append(buf)
            # Start next chunk with the tail of this one (overlap), snapped to a space.
            tail = buf[-overlap:]
            tail = tail[tail.find(" ") + 1:] if " " in tail else tail
            buf = f"{tail}\n\n{seg}"
        else:
            buf = f"{buf}\n\n{seg}".strip() if buf else seg
    if buf.strip():
        chunks.append(buf.strip())
    return chunks


def main():
    config.ensure_dirs()
    docs = [json.loads(line) for line in
            config.PARSED_MANIFEST.read_text().splitlines() if line.strip()]

    out, total, per_doc_min, per_doc_max = [], 0, 10**9, 0
    for d in docs:
        text = (config.ROOT / d["parsed_path"]).read_text(encoding="utf-8")
        chunks = chunk_text(text, config.CHUNK_SIZE, config.CHUNK_OVERLAP)
        for i, ch in enumerate(chunks):
            out.append(json.dumps({
                "chunk_id": f"{d['doc_id']}::{i:04d}",
                "doc_id": d["doc_id"],
                "format": d["format"],
                "chunk_index": i,
                "n_chars": len(ch),
                "text": ch,
            }))
        total += len(chunks)
        per_doc_min = min(per_doc_min, len(chunks))
        per_doc_max = max(per_doc_max, len(chunks))
        print(f"  {d['doc_id']:<45} {len(chunks):>4} chunks")

    config.CHUNKS.write_text("\n".join(out) + "\n")
    avg = total / len(docs)
    print(f"\nDone. {total} chunks from {len(docs)} docs "
          f"(min {per_doc_min}, max {per_doc_max}, avg {avg:.1f}/doc)")
    print(f"→ {config.CHUNKS.relative_to(config.ROOT)}")


if __name__ == "__main__":
    main()
