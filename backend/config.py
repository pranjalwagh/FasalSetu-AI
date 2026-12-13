"""Application configuration and dynamic domain-pack loader."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Runtime settings loaded from environment variables and `.env`."""

    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    GOOGLE_GENAI_USE_VERTEXAI: int = 1
    GOOGLE_CLOUD_PROJECT: str = "your-gcp-project-id"
    GOOGLE_CLOUD_LOCATION: str = "global"
    GEMINI_LIVE_LOCATION: str = "us-central1"
    CLOUD_RUN_REGION: str = "asia-south1"

    GEMINI_MODEL: str = "gemini-3-flash-preview"
    GEMINI_LIVE_MODEL: str = "gemini-live-2.5-flash-native-audio"
    EMBEDDING_MODEL: str = "text-embedding-004"

    ACTIVE_DOMAIN_PACK: str = "pmfby_agri"
    USE_LOCAL_EMULATOR: bool = True

    VERTEX_RAG_CORPUS_ID: str = ""
    MODEL_ARMOR_TEMPLATE_ID: str = ""
    FIRESTORE_DATABASE: str = "(default)"
    GCS_BUCKET_NAME: str = "fasalsetu-evidence-bucket"

    OTEL_PYTHON_LOGGING_AUTO_INSTRUMENTATION_ENABLED: bool = True
    ADK_CAPTURE_MESSAGE_CONTENT_IN_SPANS: bool = True

    @property
    def google_cloud_location(self) -> str:
        return self.GOOGLE_CLOUD_LOCATION

    @property
    def gemini_live_location(self) -> str:
        return self.GEMINI_LIVE_LOCATION

    @property
    def base_dir(self) -> Path:
        return BASE_DIR

    @property
    def domain_pack_dir(self) -> Path:
        return BASE_DIR / "domain_packs" / self.ACTIVE_DOMAIN_PACK

    @property
    def policy_path(self) -> Path:
        return self.domain_pack_dir / "policy.yaml"

    @property
    def mock_policies_path(self) -> Path:
        return self.domain_pack_dir / "mock_policies.json"

    @property
    def guidelines_path(self) -> Path:
        return self.domain_pack_dir / "pmfby_guidelines.md"

    @property
    def local_data_dir(self) -> Path:
        path = BASE_DIR / ".local_data"
        path.mkdir(parents=True, exist_ok=True)
        return path


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()


def load_policy_config(policy_path: Path | None = None) -> dict[str, Any]:
    """Load the active domain pack's `policy.yaml` dynamically at runtime."""
    settings = get_settings()
    target = policy_path or settings.policy_path
    if not target.exists():
        raise FileNotFoundError(f"Domain policy file not found: {target}")
    with target.open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    if not isinstance(data, dict):
        raise ValueError(f"Invalid YAML structure in {target}: expected mapping")
    return data
