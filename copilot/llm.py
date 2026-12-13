"""Chat + embedding providers: Ollama (local), Amazon Bedrock, or a deterministic fake for tests."""
from __future__ import annotations

import hashlib
import json
import re
from typing import Protocol

import numpy as np

from copilot.config import Settings


class Provider(Protocol):
    def embed(self, texts: list[str]) -> np.ndarray: ...

    def chat(self, system: str, prompt: str) -> str: ...


def _normalize(v) -> np.ndarray:
    a = np.asarray(v, dtype=np.float32)
    return a / np.clip(np.linalg.norm(a, axis=1, keepdims=True), 1e-12, None)


class OllamaProvider:
    def __init__(self, s: Settings):
        import requests

        self.s, self.http = s, requests.Session()

    def embed(self, texts):
        r = self.http.post(f"{self.s.ollama_url}/api/embed",
                           json={"model": self.s.ollama_embed_model, "input": texts}, timeout=120)
        r.raise_for_status()
        return _normalize(r.json()["embeddings"])

    def chat(self, system, prompt):
        r = self.http.post(
            f"{self.s.ollama_url}/api/chat",
            json={"model": self.s.ollama_chat_model, "stream": False, "options": {"temperature": 0.2},
                  "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}]},
            timeout=300,
        )
        r.raise_for_status()
        return r.json()["message"]["content"].strip()


class BedrockProvider:
    def __init__(self, s: Settings):
        import boto3

        self.s = s
        self.client = boto3.client("bedrock-runtime", region_name=s.aws_region)

    def embed(self, texts):
        out = []
        for t in texts:
            resp = self.client.invoke_model(modelId=self.s.bedrock_embed_model,
                                            body=json.dumps({"inputText": t, "dimensions": 512, "normalize": True}))
            out.append(json.loads(resp["body"].read())["embedding"])
        return _normalize(out)

    def chat(self, system, prompt):
        resp = self.client.converse(
            modelId=self.s.bedrock_chat_model,
            system=[{"text": system}],
            messages=[{"role": "user", "content": [{"text": prompt}]}],
            inferenceConfig={"maxTokens": 900, "temperature": 0.2},
        )
        return resp["output"]["message"]["content"][0]["text"].strip()


class FakeProvider:
    def embed(self, texts):
        out = np.zeros((len(texts), 256), dtype=np.float32)
        for i, t in enumerate(texts):
            for tok in re.findall(r"[a-z0-9]+", t.lower()):
                out[i, int(hashlib.md5(tok.encode()).hexdigest(), 16) % 256] += 1
        return _normalize(out)

    def chat(self, system, prompt):
        return "Likely cause: see [1]. Checks: review the metrics. Fix: follow runbook [1]."


class GroqProvider:
    """Free hosted demo: Groq for analysis, local fastembed model for runbook embeddings."""

    def __init__(self, s: Settings):
        from copilot.free_providers import LocalEmbedder

        self.s = s
        self.embedder = LocalEmbedder()

    def embed(self, texts):
        return self.embedder.embed(texts)

    def chat(self, system, prompt):
        from copilot.free_providers import groq_chat

        return groq_chat([{"role": "system", "content": system}, {"role": "user", "content": prompt}],
                         self.s.groq_api_key, self.s.groq_model, temperature=0.2, max_tokens=900)


def get_provider(s: Settings) -> Provider:
    if s.llm_provider == "ollama":
        return OllamaProvider(s)
    if s.llm_provider == "bedrock":
        return BedrockProvider(s)
    if s.llm_provider == "groq":
        return GroqProvider(s)
    if s.llm_provider == "fake":
        return FakeProvider()
    raise ValueError(f"Unknown LLM_PROVIDER {s.llm_provider!r}")
