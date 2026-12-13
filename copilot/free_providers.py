"""Free-tier building blocks for the hosted demo.

- groq_chat: chat completions on Groq's free API (OpenAI-compatible), with model fallback
  in case a model is retired.
- LocalEmbedder: on-CPU embeddings with fastembed (BAAI/bge-small-en-v1.5, ~70 MB).
  It falls back to hashing embeddings if the model can't be downloaded, so the demo never crashes.
"""
from __future__ import annotations

import hashlib
import logging
import re
import time

import numpy as np
import requests

log = logging.getLogger(__name__)

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
FALLBACK_MODELS = ["llama-3.3-70b-versatile", "openai/gpt-oss-120b", "llama-3.1-8b-instant"]


def groq_chat(messages: list[dict], api_key: str, model: str = FALLBACK_MODELS[0],
              temperature: float = 0.1, max_tokens: int = 800) -> str:
    if not api_key:
        raise RuntimeError("GROQ_API_KEY is not set")
    errors = []
    for m in [model] + [x for x in FALLBACK_MODELS if x != model]:
        for attempt in range(2):
            r = requests.post(
                GROQ_URL,
                headers={"Authorization": f"Bearer {api_key}"},
                json={"model": m, "messages": messages, "temperature": temperature, "max_tokens": max_tokens},
                timeout=90,
            )
            if r.status_code == 429 and attempt == 0:  # free-tier rate limit: wait once, then retry
                time.sleep(min(float(r.headers.get("retry-after", 3)), 10))
                continue
            break
        if r.ok:
            return r.json()["choices"][0]["message"]["content"].strip()
        if r.status_code in (400, 404) and "model" in r.text.lower():
            errors.append(f"{m}: {r.text[:120]}")  # retired or unknown model: try the next one
            continue
        r.raise_for_status()
    raise RuntimeError("No Groq model available: " + " | ".join(errors))


def hashing_embed(texts: list[str], dims: int = 384) -> np.ndarray:
    out = np.zeros((len(texts), dims), dtype=np.float32)
    for i, t in enumerate(texts):
        for tok in re.findall(r"[a-z0-9]+", t.lower()):
            out[i, int(hashlib.md5(tok.encode()).hexdigest(), 16) % dims] += 1.0
    return out / np.clip(np.linalg.norm(out, axis=1, keepdims=True), 1e-12, None)


class LocalEmbedder:
    def __init__(self, model_name: str = "BAAI/bge-small-en-v1.5"):
        self.model_name = model_name
        try:
            from fastembed import TextEmbedding

            self._model = TextEmbedding(model_name=model_name)
            self.kind = "fastembed"
        except Exception as e:  # no network / package missing -> keep the demo alive
            log.warning("fastembed unavailable (%s); using hashing embeddings", e)
            self._model = None
            self.kind = "hashing"

    def embed(self, texts: list[str]) -> np.ndarray:
        if self._model is None:
            return hashing_embed(texts)
        vecs = np.array(list(self._model.embed(texts)), dtype=np.float32)
        return vecs / np.clip(np.linalg.norm(vecs, axis=1, keepdims=True), 1e-12, None)
