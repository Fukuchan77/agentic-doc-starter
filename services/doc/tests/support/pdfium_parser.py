"""Lightweight pypdfium2-backed DocumentParser for integration and contract tests."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

import pypdfium2 as pdfium  # type: ignore[import-untyped]

from app.grounding import MAX_SNIPPET_LENGTH, EvidenceBox
from app.parsing import DocumentParsingError, ParsedChunk, ParsedDocument

if TYPE_CHECKING:
    from pathlib import Path


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, value))


class PdfiumDocumentParser:
    """Extract per-page text and normalized bounding boxes from PDFs via pypdfium2."""

    def parse(self, path: Path) -> ParsedDocument:
        """Parse a PDF into one chunk per page with normalized top-left evidence boxes."""
        try:
            pdf = pdfium.PdfDocument(str(path))
        except Exception as exc:
            msg = f"pypdfium2 failed to open PDF ({type(exc).__name__})."
            raise DocumentParsingError(msg) from exc

        chunks: list[ParsedChunk] = []
        try:
            page_count = len(pdf)
            for page_index in range(page_count):
                page: Any = pdf[page_index]
                size = cast("tuple[float, float]", page.get_size())
                width = float(size[0])
                height = float(size[1])
                textpage: Any = page.get_textpage()
                try:
                    raw_text = str(textpage.get_text_range()).strip()
                    char_count = int(textpage.count_chars())
                    evidence: list[EvidenceBox] = []

                    if raw_text and char_count > 0 and width > 0 and height > 0:
                        min_x = float("inf")
                        min_y = float("inf")
                        max_x = float("-inf")
                        max_y = float("-inf")
                        found_box = False

                        for char_idx in range(char_count):
                            box = cast(
                                "tuple[float, float, float, float]",
                                textpage.get_charbox(char_idx),
                            )
                            left = float(box[0])
                            bottom = float(box[1])
                            right = float(box[2])
                            top = float(box[3])
                            if right > left and top > bottom:
                                min_x = min(min_x, left)
                                min_y = min(min_y, bottom)
                                max_x = max(max_x, right)
                                max_y = max(max_y, top)
                                found_box = True

                        if found_box:
                            x0 = _clamp01(min_x / width)
                            x1 = _clamp01(max_x / width)
                            # pypdfium2 uses bottom-left origin; normalize to top-left origin.
                            y0 = _clamp01(1.0 - (max_y / height))
                            y1 = _clamp01(1.0 - (min_y / height))
                            snippet = raw_text[:MAX_SNIPPET_LENGTH]
                            evidence.append(
                                EvidenceBox(
                                    page_number=page_index + 1,
                                    x0=min(x0, x1),
                                    y0=min(y0, y1),
                                    x1=max(x0, x1),
                                    y1=max(y0, y1),
                                    snippet=snippet,
                                )
                            )

                    chunks.append(
                        ParsedChunk(
                            node_id=f"page-{page_index + 1}",
                            text=raw_text,
                            evidence=evidence,
                        )
                    )
                finally:
                    textpage.close()
                    page.close()
        finally:
            pdf.close()

        return ParsedDocument(chunks=chunks)
