"""Several AI providers behind one face: the chosen one answers, the others are spares.

Each provider has json() and stream(); vectors for the search come from Gemini only
(xAI has no embeddings), and when Gemini is absent or out of quota the search falls back to BM25.
"""
from __future__ import annotations

from typing import Iterator

import numpy as np


def _detail(e: Exception) -> str:
    body = ""
    try:
        body = e.response.text  # an HTTP error of the SDK: the body says why
    except Exception:
        pass
    return (body or str(e))[:400]


class AI:
    def __init__(self, providers: dict, order: list[str], embedder=None):
        """providers: {"Gemini": LLM, "Grok": GrokLLM}; order: names, the chosen one first; embedder: a Gemini LLM or None."""
        self.providers = providers
        self.order = [n for n in order if n in providers]
        self.embedder = embedder
        self.used = self.order[0] if self.order else ""
        self.failed: list[str] = []  # why the chosen provider was skipped, shown next to the answer

    @property
    def used_model(self) -> str:
        p = self.providers.get(self.used)
        return f"{self.used} · {p.used_model}" if p else ""

    @property
    def embed_model(self) -> str:
        return self.embedder.embed_model if self.embedder else "BM25"

    def _try(self, fn):
        last = None
        for name in self.order:
            try:
                out = fn(self.providers[name])
                self.used = name
                return out
            except Exception as e:  # busy, out of quota, bad key: the next provider
                last = e
                msg = f"{name}: {e.__class__.__name__}: {_detail(e)}"
                if msg not in self.failed:
                    self.failed.append(msg)
        raise last if last else RuntimeError("no AI provider configured")

    def json(self, contents, schema, system: str, temperature: float = 0.2):
        return self._try(lambda p: p.json(contents, schema, system, temperature))

    def stream(self, contents, system: str, temperature: float = 0.3) -> Iterator[str]:
        def start(p):  # open the stream and take the first piece, so a failing provider is skipped before any text is shown
            it = iter(p.stream(contents, system, temperature))
            return next(it, ""), it

        first, it = self._try(start)
        if first:
            yield first
        yield from it

    def embed(self, texts, task: str = "RETRIEVAL_QUERY") -> np.ndarray:
        if not self.embedder:
            raise RuntimeError("no embedding model")
        return self.embedder.embed(texts, task)

    def embed_one(self, text: str):
        """A query vector, or None (then the search uses BM25 only)."""
        try:
            return self.embed([text])[0]
        except Exception:
            return None
