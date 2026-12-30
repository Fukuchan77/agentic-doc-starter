"""Settings for services/doc with strict OCR & embedding allowlists."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ALLOWED_EMBEDDING_MODELS: frozenset[str] = frozenset(
    {
        "ibm-granite/granite-embedding-311m-multilingual-r2",
        "cl-nagoya/ruri-v3-310m",
        "embeddinggemma",
        "granite-embedding:278m",
    }
)


class DocSettings(BaseSettings):
    """Runtime settings for document parsing and chunking."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    doc_max_upload_bytes: int = Field(default=20 * 1024 * 1024, ge=1024)
    docling_do_ocr: bool = True
    docling_ocr_engine: Literal["tesseract", "ocrmac"] = "tesseract"
    docling_ocr_lang: str = "jpn,eng"
    docling_do_table_structure: bool = True
    docling_device: Literal["auto", "cpu", "mps", "cuda"] = "auto"
    docling_artifacts_path: str | None = None

    chunk_strategy: Literal["hybrid", "hierarchical"] = "hybrid"
    embedding_model: str = "ibm-granite/granite-embedding-311m-multilingual-r2"
    chunk_max_tokens: int = Field(default=1024, ge=128, le=8192)

    @property
    def ocr_languages(self) -> list[str]:
        """Parse comma-separated OCR language codes."""
        return [lang.strip() for lang in self.docling_ocr_lang.split(",") if lang.strip()]

    @field_validator("embedding_model")
    @classmethod
    def validate_embedding_model(cls, value: str) -> str:
        """Ensure only US/EU/JP embedding models are configured."""
        if value not in ALLOWED_EMBEDDING_MODELS:
            msg = f"Embedding model '{value}' is not in ALLOWED_EMBEDDING_MODELS."
            raise ValueError(msg)
        return value


@lru_cache(maxsize=1)
def get_doc_settings() -> DocSettings:
    """Return cached document service settings."""
    return DocSettings()
