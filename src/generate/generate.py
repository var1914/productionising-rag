"""
Step 8 — Generation: turn retrieved chunks into a grounded, CITED answer.

This is the "G" in RAG. Retrieval already finds the right chunks; here we hand
those chunks + the question to a local instruct LLM and ask it to answer using
ONLY that context, citing sources like [1], [2]. Two things make it production-ish
rather than a toy:
  * Grounding — the prompt forbids using outside knowledge and tells the model to
    say "I don't know" when the context doesn't answer the question (anti-hallucination).
  * Provenance — each context block is numbered and mapped back to its doc_id, so a
    citation [2] resolves to a real source document.

Local model, no API keys; weights cached on the external disk.

Run:  ./.venv/bin/python -m src.generate.generate "your question here"
"""
import os
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import config  # noqa: E402

os.environ.setdefault("HF_HOME", str(config.MODEL_CACHE))
os.environ.setdefault("HF_HUB_DISABLE_XET", "1")   # xet downloader segfaults; use plain HTTP
# faiss and torch each bundle their own OpenMP runtime; loading both segfaults on macOS.
# These must be set BEFORE importing faiss/torch (i.e. before the VectorStore import below).
os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")
os.environ.setdefault("OMP_NUM_THREADS", "1")

from src.store.vector_store import VectorStore, Hit  # noqa: E402


SYSTEM = (
    "You are a precise assistant. Answer the user's question using ONLY the numbered "
    "context passages provided. Cite the passages you use with their number in square "
    "brackets, like [1] or [2]. If the context does not contain the answer, say exactly: "
    "\"I don't know based on the provided context.\" Do not use outside knowledge."
)


@dataclass
class Answer:
    question: str
    answer: str
    sources: list[dict]   # [{n, doc_id, chunk_id, score}]


def _device():
    import torch
    forced = os.environ.get("RAG_DEVICE")   # opt into speed with RAG_DEVICE=mps
    if forced:
        return forced
    if torch.cuda.is_available():
        return "cuda"
    return "cpu"   # default CPU: MPS + faiss/torch OpenMP can be flaky on macOS


class RAGGenerator:
    def __init__(self):
        self.store = VectorStore()
        self._model = None
        self._tok = None

    def _load(self):
        if self._model is None:
            import torch
            from transformers import AutoModelForCausalLM, AutoTokenizer
            print(f"Loading LLM {config.LLM_MODEL} (first run downloads to T7)…")
            self._tok = AutoTokenizer.from_pretrained(
                config.LLM_MODEL, cache_dir=str(config.MODEL_CACHE))
            self._model = AutoModelForCausalLM.from_pretrained(
                config.LLM_MODEL, cache_dir=str(config.MODEL_CACHE),
                dtype=torch.float32).to(_device())

    def build_prompt(self, query: str, hits: list[Hit]) -> str:
        blocks = []
        for i, h in enumerate(hits, 1):
            snippet = " ".join(h.text.split())        # collapse whitespace for the prompt
            blocks.append(f"[{i}] (source: {h.doc_id})\n{snippet}")
        context = "\n\n".join(blocks)
        messages = [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": f"Context passages:\n\n{context}\n\nQuestion: {query}"},
        ]
        return self._tok.apply_chat_template(
            messages, tokenize=False, add_generation_prompt=True)

    def answer(self, query: str, k: int = None) -> Answer:
        import torch
        k = k or config.RETRIEVE_K
        self._load()
        hits = self.store.search(query, k)
        prompt = self.build_prompt(query, hits)
        inputs = self._tok(prompt, return_tensors="pt").to(self._model.device)
        with torch.no_grad():
            out = self._model.generate(
                **inputs,
                max_new_tokens=config.GEN_MAX_NEW_TOKENS,
                temperature=config.GEN_TEMPERATURE,
                do_sample=config.GEN_TEMPERATURE > 0,
                pad_token_id=self._tok.eos_token_id,
            )
        text = self._tok.decode(out[0][inputs["input_ids"].shape[1]:],
                                skip_special_tokens=True).strip()
        sources = [{"n": i, "doc_id": h.doc_id, "chunk_id": h.chunk_id,
                    "score": round(h.score, 4)} for i, h in enumerate(hits, 1)]
        return Answer(query, text, sources)


def main():
    q = " ".join(sys.argv[1:]) or "How does the self-attention mechanism work in transformers?"
    gen = RAGGenerator()
    ans = gen.answer(q)
    print("\n" + "=" * 74)
    print(f"Q: {ans.question}\n")
    print(ans.answer)
    print("\nSources:")
    for s in ans.sources:
        print(f"  [{s['n']}] {s['doc_id']}  ({s['chunk_id']}, score {s['score']})")
    print("=" * 74)


if __name__ == "__main__":
    main()
