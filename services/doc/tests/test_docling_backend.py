"""Tests for DoclingDocumentParser, real PPTX/XLSX backends, OCR pinning, and chunker."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest
from docling.datamodel.base_models import ConversionStatus, InputFormat
from docling.datamodel.pipeline_options import (
    OcrAutoOptions,
    OcrMacOptions,
    PdfPipelineOptions,
    TesseractCliOcrOptions,
)
from docling.document_converter import PdfFormatOption
from docling_core.transforms.chunker.tokenizer.base import BaseTokenizer
from openpyxl import Workbook
from pptx import Presentation
from pptx.util import Inches

from app.config import EMBEDDING_TOKENIZERS, DocSettings
from app.parsing import (
    DoclingDocumentParser,
    DocumentParsingError,
    ParsedDocument,
    build_chunker,
    build_document_converter,
)

if TYPE_CHECKING:
    from pathlib import Path

    from docling.datamodel.document import ConversionResult


def _count_whitespace_tokens(text: str) -> int:
    return len(text.split())


class _WhitespaceTokenizer(BaseTokenizer):
    """Hermetic offline tokenizer counting whitespace-delimited words."""

    max_tokens: int = 128

    def count_tokens(self, text: str) -> int:
        return _count_whitespace_tokens(text)

    def get_max_tokens(self) -> int:
        return self.max_tokens

    def get_tokenizer(self) -> Any:
        return _count_whitespace_tokens


def _create_pptx(path: Path, body_text: str = "Total amount 110,000 JPY") -> Path:
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[1])
    if slide.shapes.title is not None:
        slide.shapes.title.text = "Invoice Summary"
    box = slide.shapes.add_textbox(Inches(1), Inches(2), Inches(8), Inches(4))
    box.text_frame.text = body_text
    prs.save(str(path))
    return path


def _create_two_table_xlsx(path: Path) -> Path:
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws["A1"] = "Item"
    ws["B1"] = "Amount"
    ws["A2"] = "Server"
    ws["B2"] = 100000
    ws["E10"] = "Tax"
    ws["F10"] = "Total"
    ws["E11"] = 10000
    ws["F11"] = 110000
    wb.save(str(path))
    return path


def test_real_docling_pptx_returns_normalized_evidence(tmp_path: Path) -> None:
    pptx_path = _create_pptx(tmp_path / "invoice.pptx")
    settings = DocSettings()
    converter = build_document_converter(settings)
    chunker = build_chunker(settings, tokenizer=_WhitespaceTokenizer(max_tokens=128))
    parser = DoclingDocumentParser(converter=converter, chunker=chunker)

    parsed = parser.parse(pptx_path)
    assert isinstance(parsed, ParsedDocument)
    assert len(parsed.chunks) >= 1
    all_evidence = [box for chunk in parsed.chunks for box in chunk.evidence]
    assert len(all_evidence) >= 1
    for box in all_evidence:
        assert box.page_number >= 1
        assert 0.0 <= box.x0 <= box.x1 <= 1.0
        assert 0.0 <= box.y0 <= box.y1 <= 1.0


def test_real_docling_xlsx_two_tables_yield_two_distinct_ranges(tmp_path: Path) -> None:
    xlsx_path = _create_two_table_xlsx(tmp_path / "tables.xlsx")
    settings = DocSettings()
    converter = build_document_converter(settings)
    chunker = build_chunker(settings, tokenizer=_WhitespaceTokenizer(max_tokens=128))
    parser = DoclingDocumentParser(converter=converter, chunker=chunker)

    parsed = parser.parse(xlsx_path)
    all_evidence = [box for chunk in parsed.chunks for box in chunk.evidence]
    assert len(all_evidence) >= 2
    distinct_ranges = {
        (round(b.x0, 4), round(b.y0, 4), round(b.x1, 4), round(b.y1, 4)) for b in all_evidence
    }
    assert len(distinct_ranges) >= 2
    for box in all_evidence:
        assert box.page_number >= 1
        assert 0.0 <= box.x0 <= box.x1 <= 1.0
        assert 0.0 <= box.y0 <= box.y1 <= 1.0


def test_converter_pins_allowed_formats_and_ocr_engine() -> None:
    tess_converter = build_document_converter(DocSettings(docling_ocr_engine="tesseract"))
    assert set(tess_converter.allowed_formats) == {
        InputFormat.PDF,
        InputFormat.PPTX,
        InputFormat.XLSX,
    }
    pdf_opt = tess_converter.format_to_options[InputFormat.PDF]
    assert isinstance(pdf_opt, PdfFormatOption)
    assert isinstance(pdf_opt.pipeline_options, PdfPipelineOptions)
    assert isinstance(pdf_opt.pipeline_options.ocr_options, TesseractCliOcrOptions)
    assert not isinstance(pdf_opt.pipeline_options.ocr_options, OcrAutoOptions)

    mac_converter = build_document_converter(DocSettings(docling_ocr_engine="ocrmac"))
    mac_pdf_opt = mac_converter.format_to_options[InputFormat.PDF]
    assert isinstance(mac_pdf_opt, PdfFormatOption)
    assert isinstance(mac_pdf_opt.pipeline_options, PdfPipelineOptions)
    assert isinstance(mac_pdf_opt.pipeline_options.ocr_options, OcrMacOptions)
    assert not isinstance(mac_pdf_opt.pipeline_options.ocr_options, OcrAutoOptions)


def test_build_chunker_uses_configured_embedding_tokenizer_and_max_tokens(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}

    def fake_from_pretrained(*, model_name: str, max_tokens: int) -> _WhitespaceTokenizer:
        captured["model_name"] = model_name
        captured["max_tokens"] = max_tokens
        return _WhitespaceTokenizer(max_tokens=max_tokens)

    monkeypatch.setattr(
        "app.parsing.HuggingFaceTokenizer.from_pretrained",
        staticmethod(fake_from_pretrained),
    )

    settings = DocSettings(
        embedding_backend="ollama",
        embedding_model="embeddinggemma",
        chunk_max_tokens=256,
    )
    chunker = build_chunker(settings)
    assert chunker is not None
    assert captured["model_name"] == EMBEDDING_TOKENIZERS["ollama:embeddinggemma"]
    assert captured["max_tokens"] == 256


def test_chunks_respect_chunk_max_tokens_with_fake_tokenizer(tmp_path: Path) -> None:
    long_body = " ".join(f"word{i}" for i in range(400))
    pptx_path = _create_pptx(tmp_path / "long.pptx", body_text=long_body)
    settings = DocSettings(chunk_max_tokens=128)
    tok = _WhitespaceTokenizer(max_tokens=settings.chunk_max_tokens)
    converter = build_document_converter(settings)
    chunker = build_chunker(settings, tokenizer=tok)
    parser = DoclingDocumentParser(converter=converter, chunker=chunker)

    parsed = parser.parse(pptx_path)
    assert len(parsed.chunks) >= 2
    for chunk in parsed.chunks:
        assert tok.count_tokens(chunk.text) <= settings.chunk_max_tokens


def test_partially_converted_document_is_a_parsing_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A document with failed pages must not be returned as if it were complete."""
    settings = DocSettings()
    converter = build_document_converter(settings)
    pptx_path = _create_pptx(tmp_path / "partial.pptx")
    conversion = converter.convert(pptx_path)
    conversion.status = ConversionStatus.PARTIAL_SUCCESS

    def return_partial(_path: Path) -> ConversionResult:
        return conversion

    monkeypatch.setattr(converter, "convert", return_partial)
    chunker = build_chunker(settings, tokenizer=_WhitespaceTokenizer(max_tokens=128))

    with pytest.raises(DocumentParsingError, match="PARTIAL_SUCCESS"):
        DoclingDocumentParser(converter=converter, chunker=chunker).parse(pptx_path)
