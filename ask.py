#!/usr/bin/env python3
"""
ask.py — the whole RAG, in one place. This is the Act 1 payoff: type a question,
get a grounded, cited answer built from your own documents.

    retrieve (find the closest chunks)  →  generate (LLM answers from ONLY those)
                                        →  show the answer + its sources

Usage:
    python ask.py                       # interactive: ask as many questions as you like
    python ask.py "your question here"  # one-shot

Everything is local — no API keys. First run downloads the small LLM to the T7.
"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import config  # noqa: E402
os.environ.setdefault("HF_HOME", str(config.MODEL_CACHE))

from src.generate.generate import RAGGenerator  # noqa: E402

BOLD, DIM, GREEN, CYAN, RESET = "\033[1m", "\033[2m", "\033[32m", "\033[36m", "\033[0m"


def show(ans):
    print(f"\n{GREEN}{BOLD}Answer:{RESET}\n{ans.answer}\n")
    print(f"{DIM}Sources (what the answer was built from):{RESET}")
    for s in ans.sources:
        print(f"  {CYAN}[{s['n']}]{RESET} {s['doc_id']}  "
              f"{DIM}({s['chunk_id']}, similarity {s['score']}){RESET}")


def main():
    print(f"{DIM}Loading the RAG system (index + local LLM)…{RESET}")
    gen = RAGGenerator()
    gen._load()  # warm up once so the first question isn't slow

    # one-shot mode
    if len(sys.argv) > 1:
        show(gen.answer(" ".join(sys.argv[1:])))
        return

    # interactive REPL
    print(f"{BOLD}Ask your documents anything.{RESET}  "
          f"{DIM}(blank line or Ctrl-D to quit){RESET}")
    while True:
        try:
            q = input(f"\n{BOLD}❯ {RESET}").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nbye.")
            break
        if not q:
            print("bye.")
            break
        show(gen.answer(q))


if __name__ == "__main__":
    main()
