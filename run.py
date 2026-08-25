#!/usr/bin/env python3
"""
One place to run the whole pipeline — no Makefile, just Python.

Usage:
    python run.py setup      # once: create .venv + install dependencies
    python run.py offline    # run the full build: ingest -> parse -> chunk -> embed -> index
    python run.py inspect     # show each stage's output + what it passes to the next step
    python run.py demo        # run a sample semantic search
    python run.py             # list all commands

You can also run any single stage: python run.py ingest | parse | chunk | embed | index

Why this file exists: it sets the cache locations to the external disk (so nothing
fills the Mac disk) and then just runs the right script for you. Nothing magic —
open it and you can see exactly what each command does.
"""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV_PY = ROOT / ".venv" / "bin" / "python"   # the Python inside our virtualenv

# Keep all heavy downloads/caches on the external disk (Mac system disk is near-full).
ENV = {
    **os.environ,
    "HF_HOME": str(ROOT / ".cache" / "huggingface"),
    "TMPDIR": str(ROOT / ".cache" / "tmp"),
    "PIP_NO_CACHE_DIR": "1",
}

# Each stage = (command name, what it does, python module to run).
STAGES = [
    ("ingest", "1. download raw docs      -> data/raw/, manifest.jsonl", "src.ingest.download"),
    ("parse",  "2. extract clean text     -> data/parsed/, parsed.jsonl", "src.ingest.parse"),
    ("chunk",  "3. split into chunks      -> data/chunks.jsonl",          "src.chunk.chunker"),
    ("embed",  "4. chunks -> vectors      -> data/embeddings.npy",        "src.embed.embed"),
    ("index",  "5. build vector store     -> data/faiss.index",           "src.store.build_index"),
]
STAGE_MODULE = {name: mod for name, _, mod in STAGES}


def run(args: list[str]):
    """Run a command inside the venv, on the external-disk cache, from the repo root."""
    print(f"\n$ {' '.join(str(a) for a in args)}")
    result = subprocess.run(args, env=ENV, cwd=ROOT)
    if result.returncode != 0:
        sys.exit(result.returncode)


def need_venv():
    if not VENV_PY.exists():
        sys.exit("No virtualenv yet. Run:  python run.py setup")


def cmd_setup():
    print("Creating virtualenv and installing dependencies (all on the external disk)…")
    run([sys.executable, "-m", "venv", str(ROOT / ".venv")])
    run([str(VENV_PY), "-m", "pip", "install", "--no-cache-dir",
         "-r", str(ROOT / "requirements.txt")])
    print("\n✅ Setup done. Next:  python run.py offline")


def cmd_stage(name: str):
    need_venv()
    run([str(VENV_PY), "-m", STAGE_MODULE[name]])


def cmd_offline():
    need_venv()
    for name, desc, _ in STAGES:
        print("\n" + "─" * 70 + f"\n▶ {name}: {desc}\n" + "─" * 70)
        cmd_stage(name)
    print("\n✅ Offline pipeline complete. See it with:  python run.py inspect")


def cmd_inspect():
    need_venv()
    run([str(VENV_PY), str(ROOT / "tools" / "show_pipeline.py")])


def cmd_demo():
    need_venv()
    run([str(VENV_PY), "-m", "src.store.vector_store"])


def usage():
    print(__doc__.strip())
    print("\nCommands:")
    print(f"  {'setup':<10} create .venv + install dependencies")
    for name, desc, _ in STAGES:
        print(f"  {name:<10} {desc}")
    print(f"  {'offline':<10} run all 5 stages above, in order")
    print(f"  {'inspect':<10} show each stage's output + the handoff to the next")
    print(f"  {'demo':<10} run a sample semantic search")


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "help"
    if cmd == "setup":
        cmd_setup()
    elif cmd in STAGE_MODULE:
        cmd_stage(cmd)
    elif cmd == "offline":
        cmd_offline()
    elif cmd == "inspect":
        cmd_inspect()
    elif cmd == "demo":
        cmd_demo()
    else:
        usage()
        if cmd not in ("help", "-h", "--help"):
            sys.exit(f"\nUnknown command: {cmd!r}")


if __name__ == "__main__":
    main()
