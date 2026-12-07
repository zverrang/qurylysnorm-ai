"""Grok (xAI) client with the same face as qn.llm.LLM: JSON answers, streaming, a chain of spare models.

xAI speaks the OpenAI Responses API at https://api.x.ai/v1. It has no embeddings, so the search
uses Gemini vectors when a Gemini key is set and BM25 alone otherwise.
"""
from __future__ import annotations

import base64
import copy
import json
import time
from typing import Iterator

from google.genai import types
from openai import APIConnectionError, APIStatusError, BadRequestError, OpenAI

BASE_URL = "https://api.x.ai/v1"
# grok-4.7 reads images (docs.grok.com, 2026-12); the older ones are spares when it is busy or not on the plan
GROK_MODELS = ["grok-4.7", "grok-4.6", "grok-4.5"]


def _strict(schema: dict) -> dict:
    """Pydantic JSON schema → strict structured-output schema: every property required, no extras, no defaults."""
    s = copy.deepcopy(schema)

    def walk(node):
        if isinstance(node, dict):
            node.pop("default", None)
            node.pop("title", None)
            if node.get("type") == "object" and "properties" in node:
                node["required"] = list(node["properties"])
                node["additionalProperties"] = False
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(s)
    return s


def _content(contents) -> list[dict]:
    """Gemini-style contents (a string, or a list of strings and image Parts) → Responses API input parts."""
    items = contents if isinstance(contents, list) else [contents]
    parts = []
    for it in items:
        if isinstance(it, str):
            parts.append({"type": "input_text", "text": it})
        elif isinstance(it, types.Part) and it.inline_data is not None:
            b64 = base64.b64encode(it.inline_data.data).decode()
            parts.append({"type": "input_image", "image_url": f"data:{it.inline_data.mime_type};base64,{b64}", "detail": "high"})
        elif isinstance(it, types.Part) and it.text:
            parts.append({"type": "input_text", "text": it.text})
    return [{"role": "user", "content": parts}]


def detail(e: Exception) -> str:
    """The status and the body xAI sent: the SDK message alone is often just «Error code: 400»."""
    body = ""
    try:
        body = e.response.text  # type: ignore[attr-defined]
    except Exception:
        pass
    return f"{getattr(e, 'status_code', '')} {body or e}".strip()[:400]


class GrokLLM:
    name = "Grok"

    def __init__(self, api_key: str, model: str | None = None):
        if not api_key:
            raise ValueError("XAI_API_KEY is empty")
        self.client = OpenAI(api_key=api_key, base_url=BASE_URL, timeout=180, max_retries=0)
        self.chat_model = model or GROK_MODELS[0]
        self.used_model = self.chat_model

    def _chain(self) -> list[str]:
        return [self.chat_model] + [m for m in GROK_MODELS if m != self.chat_model]

    def _with_fallback(self, call):
        last = None
        for model in self._chain():
            delay = 4.0
            for attempt in range(3):
                try:
                    result = call(model)
                    self.used_model = model
                    return result
                except APIStatusError as e:
                    last = e
                    if e.status_code in (404, 403):  # model not offered to this key: next model
                        break
                    if e.status_code in (429, 500, 502, 503, 504) and attempt < 2:
                        time.sleep(delay)
                        delay *= 2
                        continue
                    if e.status_code in (429, 500, 502, 503, 504):
                        break
                    raise
                except APIConnectionError as e:
                    last = e
                    if attempt < 2:
                        time.sleep(delay)
                        continue
                    break
        raise last

    def json(self, contents, schema, system: str, temperature: float = 0.2):
        inp = _content(contents)

        def strict(m):
            return self.client.responses.create(
                model=m, instructions=system, input=inp, temperature=temperature,
                text={"format": {"type": "json_schema", "name": schema.__name__, "schema": _strict(schema.model_json_schema()), "strict": True}},
            )

        def loose(m):  # if the schema is refused: plain JSON mode with the schema in the instructions
            return self.client.responses.create(
                model=m, instructions=system + "\n\nReturn ONLY a JSON object matching this JSON schema:\n"
                + json.dumps(schema.model_json_schema(), ensure_ascii=False),
                input=inp, temperature=temperature, text={"format": {"type": "json_object"}},
            )

        try:
            resp = self._with_fallback(strict)
        except BadRequestError as e1:
            try:
                resp = self._with_fallback(loose)
            except BadRequestError as e2:
                raise RuntimeError(f"strict: {detail(e1)} | json_object: {detail(e2)}") from e2
        text = resp.output_text.strip()
        if text.startswith("```"):
            text = text.strip("`").removeprefix("json").strip()
        return schema.model_validate_json(text)

    def stream(self, contents, system: str, temperature: float = 0.3) -> Iterator[str]:
        inp = _content(contents)

        def start(m):  # the error of a busy model comes with the first event, so open the stream inside the fallback
            it = iter(self.client.responses.create(model=m, instructions=system, input=inp,
                                                   temperature=temperature, stream=True))
            return next(it, None), it

        first, it = self._with_fallback(start)
        if getattr(first, "type", "") == "response.output_text.delta":
            yield first.delta
        for ev in it:
            if getattr(ev, "type", "") == "response.output_text.delta":
                yield ev.delta
            elif getattr(ev, "type", "") in ("response.failed", "error"):
                raise RuntimeError(f"Grok stream failed: {getattr(ev, 'response', ev)}")
