"""Runbook retrieval (FAISS) and LLM-generated incident analysis."""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

import faiss
import numpy as np

from copilot.llm import Provider


@dataclass
class Chunk:
    source: str
    title: str
    section: str
    text: str


@dataclass
class Retrieved:
    chunk: Chunk
    score: float


def split_runbooks(runbooks_dir: Path) -> list[Chunk]:
    """One chunk per '## ' section, prefixed with the runbook title for context."""
    chunks = []
    for path in sorted(runbooks_dir.glob("*.md")):
        text = path.read_text(encoding="utf-8")
        title_match = re.search(r"^# (.+)$", text, re.M)
        title = title_match.group(1).strip() if title_match else path.stem
        for part in re.split(r"^## ", text, flags=re.M)[1:]:
            heading, _, body = part.partition("\n")
            chunks.append(Chunk(path.name, title, heading.strip(), f"{title} - {heading.strip()}\n{body.strip()}"))
    return chunks


class RunbookIndex:
    def __init__(self, provider: Provider, runbooks_dir: Path, cache_dir: Path | None = None):
        self.provider = provider
        self.chunks = split_runbooks(runbooks_dir)
        if not self.chunks:
            raise ValueError(f"No runbooks found in {runbooks_dir}")
        vectors = self._embed_with_cache([c.text for c in self.chunks], cache_dir)
        self.index = faiss.IndexFlatIP(vectors.shape[1])  # inner product == cosine on unit vectors
        self.index.add(vectors)

    def _embed_with_cache(self, texts: list[str], cache_dir: Path | None) -> np.ndarray:
        # The key covers the provider/model settings and the text, so a change to either re-embeds.
        model_id = type(self.provider).__name__ + repr(getattr(self.provider, "s", ""))
        key = hashlib.sha1((model_id + "\x00".join(texts)).encode()).hexdigest()[:16]
        path = cache_dir / f"runbooks_{key}.npy" if cache_dir else None
        if path and path.exists():
            return np.load(path)
        vectors = np.ascontiguousarray(self.provider.embed(texts), dtype=np.float32)
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)
            np.save(path, vectors)
        return vectors

    def search(self, query: str, k: int = 4) -> list[Retrieved]:
        q = np.ascontiguousarray(self.provider.embed([query]), dtype=np.float32)
        scores, ids = self.index.search(q, min(k, len(self.chunks)))
        return [Retrieved(self.chunks[i], float(s)) for s, i in zip(scores[0], ids[0], strict=True) if i >= 0]


INCIDENT_SYSTEM = """You are an experienced AWS site reliability engineer.
Using ONLY the numbered runbook excerpts and the incident data, write a short incident analysis with these sections:
**Most likely cause**, **What to check first** (numbered steps), **Fix now**, **Prevent it**.
Cite runbook excerpts like [1]. Be specific to the metrics given. If the runbooks do not cover it, say so."""

ASK_SYSTEM = """You are a cloud operations copilot. Answer the engineer's question using the current
monitoring summary and the numbered runbook excerpts. Cite excerpts like [1]. Be concise and practical.
If the information is not available, say so instead of guessing."""


def format_context(hits: list[Retrieved]) -> str:
    return "\n\n".join(f"[{i}] ({h.chunk.source} / {h.chunk.section})\n{h.chunk.text}" for i, h in enumerate(hits, 1))


def explain(description: str, index: RunbookIndex, provider: Provider, k: int = 4,
            query: str | None = None) -> tuple[str, list[Retrieved]]:
    """Retrieve with the short `query` (if given), generate from the full numeric description."""
    hits = index.search(query or description, k)
    prompt = f"Incident:\n{description}\n\nRunbook excerpts:\n{format_context(hits)}"
    return provider.chat(INCIDENT_SYSTEM, prompt), hits


def ask(question: str, situation: str, index: RunbookIndex, provider: Provider,
        k: int = 4) -> tuple[str, list[Retrieved]]:
    hits = index.search(question, k)
    prompt = (f"Current monitoring summary:\n{situation}\n\nRunbook excerpts:\n{format_context(hits)}"
              f"\n\nQuestion: {question}")
    return provider.chat(ASK_SYSTEM, prompt), hits
