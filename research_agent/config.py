import os
from dataclasses import dataclass
from pathlib import Path


@dataclass
class Settings:
    ollama_host: str = "http://127.0.0.1:11434"
    model: str = "llama3.1:8b"
    max_steps: int = 4
    max_calls: int = 4
    tool_timeout: float = 20
    llm_timeout: float = 120
    retries: int = 2
    mode: str = "multi"
    trace_dir: Path = Path("evals/outputs")
    user_agent: str = "titan-research-agent/0.1 (https://github.com/mikeyang923/titan)"
    fred_api_key: str | None = None
    arxiv_interval: float = 3.0

    @classmethod
    def from_env(cls) -> "Settings":
        key = os.environ.get("FRED_API_KEY", "").strip() or None
        return cls(
            ollama_host=os.environ.get("OLLAMA_HOST", cls.ollama_host).rstrip("/"),
            model=os.environ.get("OLLAMA_MODEL", cls.model),
            max_steps=int(os.environ.get("RESEARCH_MAX_STEPS", cls.max_steps)),
            fred_api_key=key,
        )
