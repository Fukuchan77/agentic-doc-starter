"""Docling document parser with pinned OCR, singleton reuse, and HybridChunker."""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

from docling.datamodel.accelerator_options import AcceleratorDevice, AcceleratorOptions
from docling.datamodel.base_models import InputFormat
from docling.datamodel.pipeline_options import (
    OcrMacOptions,
    OcrOptions,
    PdfPipelineOptions,
    TesseractCliOcrOptions,
)
from docling.document_converter import DocumentConverter, PdfFormatOption
from docling.exceptions import ConversionError
from docling_core.transforms.chunker.hierarchical_chunker import HierarchicalChunker
from docling_core.transforms.chunker.hybrid_chunker import HybridChunker
from docling_core.transforms.chunker.tokenizer.huggingface import HuggingFaceTokenizer
from llama_index.node_parser.docling import DoclingNodeParser
from llama_index.readers.docling import DoclingReader

if TYPE_CHECKING:
    from pathlib import Path

    from docling_core.transforms.chunker.base import BaseChunker
    from llama_index.core.schema import BaseNode

    from app.config import DocSettings

# Only formats for which Docling reports page coordinates: approvers need the evidence location.
# DOCX, CSV and HTML yield none (see docs/known-limitations.md).
SUPPORTED_EXTENSIONS: frozenset[str] = frozenset({".pdf", ".pptx", ".xlsx"})

_ALLOWED_FORMATS: list[InputFormat] = [
    InputFormat.PDF,
    InputFormat.PPTX,
    InputFormat.XLSX,
]


class DocumentParsingError(RuntimeError):
    """Raised when Docling fails to parse an uploaded document."""


class DocumentParser(Protocol):
    """Dependency-injection seam so hermetic unit tests need no ML models."""

    def parse(self, path: Path) -> list[BaseNode]:
        """Parse a staged document into provenance-preserving LlamaIndex nodes."""
        ...


def _pinned_ocr_options(settings: DocSettings) -> OcrOptions:
    """Explicitly pin OCR engine to prevent Docling auto-selecting RapidOCR/PaddleOCR."""
    if settings.docling_ocr_engine == "ocrmac":
        return OcrMacOptions(lang=settings.ocr_languages)
    return TesseractCliOcrOptions(lang=settings.ocr_languages)


def build_document_converter(settings: DocSettings) -> DocumentConverter:
    """Construct a reusable DocumentConverter singleton."""
    pdf_options = PdfPipelineOptions(
        do_ocr=settings.docling_do_ocr,
        ocr_options=_pinned_ocr_options(settings),
        do_table_structure=settings.docling_do_table_structure,
        artifacts_path=settings.docling_artifacts_path,
        accelerator_options=AcceleratorOptions(device=AcceleratorDevice(settings.docling_device)),
    )
    return DocumentConverter(
        allowed_formats=_ALLOWED_FORMATS,
        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=pdf_options)},
    )


def build_chunker(settings: DocSettings) -> BaseChunker:
    """Construct a token-bounded HybridChunker or fallback HierarchicalChunker."""
    if settings.chunk_strategy == "hierarchical":
        return HierarchicalChunker()
    tokenizer = HuggingFaceTokenizer.from_pretrained(  # pyright: ignore[reportUnknownMemberType]
        model_name=settings.embedding_model,
        max_tokens=settings.chunk_max_tokens,
    )
    return HybridChunker(tokenizer=tokenizer, merge_peers=True)


class DoclingDocumentParser:
    """DoclingReader (JSON export for bbox provenance) + DoclingNodeParser."""

    def __init__(self, converter: DocumentConverter, chunker: BaseChunker | None = None) -> None:
        self._reader = DoclingReader(
            export_type=DoclingReader.ExportType.JSON,
            doc_converter=converter,
        )
        self._node_parser = DoclingNodeParser(chunker=chunker or HierarchicalChunker())

    def parse(self, path: Path) -> list[BaseNode]:
        """Parse and chunk a document while preserving Docling provenance metadata."""
        try:
            documents = self._reader.load_data(path)
            return self._node_parser.get_nodes_from_documents(documents)
        except ConversionError as exc:
            msg = f"Docling parsing failed: {exc}"
            raise DocumentParsingError(msg) from exc
        except Exception as exc:  # Docling backends may raise arbitrary errors
            msg = f"Docling parsing failed ({type(exc).__name__})."
            raise DocumentParsingError(msg) from exc
