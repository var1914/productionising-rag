"""
Step 5 — Build the FAISS vector store from the embedding matrix.

We use IndexFlatIP: a FLAT (exact) index over inner products. Because our
vectors are unit-normalized (Step 4), inner product == cosine similarity, and
"flat" means it compares against every vector — identical math to the brute-force
sanity check, just packaged as a reusable, saveable index.

This is deliberately the EXACT baseline. The scaling trick (approximate nearest
neighbour, which skips most vectors) is a later upgrade we can measure against it.

FAISS stores vectors only. Row i of the index maps to EMBED_IDS[i] → chunk text
in chunks.jsonl. That sidecar mapping is how a search hit becomes real content.

Run:  ./.venv/bin/python -m src.store.build_index
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import config  # noqa: E402

import numpy as np   # noqa: E402
import faiss          # noqa: E402


def main():
    vecs = np.load(config.EMBEDDINGS)
    assert vecs.dtype == np.float32 and vecs.shape[1] == config.EMBED_DIM

    index = faiss.IndexFlatIP(config.EMBED_DIM)  # inner product == cosine (unit vecs)
    index.add(vecs)
    assert index.ntotal == vecs.shape[0]

    faiss.write_index(index, str(config.VECTOR_INDEX))
    size_mb = config.VECTOR_INDEX.stat().st_size / 1e6
    print(f"Built IndexFlatIP with {index.ntotal} vectors "
          f"(dim {config.EMBED_DIM}).")
    print(f"→ {config.VECTOR_INDEX.relative_to(config.ROOT)} ({size_mb:.1f} MB)")


if __name__ == "__main__":
    main()
