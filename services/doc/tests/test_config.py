"""Unit tests for Document Service configuration validation and allowlists."""

from __future__ import annotations

from typing import Literal

import pytest
from pydantic import ValidationError

from app.config import (
    ALLOWED_EMBEDDING_MODELS,
    EMBEDDING_TOKENIZERS,
    DocSettings,
    get_doc_settings,
)

_DOC_ENV_KEYS = (
    "DOC_MAX_UPLOAD_BYTES",
    "DOCLING_DO_OCR",
    "DOCLING_OCR_ENGINE",
    "DOCLING_OCR_LANG",
    "DOCLING_DO_TABLE_STRUCTURE",
    "DOCLING_DEVICE",
    "DOCLING_ARTIFACTS_PATH",
    "CHUNK_STRATEGY",
    "EMBEDDING_BACKEND",
    "EMBEDDING_MODEL",
    "CHUNK_MAX_TOKENS",
    "LOCAL_RAM_PROFILE",
    "DOC_MAX_CONCURRENCY",
)


@pytest.fixture(autouse=True)
def _clean_doc_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in _DOC_ENV_KEYS:
        monkeypatch.delenv(key, raising=False)
    get_doc_settings.cache_clear()


@pytest.mark.parametrize("engine", ["tesseract", "ocrmac"])
def test_ocr_engine_accepts_pinned_engines(engine: Literal["tesseract", "ocrmac"]) -> None:
    settings = DocSettings(docling_ocr_engine=engine)
    assert settings.docling_ocr_engine == engine


@pytest.mark.parametrize("engine", ["auto", "rapidocr", "easyocr", ""])
def test_ocr_engine_rejects_unpinned_or_prohibited_values(engine: str) -> None:
    with pytest.raises(ValidationError):
        DocSettings(docling_ocr_engine=engine)  # pyright: ignore[reportArgumentType] - testing invalid runtime input


@pytest.mark.parametrize(
    ("backend", "model", "max_tokens"),
    [
        ("hf_local", "ibm-granite/granite-embedding-311m-multilingual-r2", 1024),
        ("hf_local", "cl-nagoya/ruri-v3-310m", 1024),
        ("ollama", "embeddinggemma", 1024),
        ("ollama", "granite-embedding:278m", 400),
    ],
)
def test_embedding_accepts_allowed_local_backend_and_model_pairs(
    backend: Literal["hf_local", "ollama"],
    model: str,
    max_tokens: int,
) -> None:
    settings = DocSettings(
        embedding_backend=backend,
        embedding_model=model,
        chunk_max_tokens=max_tokens,
    )
    assert settings.embedding_spec == f"{backend}:{model}"
    assert settings.embedding_tokenizer_id == EMBEDDING_TOKENIZERS[f"{backend}:{model}"]


@pytest.mark.parametrize(
    ("backend", "model"),
    [
        ("hf_local", "embeddinggemma"),
        ("ollama", "cl-nagoya/ruri-v3-310m"),
        ("hf_local", "unknown"),
        ("hf_local", ""),
        ("ollama", ""),
    ],
)
def test_embedding_rejects_unlisted_or_mismatched_pairs(
    backend: Literal["hf_local", "ollama"],
    model: str,
) -> None:
    with pytest.raises(ValidationError, match="ALLOWED_EMBEDDING_MODELS"):
        DocSettings(embedding_backend=backend, embedding_model=model)


@pytest.mark.parametrize(
    ("backend", "model"),
    [
        ("azure", "text-embedding-3-large"),
        ("cohere", "embed-v4"),
        ("", "embeddinggemma"),
    ],
)
def test_embedding_backend_rejects_cloud_and_empty_backends(backend: str, model: str) -> None:
    with pytest.raises(ValidationError):
        DocSettings(
            embedding_backend=backend,  # pyright: ignore[reportArgumentType] - testing invalid runtime input
            embedding_model=model,
        )


def test_granite_278m_enforces_400_token_cap() -> None:
    accepted = DocSettings(
        embedding_backend="ollama",
        embedding_model="granite-embedding:278m",
        chunk_max_tokens=400,
    )
    assert accepted.chunk_max_tokens == 400

    with pytest.raises(ValidationError, match="400"):
        DocSettings(
            embedding_backend="ollama",
            embedding_model="granite-embedding:278m",
            chunk_max_tokens=401,
        )

    other = DocSettings(
        embedding_backend="ollama",
        embedding_model="embeddinggemma",
        chunk_max_tokens=1024,
    )
    assert other.chunk_max_tokens == 1024


@pytest.mark.parametrize("tokens", [128, 1024, 8192])
def test_chunk_max_tokens_accepts_bounds(tokens: int) -> None:
    settings = DocSettings(chunk_max_tokens=tokens)
    assert settings.chunk_max_tokens == tokens


@pytest.mark.parametrize("tokens", [0, 127, 8193])
def test_chunk_max_tokens_rejects_out_of_range(tokens: int) -> None:
    with pytest.raises(ValidationError):
        DocSettings(chunk_max_tokens=tokens)


@pytest.mark.parametrize(
    ("ram_profile", "concurrency"),
    [
        ("16gb", 1),
        ("24gb", 1),
        ("24gb", 2),
    ],
)
def test_ram_profile_accepts_concurrency_within_limit(
    ram_profile: Literal["16gb", "24gb"],
    concurrency: int,
) -> None:
    settings = DocSettings(local_ram_profile=ram_profile, doc_max_concurrency=concurrency)
    assert settings.local_ram_profile == ram_profile
    assert settings.doc_max_concurrency == concurrency


@pytest.mark.parametrize(
    ("ram_profile", "concurrency"),
    [
        ("16gb", 0),
        ("16gb", 2),
        ("24gb", 0),
        ("24gb", 3),
    ],
)
def test_ram_profile_rejects_invalid_concurrency(
    ram_profile: Literal["16gb", "24gb"],
    concurrency: int,
) -> None:
    with pytest.raises(ValidationError):
        DocSettings(local_ram_profile=ram_profile, doc_max_concurrency=concurrency)


@pytest.mark.parametrize("ram_profile", ["32gb", ""])
def test_ram_profile_rejects_unknown_values(ram_profile: str) -> None:
    with pytest.raises(ValidationError):
        DocSettings(local_ram_profile=ram_profile)  # pyright: ignore[reportArgumentType] - testing invalid runtime input


def test_allowlist_uses_backend_model_format_and_tokenizers_cover_all_local_models() -> None:
    assert all(":" in entry for entry in ALLOWED_EMBEDDING_MODELS)
    assert "azure:text-embedding-3-large" in ALLOWED_EMBEDDING_MODELS
    assert "cohere:embed-v4" in ALLOWED_EMBEDDING_MODELS

    local_models = {
        entry for entry in ALLOWED_EMBEDDING_MODELS if entry.startswith(("hf_local:", "ollama:"))
    }
    assert local_models
    assert set(EMBEDDING_TOKENIZERS.keys()) == local_models
    assert all(isinstance(tok, str) and bool(tok.strip()) for tok in EMBEDDING_TOKENIZERS.values())


def test_ocr_languages_splits_and_strips_codes() -> None:
    settings = DocSettings(docling_ocr_lang=" jpn , eng , ")
    assert settings.ocr_languages == ["jpn", "eng"]


def test_get_doc_settings_returns_defaults() -> None:
    settings = get_doc_settings()
    assert settings.embedding_backend == "hf_local"
    assert settings.doc_max_concurrency == 1
    assert settings.local_ram_profile == "16gb"


def test_chunk_strategy_accepts_only_hybrid() -> None:
    accepted = DocSettings(chunk_strategy="hybrid")
    assert accepted.chunk_strategy == "hybrid"

    with pytest.raises(ValidationError):
        DocSettings(chunk_strategy="hierarchical")  # pyright: ignore[reportArgumentType] - testing invalid runtime input
