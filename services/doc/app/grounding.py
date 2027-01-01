"""Normalized top-left-origin evidence bounding-box extraction for Docling chunks."""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING, cast

from pydantic import BaseModel, ConfigDict, Field

if TYPE_CHECKING:
    from typing import Literal

MAX_SNIPPET_LENGTH = 500


@dataclass(frozen=True, slots=True)
class PageSize:
    """Page width and height in the source coordinate space."""

    width: float
    height: float


class EvidenceBox(BaseModel):
    """Normalized top-left-origin evidence bounding box for a parsed chunk."""

    model_config = ConfigDict(frozen=True)

    page_number: int = Field(ge=1)
    x0: float = Field(ge=0.0, le=1.0)
    y0: float = Field(ge=0.0, le=1.0)
    x1: float = Field(ge=0.0, le=1.0)
    y1: float = Field(ge=0.0, le=1.0)
    snippet: str = Field(max_length=MAX_SNIPPET_LENGTH)


def _as_finite_float(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    numeric = float(value)
    return numeric if math.isfinite(numeric) else None


def _parse_coord_origin(value: object) -> Literal["TOPLEFT", "BOTTOMLEFT"] | None:
    if value is None:
        return "TOPLEFT"
    raw: object = value.value if isinstance(value, Enum) else value
    if not isinstance(raw, str):
        return None
    upper = raw.upper()
    if upper == "TOPLEFT":
        return "TOPLEFT"
    if upper == "BOTTOMLEFT":
        return "BOTTOMLEFT"
    return None


def _clamp_unit(value: float) -> float:
    return max(0.0, min(1.0, value))


def _is_valid_page_size(page_size: PageSize) -> bool:
    return (
        math.isfinite(page_size.width)
        and math.isfinite(page_size.height)
        and page_size.width > 0.0
        and page_size.height > 0.0
    )


def _normalize_bbox(
    left: float,
    top: float,
    right: float,
    bottom: float,
    origin: Literal["TOPLEFT", "BOTTOMLEFT"],
    page_size: PageSize,
) -> tuple[float, float, float, float]:
    x0 = _clamp_unit(left / page_size.width)
    x1 = _clamp_unit(right / page_size.width)
    if origin == "BOTTOMLEFT":
        y0 = _clamp_unit((page_size.height - top) / page_size.height)
        y1 = _clamp_unit((page_size.height - bottom) / page_size.height)
    else:
        y0 = _clamp_unit(top / page_size.height)
        y1 = _clamp_unit(bottom / page_size.height)
    if x0 > x1:
        x0, x1 = x1, x0
    if y0 > y1:
        y0, y1 = y1, y0
    return x0, y0, x1, y1


def _box_from_provenance(
    prov: object,
    page_sizes: Mapping[int, PageSize],
    snippet: str,
) -> EvidenceBox | None:
    if not isinstance(prov, Mapping):
        return None
    prov_map = cast("Mapping[str, object]", prov)
    page_no = prov_map.get("page_no")
    if isinstance(page_no, bool) or not isinstance(page_no, int) or page_no < 1:
        return None
    page_size = page_sizes.get(page_no)
    if page_size is None or not _is_valid_page_size(page_size):
        return None

    bbox = prov_map.get("bbox")
    if not isinstance(bbox, Mapping):
        return None
    bbox_map = cast("Mapping[str, object]", bbox)
    left = _as_finite_float(bbox_map.get("l"))
    top = _as_finite_float(bbox_map.get("t"))
    right = _as_finite_float(bbox_map.get("r"))
    bottom = _as_finite_float(bbox_map.get("b"))
    origin = _parse_coord_origin(bbox_map.get("coord_origin"))
    if left is None or top is None or right is None or bottom is None or origin is None:
        return None

    x0, y0, x1, y1 = _normalize_bbox(left, top, right, bottom, origin, page_size)
    return EvidenceBox(
        page_number=page_no,
        x0=x0,
        y0=y0,
        x1=x1,
        y1=y1,
        snippet=snippet,
    )


def evidence_from_chunk(
    meta: Mapping[str, object],
    page_sizes: Mapping[int, PageSize],
    text: str = "",
) -> list[EvidenceBox]:
    """Extract normalized top-left-origin evidence boxes from Docling chunk metadata.

    Args:
        meta: Docling chunk metadata mapping containing ``doc_items[].prov[]``.
        page_sizes: Mapping of 1-based page numbers to page dimensions.
        text: Chunk text used to build the truncated evidence snippet.

    Returns:
        Normalized evidence boxes for all valid provenance entries. Entries with
        missing page dimensions, missing bounding boxes, or invalid coordinates
        are discarded.
    """
    doc_items = meta.get("doc_items")
    if not isinstance(doc_items, list | tuple):
        return []

    snippet = text[:MAX_SNIPPET_LENGTH]
    boxes: list[EvidenceBox] = []
    for item in cast("list[object] | tuple[object, ...]", doc_items):
        if not isinstance(item, Mapping):
            continue
        provs = cast("Mapping[str, object]", item).get("prov")
        if not isinstance(provs, list | tuple):
            continue
        for prov in cast("list[object] | tuple[object, ...]", provs):
            box = _box_from_provenance(prov, page_sizes, snippet)
            if box is not None:
                boxes.append(box)
    return boxes
