"""
Step 4 — Turn each chunk into a VECTOR (embedding).

An embedding model maps text → a fixed-length list of numbers positioning that
text in "meaning space": similar meaning ⇒ nearby vectors. That's what lets us
search by meaning instead of keywords later.

Design choices worth knowing:
  * Local model (all-MiniLM-L6-v2, 384-dim). No API, weights cached on the T7.
  * normalize_embeddings=True → every vector has length 1, so cosine similarity
    becomes a plain dot product. Makes the search step (Step 5) simple and fast.
  * We save a dense .npy matrix (row i = chunk i) + an ids file mapping row→chunk_id.
    Vectors and ids MUST stay aligned — that alignment IS the provenance here.

Run:  ./.venv/bin/python -m src.embed.embed
"""
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import config  # noqa: E402

# Redirect HF's model cache to the external disk BEFORE importing the library,
# otherwise weights download to ~/.cache on the (full) Mac disk.
os.environ.setdefault("HF_HOME", str(config.MODEL_CACHE))
config.MODEL_CACHE.mkdir(parents=True, exist_ok=True)

import numpy as np                                  # noqa: E402
from sentence_transformers import SentenceTransformer  # noqa: E402


def main():
    rows = [json.loads(l) for l in
            config.CHUNKS.read_text().splitlines() if l.strip()]
    texts = [r["text"] for r in rows]
    ids = [r["chunk_id"] for r in rows]
    print(f"Loaded {len(texts)} chunks.")

    print(f"Loading model {config.EMBED_MODEL} (first run downloads ~90MB to T7)…")
    model = SentenceTransformer(config.EMBED_MODEL, cache_folder=str(config.MODEL_CACHE))

    print("Embedding… (this is the compute-heavy step)")
    vecs = model.encode(
        texts,
        batch_size=64,
        normalize_embeddings=True,   # unit vectors ⇒ cosine == dot product
        show_progress_bar=True,
    ).astype("float32")

    assert vecs.shape == (len(texts), config.EMBED_DIM), vecs.shape
    np.save(config.EMBEDDINGS, vecs)
    config.EMBED_IDS.write_text(json.dumps(ids))

    mb = vecs.nbytes / 1e6
    print(f"\nDone. matrix {vecs.shape} ({mb:.1f} MB) → "
          f"{config.EMBEDDINGS.relative_to(config.ROOT)}")
    print(f"ids → {config.EMBED_IDS.relative_to(config.ROOT)}")


if __name__ == "__main__":
    main()
