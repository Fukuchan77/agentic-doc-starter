"""Settings for services/doc with strict OCR & embedding allowlists."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ALLOWED_EMBEDDING_MODELS: frozenset[str] = frozenset(
    {
        "hf_local:ibm-granite/granite-embedding-311m-multilingual-r2",
        "hf_local:cl-nagoya/ruri-v3-310m",
        "ollama:embeddinggemma",
        "ollama:granite-embedding:278m",
        "azure:text-embedding-3-large",
        "cohere:embed-v4",
    }
)

EMBEDDING_TOKENIZERS: dict[str, str] = {
    "hf_local:ibm-granite/granite-embedding-311m-multilingual-r2": (
        "ibm-granite/granite-embedding-311m-multilingual-r2"
    ),
    "hf_local:cl-nagoya/ruri-v3-310m": "cl-nagoya/ruri-v3-310m",
    "ollama:embeddinggemma": "google/embeddinggemma-300m",
    "ollama:granite-embedding:278m": "ibm-granite/granite-embedding-278m-multilingual",
}

_GRANITE_278M_SPEC = "ollama:granite-embedding:278m"
_GRANITE_278M_MAX_TOKENS = 400
_MAX_CONCURRENCY_BY_RAM_PROFILE: dict[Literal["16gb", "24gb"], int] = {
    "16gb": 1,
    "24gb": 2,
}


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

    local_ram_profile: Literal["16gb", "24gb"] = "16gb"
    doc_max_concurrency: int = Field(default=1, ge=1)

    chunk_strategy: Literal["hybrid", "hierarchical"] = "hybrid"
    embedding_backend: Literal["hf_local", "ollama"] = "hf_local"
    embedding_model: str = "ibm-granite/granite-embedding-311m-multilingual-r2"
    chunk_max_tokens: int = Field(default=1024, ge=128, le=8192)

    @property
    def ocr_languages(self) -> list[str]:
        """Parse comma-separated OCR language codes."""
        return [lang.strip() for lang in self.docling_ocr_lang.split(",") if lang.strip()]

    @property
    def embedding_spec(self) -> str:
        """Return the canonical backend:model embedding identifier."""
        return f"{self.embedding_backend}:{self.embedding_model}"

    @property
    def embedding_tokenizer_id(self) -> str:
        """Return the Hugging Face tokenizer ID for the configured embedding model."""
        return EMBEDDING_TOKENIZERS[self.embedding_spec]

    @model_validator(mode="after")
    def validate_runtime_constraints(self) -> DocSettings:
        """Validate embedding allowlist, token limits, and RAM concurrency limits."""
        spec = self.embedding_spec
        if spec not in ALLOWED_EMBEDDING_MODELS:
            msg = f"Embedding spec '{spec}' is not in ALLOWED_EMBEDDING_MODELS."
            raise ValueError(msg)

        if spec == _GRANITE_278M_SPEC and self.chunk_max_tokens > _GRANITE_278M_MAX_TOKENS:
            msg = (
                f"Embedding '{_GRANITE_278M_SPEC}' requires "
                f"CHUNK_MAX_TOKENS <= {_GRANITE_278M_MAX_TOKENS}."
            )
            raise ValueError(msg)

        max_concurrency = _MAX_CONCURRENCY_BY_RAM_PROFILE[self.local_ram_profile]
        if self.doc_max_concurrency > max_concurrency:
            msg = (
                f"DOC_MAX_CONCURRENCY={self.doc_max_concurrency} exceeds the "
                f"{self.local_ram_profile} profile limit ({max_concurrency})."
            )
            raise ValueError(msg)

        return self


@lru_cache(maxsize=1)
def get_doc_settings() -> DocSettings:
    """Return cached document service settings."""
    return DocSettings()
