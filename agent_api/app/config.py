from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATA_DIR = REPO_ROOT / "data"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="BIDBOX_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "bid-box-agent-api"
    environment: str = "development"

    data_dir: Path = Field(default=DEFAULT_DATA_DIR)
    db_path: Path = Field(default=DEFAULT_DATA_DIR / "bidbox.sqlite3")
    upload_dir: Path = Field(default=DEFAULT_DATA_DIR / "uploads")
    reports_dir: Path = Field(default=DEFAULT_DATA_DIR / "reports")

    # LiteLLM / OpenAI-compatible gateway
    litellm_base_url: str = "http://litellm:4000/v1"
    litellm_api_key: str = "sk-bidbox-local"
    chat_model: str = "procurement-chat"
    embedding_model: str = "nomic-embed-text"
    embedding_backend: str = "litellm"  # litellm | hash
    model_name: str = "procurement-agent"
    request_timeout_seconds: float = 180.0

    # Agent runtime
    runner: str = "baseline"
    hermes_base_url: str | None = None
    hermes_model: str = "procurement-agent"
    max_tool_steps: int = 8
    prompt_version: str = "2026-12-03.1"

    # Retrieval
    vector_backend: str = "memory"  # memory | chroma
    chroma_host: str = "chromadb"
    chroma_port: int = 8000
    chroma_path: str | None = None
    embedding_dimensions: int = 256
    chunk_size: int = 900
    chunk_overlap: int = 120
    retrieval_top_k: int = 6
    dense_weight: float = 0.6
    keyword_weight: float = 0.4
    retrieval_rerank: bool = True
    section_boost_weight: float = 0.006

    # Compliance / escalation
    confidence_threshold: float = 0.70
    near_expiry_days: int = 30
    extraction_retries: int = 2
    extraction_batch_chunks: int = 6
    # Demo mode pre-extracts the synthetic requirements and uses deterministic
    # evidence rules first, keeping the local CPU demo responsive.
    demo_fast: bool = False

    # Access control
    api_key: str = "dev-api-key"
    officer_id: str = "officer-local"
    officer_name: str = "Procurement Officer"

    searxng_url: str = "http://searxng:8080"
    enable_web_lookup: bool = True

    @property
    def regulations_dir(self) -> Path:
        return self.data_dir / "regulations"

    @property
    def tender_dir(self) -> Path:
        return self.data_dir / "tender"

    @property
    def suppliers_dir(self) -> Path:
        return self.data_dir / "suppliers"

    @property
    def eval_dir(self) -> Path:
        return self.data_dir / "eval"

    def ensure_directories(self) -> None:
        for path in (
            self.data_dir,
            self.upload_dir,
            self.reports_dir,
            self.db_path.parent,
        ):
            path.mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    return Settings()
