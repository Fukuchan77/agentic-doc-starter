"""Docling document parser with pinned OCR, evidence grounding, and HybridChunker."""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

from docling.datamodel.accelerator_options import AcceleratorDevice, AcceleratorOptions
from docling.datamodel.base_models import ConversionStatus, InputFormat
from docling.datamodel.pipeline_options import (
    OcrMacOptions,
    OcrOptions,
    PdfPipelineOptions,
    TesseractCliOcrOptions,
)
from docling.document_converter import DocumentConverter, PdfFormatOption
from docling_core.transforms.chunker.hybrid_chunker import HybridChunker
from docling_core.transforms.chunker.tokenizer.huggingface import HuggingFaceTokenizer
from pydantic import BaseModel, ConfigDict, Field

from app.grounding import EvidenceBox, PageSize, evidence_from_chunk

if TYPE_CHECKING:
    from pathlib import Path

    from docling_core.transforms.chunker.base import BaseChunker
    from docling_core.transforms.chunker.tokenizer.base import BaseTokenizer

    from app.config import DocSettings

# Only formats for which Docling reports page coordinates: approvers need the evidence location.
# DOCX, CSV and HTML yield none (see docs/known-limitations.md).
SUPPORTED_EXTENSIONS: frozenset[str] = frozenset({".pdf", ".pptx", ".xlsx"})

_ALLOWED_FORMATS: list[InputFormat] = [
    InputFormat.PDF,
    InputFormat.PPTX,
    InputFormat.XLSX,
]


class ParsedChunk(BaseModel):
    """Structured text chunk paired with normalized source evidence boxes."""

    model_config = ConfigDict(frozen=True)

    node_id: str
    text: str
    evidence: list[EvidenceBox] = Field(default_factory=list[EvidenceBox])


class ParsedDocument(BaseModel):
    """Parsed document output containing grounded chunks."""

    model_config = ConfigDict(frozen=True)

    chunks: list[ParsedChunk]


class DocumentParsingError(RuntimeError):
    """Raised when Docling fails to parse an uploaded document."""


class DocumentParser(Protocol):
    """Dependency-injection seam so hermetic unit tests need no ML models."""

    def parse(self, path: Path) -> ParsedDocument:
        """Parse a staged document into grounded chunks."""
        ...


def _pinned_ocr_options(settings: DocSettings) -> OcrOptions:
    """Explicitly pin OCR engine to prevent Docling auto-selecting RapidOCR/PaddleOCR."""
    if settings.docling_ocr_engine == "ocrmac":
        return OcrMacOptions(lang=settings.ocr_languages)
    return TesseractCliOcrOptions(lang=settings.ocr_languages)


def build_document_converter(settings: DocSettings) -> DocumentConverter:
    """Construct a reusable DocumentConverter with allowed formats and pinned OCR."""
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


def build_chunker(
    settings: DocSettings,
    *,
    tokenizer: BaseTokenizer | None = None,
) -> HybridChunker:
    """Construct a token-bounded HybridChunker using the configured embedding tokenizer."""
    resolved_tokenizer: BaseTokenizer
    if tokenizer is not None:
        resolved_tokenizer = tokenizer
    else:
        resolved_tokenizer = HuggingFaceTokenizer.from_pretrained(  # pyright: ignore[reportUnknownMemberType]
            model_name=settings.embedding_tokenizer_id,
            max_tokens=settings.chunk_max_tokens,
        )
    return HybridChunker(tokenizer=resolved_tokenizer, merge_peers=True)


class DoclingDocumentParser:
    """Docling converter + HybridChunker producing normalized evidence coordinates."""

    def __init__(self, converter: DocumentConverter, chunker: BaseChunker) -> None:
        self._converter = converter
        self._chunker = chunker

    def parse(self, path: Path) -> ParsedDocument:
        """Parse and chunk a document while extracting normalized evidence bounding boxes."""
        try:
            conversion = self._converter.convert(path)
        except Exception as exc:  # Docling backends may raise arbitrary errors
            msg = f"Docling parsing failed ({type(exc).__name__})."
            raise DocumentParsingError(msg) from exc
        # Docling returns PARTIAL_SUCCESS without raising when some pages failed. An approver
        # could not tell that pages are missing, so treat it as a failure.
        if conversion.status is not ConversionStatus.SUCCESS:
            msg = f"Docling did not convert the whole document ({conversion.status.name})."
            raise DocumentParsingError(msg)

        try:
            document = conversion.document
            page_sizes = {
                page_no: PageSize(width=page.size.width, height=page.size.height)
                for page_no, page in document.pages.items()
            }
            chunks: list[ParsedChunk] = []
            for idx, chunk in enumerate(self._chunker.chunk(document)):
                meta = chunk.meta.export_json_dict()
                evidence = evidence_from_chunk(meta, page_sizes, text=chunk.text)
                chunks.append(
                    ParsedChunk(
                        node_id=f"chunk-{idx}",
                        text=chunk.text,
                        evidence=evidence,
                    )
                )
            return ParsedDocument(chunks=chunks)
        except Exception as exc:  # the chunker and tokenizer may raise arbitrary errors
            msg = f"Chunking failed ({type(exc).__name__})."
            raise DocumentParsingError(msg) from exc
