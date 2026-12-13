"""Groq client behaviour with a mocked HTTP layer (no network, no key needed)."""
import pytest

from copilot import free_providers as fp


class Resp:
    def __init__(self, status, body=None, text=""):
        self.status_code, self._body, self.text, self.headers = status, body, text, {"retry-after": "0"}

    @property
    def ok(self):
        return self.status_code < 400

    def json(self):
        return self._body

    def raise_for_status(self):
        if not self.ok:
            raise RuntimeError(f"HTTP {self.status_code}")


def test_groq_falls_back_when_model_retired_and_retries_rate_limit(monkeypatch):
    calls = []
    replies = iter([
        Resp(404, text='{"error":{"message":"The model `old-model` does not exist"}}'),
        Resp(429),
        Resp(200, {"choices": [{"message": {"content": " answer [1] "}}]}),
    ])

    def fake_post(url, headers, json, timeout):
        calls.append(json["model"])
        return next(replies)

    monkeypatch.setattr(fp.requests, "post", fake_post)
    monkeypatch.setattr(fp.time, "sleep", lambda s: None)
    out = fp.groq_chat([{"role": "user", "content": "hi"}], "key", model="old-model")
    assert out == "answer [1]"
    assert calls == ["old-model", fp.FALLBACK_MODELS[0], fp.FALLBACK_MODELS[0]]


def test_groq_requires_key():
    with pytest.raises(RuntimeError):
        fp.groq_chat([], "")


def test_local_embedder_always_returns_unit_vectors():
    emb = fp.LocalEmbedder()  # falls back to hashing when the model can't be downloaded
    v = emb.embed(["annual leave policy", "aws budget alerts"])
    assert v.shape[0] == 2
    assert abs(float((v[0] ** 2).sum()) - 1) < 1e-4
