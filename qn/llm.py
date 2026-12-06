"""Gemini client: model choice, retries on rate limits, JSON answers, streaming and embeddings."""
from __future__ import annotations

import re
import time
from typing import Iterator, Sequence

import numpy as np
from google import genai
from google.genai import errors, types

EMBED_DIM = 768

# preferred names first; when none is offered the newest matching model from the account's list is used
# 3.6-flash: reads a plan in ~15 s on the free tier; 3.7/3.8 were tried and answered in minutes or timed out (2026-12)
CHAT_PREFS = ["gemini-3.6-flash", "gemini-3.5-flash", "gemini-flash-latest"]
# the free tier gives each flash model only ~20 requests a day; flash-lite has more, 3.7 is slow, so it goes last
FALLBACKS = ["gemini-3.6-flash", "gemini-3.5-flash", "gemini-3.1-flash-lite", "gemini-3.7-flash"]
EMBED_PREFS =["gemini-embedding-2", "gemini-embedding-001"]


def _version_key(name: str) -> tuple:
    nums = re.findall(r"\d+(?:\.\d+)?", name)
    return tuple(float(n) for n in nums[:2]) or (0.0,)


class LLM:
    def __init__(self, api_key: str, chat_model: str | None = None, embed_model: str | None = None):
        if not api_key:
            raise ValueError("GEMINI_API_KEY is empty")
        self.client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=180_000))
        self._probe = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=20_000))
        self.chat_model = chat_model or self._pick(CHAT_PREFS, "generateContent", chat=True)
        self.embed_model = embed_model or self._pick(EMBED_PREFS, "embedContent", chat=False)
        self.used_model = self.chat_model

    # ---- model choice -------------------------------------------------------
    def _pick(self, prefs: Sequence[str], action: str, chat: bool) -> str:
        try:
            models = list(self.client.models.list())
        except Exception:
            return prefs[0]
        names = {}
        for m in models:
            n = (m.name or "").split("/")[-1]
            acts = getattr(m, "supported_actions", None) or []
            if not acts or action in acts:
                names[n] = m
        if chat:
            cands = [n for n in names if "flash" in n and not re.search(r"lite|image|tts|live|audio|thinking|exp|omni|preview", n)]
        else:
            cands = [n for n in names if "embedding" in n]
        # preferred (tested, fast) names first, then the newest others; keep the first one this key may really call
        order = [p for p in prefs if p in names] + [n for n in sorted(cands, key=_version_key, reverse=True) if n not in prefs]
        if chat and order:  # no test call: a busy chat model is handled by the fallback chain at call time
            return order[0]
        for n in order[:4]:
            if self._works(n, chat):
                return n
        return order[0] if order else prefs[0]

    def _works(self, model: str, chat: bool) -> bool:
        try:
            if chat:
                self._probe.models.generate_content(model=model, contents="Say OK",
                                                    config=types.GenerateContentConfig(max_output_tokens=50))
            else:
                self._probe.models.embed_content(model=model, contents=["ok"],
                                                 config=types.EmbedContentConfig(output_dimensionality=EMBED_DIM))
            return True
        except Exception:
            return False

    # ---- calls with retry ---------------------------------------------------
    @staticmethod
    def _retry(fn, tries: int = 6):
        delay = 4.0
        for attempt in range(tries):
            try:
                return fn()
            except errors.ClientError as e:  # 4xx
                if getattr(e, "code", None) != 429 or attempt == tries - 1:
                    raise
                if "PerDay" in str(e):  # the day's quota is spent: waiting will not help, go to the spare model at once
                    raise
                m = re.search(r"retry in ([\d.]+)s|\"retryDelay\": \"(\d+)s\"", str(e))
                wait = float(next(g for g in m.groups() if g)) + 1 if m else delay
                time.sleep(min(wait, 65))
                delay = min(delay * 2, 60)
            except errors.ServerError:
                if attempt == tries - 1:
                    raise
                time.sleep(delay)
                delay = min(delay * 2, 60)

    def _chain(self) -> list[str]:
        """The chosen model first, then spares for when Google answers 503 'high demand' or a model's daily quota is spent."""
        return [self.chat_model] + [m for m in FALLBACKS if m != self.chat_model]

    def _with_fallback(self, call):
        last = None
        for model in self._chain():
            try:
                result = self._retry(lambda: call(model), tries=3)
                self.used_model = model
                return result
            except (errors.ServerError, errors.ClientError) as e:
                code = getattr(e, "code", None)
                if isinstance(e, errors.ClientError) and code not in (404, 429):
                    raise
                last = e
        raise last

    def json(self, contents, schema, system: str, temperature: float = 0.2):
        cfg = types.GenerateContentConfig(
            system_instruction=system, temperature=temperature,
            response_mime_type="application/json", response_schema=schema,
        )
        resp = self._with_fallback(lambda m: self.client.models.generate_content(model=m, contents=contents, config=cfg))
        if resp.parsed is not None:
            return resp.parsed
        return schema.model_validate_json(resp.text)

    def stream(self, contents, system: str, temperature: float = 0.3) -> Iterator[str]:
        cfg = types.GenerateContentConfig(system_instruction=system, temperature=temperature)

        def start(m):  # the error of a busy model comes with the first piece, so fetch it inside the fallback
            it = iter(self.client.models.generate_content_stream(model=m, contents=contents, config=cfg))
            return next(it, None), it

        first, it = self._with_fallback(start)
        if first is not None and first.text:
            yield first.text
        for chunk in it:
            if chunk.text:
                yield chunk.text

    def embed(self, texts: Sequence[str], task: str = "RETRIEVAL_QUERY", batch: int = 100) -> np.ndarray:
        out = []
        cfg = types.EmbedContentConfig(task_type=task, output_dimensionality=EMBED_DIM)
        for i in range(0, len(texts), batch):
            # one Content per text: a plain list of strings is read by multimodal models as ONE input
            part = [types.Content(parts=[types.Part(text=s)]) for s in texts[i:i + batch]]
            resp = self._retry(lambda: self.client.models.embed_content(model=self.embed_model, contents=part, config=cfg))
            if len(resp.embeddings) != len(part):  # fall back to one call per text
                for p in part:
                    r = self._retry(lambda: self.client.models.embed_content(model=self.embed_model, contents=[p], config=cfg))
                    out.append(r.embeddings[0].values)
            else:
                out.extend(e.values for e in resp.embeddings)
        v = np.asarray(out, dtype="float32")
        v /= np.linalg.norm(v, axis=1, keepdims=True) + 1e-9
        return v


def image_part(data: bytes, mime: str = "image/png") -> types.Part:
    return types.Part.from_bytes(data=data, mime_type=mime)
