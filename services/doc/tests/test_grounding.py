"""Unit tests for normalized evidence bounding-box extraction."""

from __future__ import annotations

import math

import pytest
from docling_core.types.doc.base import CoordOrigin

from app.grounding import EvidenceBox, PageSize, evidence_from_chunk


def _make_meta(
    provs: list[dict[str, object]],
) -> dict[str, object]:
    return {"doc_items": [{"self_ref": "#/texts/0", "prov": provs}]}


def test_bottom_left_origin_converts_and_normalizes_to_top_left() -> None:
    meta = _make_meta(
        [
            {
                "page_no": 1,
                "bbox": {
                    "l": 59.5,
                    "r": 297.5,
                    "b": 673.6,
                    "t": 757.8,
                    "coord_origin": "BOTTOMLEFT",
                },
            },
            {
                "page_no": 1,
                "bbox": {
                    "l": 59.5,
                    "r": 297.5,
                    "b": 168.4,
                    "t": 757.8,
                    "coord_origin": CoordOrigin.BOTTOMLEFT,
                },
            },
        ]
    )
    page_sizes = {1: PageSize(width=595.0, height=842.0)}

    boxes = evidence_from_chunk(meta, page_sizes, text="Invoice #1001")

    assert len(boxes) == 2
    first, second = boxes
    assert first.page_number == 1
    assert first.x0 == pytest.approx(0.1, abs=1e-9)
    assert first.x1 == pytest.approx(0.5, abs=1e-9)
    assert first.y0 == pytest.approx(0.1, abs=1e-9)
    assert first.y1 == pytest.approx(0.2, abs=1e-9)
    assert first.snippet == "Invoice #1001"

    assert second.page_number == 1
    assert second.x0 == pytest.approx(0.1, abs=1e-9)
    assert second.x1 == pytest.approx(0.5, abs=1e-9)
    assert second.y0 == pytest.approx(0.1, abs=1e-9)
    assert second.y1 == pytest.approx(0.8, abs=1e-9)


def test_top_left_origin_normalizes_without_flipping_y() -> None:
    meta = _make_meta(
        [
            {
                "page_no": 1,
                "bbox": {
                    "l": 5,
                    "t": 7,
                    "r": 7,
                    "b": 10,
                    "coord_origin": "TOPLEFT",
                },
            }
        ]
    )
    page_sizes = {1: PageSize(width=7.0, height=10.0)}

    boxes = evidence_from_chunk(meta, page_sizes, text="Cell total")

    assert len(boxes) == 1
    box = boxes[0]
    assert box.page_number == 1
    assert box.x0 == pytest.approx(5.0 / 7.0, abs=1e-9)
    assert box.y0 == pytest.approx(0.7, abs=1e-9)
    assert box.x1 == pytest.approx(1.0, abs=1e-9)
    assert box.y1 == pytest.approx(1.0, abs=1e-9)


def test_missing_coord_origin_defaults_to_top_left() -> None:
    meta = _make_meta(
        [
            {
                "page_no": 1,
                "bbox": {"l": 10.0, "t": 20.0, "r": 50.0, "b": 80.0},
            }
        ]
    )
    page_sizes = {1: PageSize(width=100.0, height=200.0)}

    boxes = evidence_from_chunk(meta, page_sizes, text="Default origin")

    assert len(boxes) == 1
    assert boxes[0].x0 == pytest.approx(0.1, abs=1e-9)
    assert boxes[0].y0 == pytest.approx(0.1, abs=1e-9)
    assert boxes[0].x1 == pytest.approx(0.5, abs=1e-9)
    assert boxes[0].y1 == pytest.approx(0.4, abs=1e-9)


def test_out_of_range_coordinates_are_clamped_to_unit_interval() -> None:
    meta = _make_meta(
        [
            {
                "page_no": 1,
                "bbox": {
                    "l": -5.0,
                    "r": 700.0,
                    "b": -20.0,
                    "t": 900.0,
                    "coord_origin": "BOTTOMLEFT",
                },
            }
        ]
    )
    page_sizes = {1: PageSize(width=595.0, height=842.0)}

    boxes = evidence_from_chunk(meta, page_sizes, text="Clamped")

    assert len(boxes) == 1
    box = boxes[0]
    assert box.x0 == 0.0
    assert box.x1 == 1.0
    assert box.y0 == 0.0
    assert box.y1 == 1.0


def test_multiple_doc_items_and_provenances_preserve_page_numbers() -> None:
    meta: dict[str, object] = {
        "doc_items": [
            {
                "self_ref": "#/texts/0",
                "prov": [
                    {
                        "page_no": 1,
                        "bbox": {
                            "l": 0.0,
                            "t": 0.0,
                            "r": 100.0,
                            "b": 50.0,
                            "coord_origin": "TOPLEFT",
                        },
                    },
                    {
                        "page_no": 2,
                        "bbox": {
                            "l": 50.0,
                            "t": 25.0,
                            "r": 200.0,
                            "b": 100.0,
                            "coord_origin": "TOPLEFT",
                        },
                    },
                ],
            },
            {
                "self_ref": "#/tables/0",
                "prov": [
                    {
                        "page_no": 3,
                        "bbox": {
                            "l": 10.0,
                            "t": 10.0,
                            "r": 90.0,
                            "b": 90.0,
                            "coord_origin": "TOPLEFT",
                        },
                    }
                ],
            },
        ]
    }
    page_sizes = {
        1: PageSize(width=200.0, height=100.0),
        2: PageSize(width=200.0, height=100.0),
        3: PageSize(width=100.0, height=100.0),
    }

    boxes = evidence_from_chunk(meta, page_sizes, text="Multi-page chunk")

    assert [box.page_number for box in boxes] == [1, 2, 3]
    assert all(isinstance(box, EvidenceBox) for box in boxes)
    assert all(box.page_number >= 1 for box in boxes)
    assert all(0.0 <= box.x0 <= box.x1 <= 1.0 for box in boxes)
    assert all(0.0 <= box.y0 <= box.y1 <= 1.0 for box in boxes)


def test_missing_page_size_missing_bbox_and_empty_prov_are_discarded() -> None:
    meta: dict[str, object] = {
        "doc_items": [
            {"self_ref": "#/texts/0", "prov": []},
            {"self_ref": "#/texts/1", "prov": [{"page_no": 1}]},
            {
                "self_ref": "#/texts/2",
                "prov": [
                    {
                        "page_no": 99,
                        "bbox": {
                            "l": 10.0,
                            "t": 10.0,
                            "r": 20.0,
                            "b": 20.0,
                            "coord_origin": "TOPLEFT",
                        },
                    }
                ],
            },
            {
                "self_ref": "#/texts/3",
                "prov": [
                    {
                        "page_no": 1,
                        "bbox": {"l": 10.0, "t": 10.0, "r": 20.0},
                    }
                ],
            },
        ]
    }
    page_sizes = {1: PageSize(width=100.0, height=100.0)}

    assert evidence_from_chunk(meta, page_sizes, text="No valid boxes") == []


@pytest.mark.parametrize(
    ("text", "expected_len"),
    [
        ("", 0),
        ("short snippet", 13),
        ("a" * 500, 500),
        ("b" * 501, 500),
        ("c" * 600, 500),
    ],
)
def test_snippet_truncates_only_beyond_500_chars(text: str, expected_len: int) -> None:
    meta = _make_meta(
        [
            {
                "page_no": 1,
                "bbox": {
                    "l": 0.0,
                    "t": 0.0,
                    "r": 50.0,
                    "b": 50.0,
                    "coord_origin": "TOPLEFT",
                },
            }
        ]
    )
    page_sizes = {1: PageSize(width=100.0, height=100.0)}

    boxes = evidence_from_chunk(meta, page_sizes, text=text)

    assert len(boxes) == 1
    assert len(boxes[0].snippet) == expected_len
    assert boxes[0].snippet == text[:500]


@pytest.mark.parametrize(
    "bad_size",
    [
        PageSize(width=0.0, height=100.0),
        PageSize(width=100.0, height=0.0),
        PageSize(width=-50.0, height=100.0),
        PageSize(width=100.0, height=-10.0),
        PageSize(width=math.nan, height=100.0),
        PageSize(width=100.0, height=math.inf),
    ],
)
def test_non_positive_or_non_finite_page_dimensions_are_discarded(bad_size: PageSize) -> None:
    meta = _make_meta(
        [
            {
                "page_no": 1,
                "bbox": {
                    "l": 10.0,
                    "t": 10.0,
                    "r": 20.0,
                    "b": 20.0,
                    "coord_origin": "TOPLEFT",
                },
            }
        ]
    )

    assert evidence_from_chunk(meta, {1: bad_size}, text="Bad page") == []


@pytest.mark.parametrize("bad_page_no", [0, -1, True, "1", None])
def test_invalid_page_numbers_are_discarded(bad_page_no: object) -> None:
    meta = _make_meta(
        [
            {
                "page_no": bad_page_no,
                "bbox": {
                    "l": 10.0,
                    "t": 10.0,
                    "r": 20.0,
                    "b": 20.0,
                    "coord_origin": "TOPLEFT",
                },
            }
        ]
    )
    page_sizes = {1: PageSize(width=100.0, height=100.0)}

    assert evidence_from_chunk(meta, page_sizes, text="Bad page_no") == []


def test_empty_or_malformed_metadata_is_discarded_safely() -> None:
    page_sizes = {1: PageSize(width=100.0, height=100.0)}

    assert evidence_from_chunk({}, page_sizes, text="Empty") == []
    assert evidence_from_chunk({"doc_items": []}, page_sizes, text="Empty items") == []
    assert evidence_from_chunk({"doc_items": "not-a-list"}, page_sizes, text="Bad items") == []
    assert (
        evidence_from_chunk(
            {"doc_items": ["not-a-dict", {"prov": "not-a-list"}, {"prov": ["not-a-dict"]}]},
            page_sizes,
            text="Malformed",
        )
        == []
    )


def test_unknown_coord_origin_and_non_finite_bbox_are_discarded() -> None:
    meta = _make_meta(
        [
            {
                "page_no": 1,
                "bbox": {
                    "l": 10.0,
                    "t": 10.0,
                    "r": 20.0,
                    "b": 20.0,
                    "coord_origin": "CENTER",
                },
            },
            {
                "page_no": 1,
                "bbox": {
                    "l": 10.0,
                    "t": 10.0,
                    "r": 20.0,
                    "b": 20.0,
                    "coord_origin": 123,
                },
            },
            {
                "page_no": 1,
                "bbox": {
                    "l": math.nan,
                    "t": 10.0,
                    "r": 20.0,
                    "b": 20.0,
                    "coord_origin": "TOPLEFT",
                },
            },
            {
                "page_no": 1,
                "bbox": {
                    "l": True,
                    "t": 10.0,
                    "r": 20.0,
                    "b": 20.0,
                    "coord_origin": "TOPLEFT",
                },
            },
        ]
    )
    page_sizes = {1: PageSize(width=100.0, height=100.0)}

    assert evidence_from_chunk(meta, page_sizes, text="Invalid bbox") == []


def test_inverted_coordinates_are_ordered_after_clamping() -> None:
    meta = _make_meta(
        [
            {
                "page_no": 1,
                "bbox": {
                    "l": 80.0,
                    "r": 20.0,
                    "t": 90.0,
                    "b": 30.0,
                    "coord_origin": "TOPLEFT",
                },
            },
            {
                "page_no": 1,
                "bbox": {
                    "l": 150.0,
                    "r": 120.0,
                    "t": -10.0,
                    "b": -50.0,
                    "coord_origin": "TOPLEFT",
                },
            },
        ]
    )
    page_sizes = {1: PageSize(width=100.0, height=100.0)}

    boxes = evidence_from_chunk(meta, page_sizes, text="Inverted")

    assert len(boxes) == 2
    assert boxes[0].x0 == pytest.approx(0.2, abs=1e-9)
    assert boxes[0].x1 == pytest.approx(0.8, abs=1e-9)
    assert boxes[0].y0 == pytest.approx(0.3, abs=1e-9)
    assert boxes[0].y1 == pytest.approx(0.9, abs=1e-9)
    assert boxes[1].x0 == 1.0
    assert boxes[1].x1 == 1.0
    assert boxes[1].y0 == 0.0
    assert boxes[1].y1 == 0.0
