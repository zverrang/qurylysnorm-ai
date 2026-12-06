"""Build the knowledge base (RAG): chunks of the norms + Gemini embeddings.

Run once after fetch_norms.py:
    python scripts/build_index.py            (key from .streamlit/secrets.toml or GEMINI_API_KEY)
It can be stopped and started again: finished batches are kept in data/index/partial.npy.
"""
from __future__ import annotations

import json
import math
import os
import sys
import time
import tomllib
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from qn.chunking import chunk, embed_text  # noqa: E402
from qn.llm import LLM  # noqa: E402
from qn.plan import all_queries  # noqa: E402

NORMS = ROOT / "data" / "norms"
INDEX = ROOT / "data" / "index"


def api_key() -> str:
    if os.environ.get("GEMINI_API_KEY"):
        return os.environ["GEMINI_API_KEY"]
    sec = ROOT / ".streamlit" / "secrets.toml"
    if sec.exists():
        return tomllib.loads(sec.read_text(encoding="utf-8")).get("GEMINI_API_KEY", "")
    return ""


def main() -> None:
    INDEX.mkdir(parents=True, exist_ok=True)
    sources = json.loads((NORMS / "sources.json").read_text(encoding="utf-8"))
    chunks = []
    for s in sources:
        text = (NORMS / s["file"]).read_text(encoding="utf-8")
        part = chunk(text, s["code"], s["title"])
        for c in part:
            c["url"] = s["url"]
        chunks.extend(part)
        print(f"{s['code']}: {len(part)} chunks")
    for i, c in enumerate(chunks):
        c["id"] = i
    print("total", len(chunks))

    model = os.environ.get("EMBED_MODEL", "gemini-embedding-001")
    llm = LLM(api_key(), chat_model="not-needed-here", embed_model=model)
    print("embedding model:", llm.embed_model)
    partial = INDEX / "partial.npy"
    stamp = INDEX / "partial.json"
    texts = [embed_text(c) for c in chunks]
    sig = {"model": model, "count": len(texts), "first": texts[0][:80]}
    # a partial file from another model or other chunks would poison the index
    if partial.exists() and (not stamp.exists() or json.loads(stamp.read_text(encoding="utf-8")) != sig):
        partial.unlink()
    stamp.write_text(json.dumps(sig, ensure_ascii=False), encoding="utf-8")
    done = np.load(partial) if partial.exists() else np.zeros((0, 768), dtype="float32")
    # free tier: 100 texts and 30 000 tokens a minute (Cyrillic ≈ 1.5 characters per token),
    # so each minute takes as many texts as fit in ~26 000 tokens, then waits for the next minute
    budget, period = 26_000, 62
    est = [len(s) / 1.5 + 20 for s in texts]
    while len(done) < len(texts):
        started = time.time()
        i, tok = len(done), 0.0
        j = i
        while j < len(texts) and j - i < 90 and tok + est[j] <= budget:
            tok += est[j]
            j += 1
        j = max(j, i + 1)
        v = llm.embed(texts[i:j], task="RETRIEVAL_DOCUMENT")
        done = np.vstack([done, v])
        np.save(partial, done)
        left = sum(est[len(done):])
        print(f"embedded {len(done)}/{len(texts)} · about {math.ceil(left / budget)} min left", flush=True)
        if len(done) < len(texts):
            time.sleep(max(0, period - (time.time() - started)))

    time.sleep(period)  # the fixed plan-check queries, embedded as queries
    qv = llm.embed(all_queries(), task="RETRIEVAL_QUERY")
    print(f"query vectors: {len(qv)}")
    np.save(INDEX / "vectors.npy", done.astype("float32"))
    np.save(INDEX / "queries.npy", qv.astype("float32"))
    (INDEX / "queries.json").write_text(json.dumps(all_queries(), ensure_ascii=False, indent=1), encoding="utf-8")
    with open(INDEX / "chunks.jsonl", "w", encoding="utf-8") as f:
        for c in chunks:
            f.write(json.dumps(c, ensure_ascii=False) + "\n")
    (INDEX / "meta.json").write_text(json.dumps({"embed_model": llm.embed_model, "dim": int(done.shape[1]),
                                                  "count": len(chunks), "sources": sources},
                                                 ensure_ascii=False, indent=2), encoding="utf-8")
    partial.unlink(missing_ok=True)
    stamp.unlink(missing_ok=True)
    print("index ready:", INDEX)


if __name__ == "__main__":
    main()
