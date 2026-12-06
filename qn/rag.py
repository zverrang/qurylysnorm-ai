"""Search the norms: FAISS (meaning) + BM25 (exact words and numbers), merged by reciprocal rank."""
from __future__ import annotations

import json
import math
import re
from collections import Counter
from pathlib import Path

import numpy as np

try:
    import faiss  # type: ignore
except Exception:  # faiss is optional: numpy does the same on this size
    faiss = None

TOKEN = re.compile(r"[0-9]+(?:[.,][0-9]+)*|[a-zа-яёәғқңөұүһі]{2,}", re.I)


def tokens(text: str) -> list[str]:
    out = []
    for t in TOKEN.findall(text.lower()):
        out.append(t[:6] if t[0].isalpha() else t.replace(",", "."))  # crude stem: Kazakh and Russian endings
    return out


class BM25:
    def __init__(self, docs: list[list[str]], k1: float = 1.4, b: float = 0.75):
        self.k1, self.b = k1, b
        self.tf = [Counter(d) for d in docs]
        self.len = np.array([len(d) for d in docs], dtype="float32")
        self.avg = float(self.len.mean() or 1)
        df = Counter(t for d in self.tf for t in d)
        n = len(docs)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def scores(self, q: list[str]) -> np.ndarray:
        s = np.zeros(len(self.tf), dtype="float32")
        for t in set(q):
            idf = self.idf.get(t)
            if not idf:
                continue
            for i, tf in enumerate(self.tf):
                f = tf.get(t)
                if f:
                    s[i] += idf * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * self.len[i] / self.avg))
        return s


class NormIndex:
    def __init__(self, folder: Path):
        self.chunks = [json.loads(l) for l in (folder / "chunks.jsonl").read_text(encoding="utf-8").splitlines() if l]
        self.vectors = np.load(folder / "vectors.npy").astype("float32")
        self.meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
        self.query_vectors: dict[str, np.ndarray] = {}
        if (folder / "queries.json").exists():
            qs = json.loads((folder / "queries.json").read_text(encoding="utf-8"))
            self.query_vectors = dict(zip(qs, np.load(folder / "queries.npy").astype("float32")))
        self.bm25 = BM25([tokens(c["code"] + " " + c["clause"] + " " + c["text"]) for c in self.chunks])
        if faiss is not None:
            self.faiss = faiss.IndexFlatIP(self.vectors.shape[1])
            self.faiss.add(self.vectors)
        else:
            self.faiss = None

    @property
    def sources(self) -> list[dict]:
        return self.meta.get("sources", [])

    def _dense(self, qv: np.ndarray, n: int) -> list[int]:
        if self.faiss is not None:
            _, idx = self.faiss.search(qv.reshape(1, -1), n)
            return [int(i) for i in idx[0] if i >= 0]
        return list(np.argsort(-(self.vectors @ qv))[:n])

    def search(self, query: str, qv: np.ndarray | None, k: int = 6, lang: str | None = None, codes: list[str] | None = None) -> list[dict]:
        """qv=None: no query vector (no Gemini key or no quota) — BM25 alone."""
        n = min(60, len(self.chunks))
        dense = self._dense(qv, n) if qv is not None else []
        sparse = list(np.argsort(-self.bm25.scores(tokens(query)))[:n])
        score: dict[int, float] = {}
        for rank, i in enumerate(dense):
            score[i] = score.get(i, 0) + 1 / (60 + rank)
        for rank, i in enumerate(sparse):
            score[i] = score.get(i, 0) + 1 / (60 + rank)
        out = []
        for i, s in sorted(score.items(), key=lambda x: -x[1]):
            c = self.chunks[i]
            if codes and c["code"] not in codes:
                continue
            if lang and c["lang"] != lang:
                continue
            out.append({**c, "score": round(s, 4)})
            if len(out) >= k:
                break
        return out


def context_block(chunks: list[dict]) -> str:
    parts = []
    for i, c in enumerate(chunks, 1):
        where = f", п. {c['clause']}" if c["clause"] else ""
        parts.append(f"[{i}] {c['code']} «{c['title']}»{where}\n{c['text']}")
    return "\n\n".join(parts)
