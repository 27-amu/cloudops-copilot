from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _env(name: str, default: str) -> str:
    return os.environ.get(name, default)


@dataclass(frozen=True)
class Settings:
    data_source: str = field(default_factory=lambda: _env("DATA_SOURCE", "synthetic"))  # synthetic | aws
    metrics_config: Path = field(default_factory=lambda: Path(_env("METRICS_CONFIG", str(ROOT / "metrics.yaml"))))
    lookback_days: int = field(default_factory=lambda: int(_env("LOOKBACK_DAYS", "30")))
    cost_lookback_days: int = field(default_factory=lambda: int(_env("COST_LOOKBACK_DAYS", "90")))
    aws_region: str = field(default_factory=lambda: _env("AWS_REGION", "us-east-1"))

    z_threshold: float = field(default_factory=lambda: float(_env("Z_THRESHOLD", "5.0")))
    cost_z_threshold: float = field(default_factory=lambda: float(_env("COST_Z_THRESHOLD", "4.0")))
    cost_min_delta: float = field(default_factory=lambda: float(_env("COST_MIN_DELTA_USD", "5")))

    runbooks_dir: Path = field(default_factory=lambda: Path(_env("RUNBOOKS_DIR", str(ROOT / "knowledge" / "runbooks"))))
    cache_dir: Path = field(default_factory=lambda: Path(_env("CACHE_DIR", str(ROOT / ".cache"))))
    top_k: int = field(default_factory=lambda: int(_env("TOP_K", "4")))

    # ollama | bedrock | groq (free hosted demo) | fake. Defaults to groq when a GROQ_API_KEY is present.
    llm_provider: str = field(
        default_factory=lambda: _env("LLM_PROVIDER", "groq" if os.environ.get("GROQ_API_KEY") else "ollama")
    )
    groq_api_key: str = field(default_factory=lambda: _env("GROQ_API_KEY", ""))
    groq_model: str = field(default_factory=lambda: _env("GROQ_MODEL", "llama-3.3-70b-versatile"))
    bedrock_chat_model: str = field(default_factory=lambda: _env("BEDROCK_CHAT_MODEL", "amazon.nova-lite-v1:0"))
    bedrock_embed_model: str = field(
        default_factory=lambda: _env("BEDROCK_EMBED_MODEL", "amazon.titan-embed-text-v2:0")
    )
    ollama_url: str = field(default_factory=lambda: _env("OLLAMA_URL", "http://localhost:11434"))
    ollama_chat_model: str = field(default_factory=lambda: _env("OLLAMA_CHAT_MODEL", "llama3.1:8b"))
    ollama_embed_model: str = field(default_factory=lambda: _env("OLLAMA_EMBED_MODEL", "nomic-embed-text"))

    sns_topic_arn: str = field(default_factory=lambda: _env("SNS_TOPIC_ARN", ""))


def get_settings() -> Settings:
    return Settings()
