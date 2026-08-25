"""Central config: all paths live here so every stage agrees on where things are."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent

DATA = ROOT / "data"
RAW = DATA / "raw"
RAW_PDF = RAW / "pdf"
RAW_HTML = RAW / "html"
RAW_TXT = RAW / "txt"

# Provenance log — one JSON line per document we ingest.
MANIFEST = DATA / "manifest.jsonl"

# Step 2 — parsed plain text output.
PARSED = DATA / "parsed"                 # one clean .txt per document
PARSED_MANIFEST = DATA / "parsed.jsonl"  # provenance for the parse stage

# Step 3 — chunking. Sizes are in CHARACTERS for now (≈ chars/4 tokens).
# We'll switch to real token counts at the embedding step, where the model's
# token limit is what actually matters.
CHUNKS = DATA / "chunks.jsonl"           # one JSON line per chunk
CHUNK_SIZE = 1000                        # target chunk size (~250 tokens)
CHUNK_OVERLAP = 150                      # repeat this much text between neighbors

# Step 4 — embeddings. Keep ALL model weights on the external disk (Mac disk is full).
MODEL_CACHE = ROOT / ".cache" / "huggingface"   # HF downloads land here, not ~/.cache
EMBED_MODEL = "sentence-transformers/all-MiniLM-L6-v2"  # 384-dim, ~90MB, CPU-friendly
EMBED_DIM = 384
EMBEDDINGS = DATA / "embeddings.npy"     # (n_chunks, 384) float32 matrix
EMBED_IDS = DATA / "embedding_ids.json"  # row index -> chunk_id, keeps vectors aligned

# Step 5 — vector store. FAISS holds the vectors + index; chunks.jsonl is the
# metadata sidecar. Index row i corresponds to EMBED_IDS[i].
VECTOR_INDEX = DATA / "faiss.index"

# Step 8 — generation. Local instruct LLM (no API keys); weights cached on the T7.
# Small 0.5B model = snappy CPU/container demo. Override LLM_MODEL for the GPU
# "productionize" part (e.g. a bigger Qwen on RunPod) with no rebuild.
LLM_MODEL = os.environ.get("LLM_MODEL", "Qwen/Qwen2.5-0.5B-Instruct")
RETRIEVE_K = 5             # chunks pulled into the prompt context
GEN_MAX_NEW_TOKENS = 320   # answer length cap
GEN_TEMPERATURE = 0.2      # low = stay grounded in the context, less invention

# Every directory we expect to exist.
ALL_DIRS = [DATA, RAW, RAW_PDF, RAW_HTML, RAW_TXT, PARSED]


def ensure_dirs() -> None:
    """Create every expected data directory (idempotent)."""
    for d in ALL_DIRS:
        d.mkdir(parents=True, exist_ok=True)
