"""Focused tests for product matching."""

from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT_ROOT))

from src.match import match_draft, match_line
from src.schemas import RFQDraft, RFQLine


def line(as_written: str, note: str | None = None, flags: list[str] | None = None) -> RFQLine:
    return RFQLine(
        line=1,
        as_written=as_written,
        quantity=1,
        unit="EA",
        ridgeline_part_number=None,
        match_method=None,
        confidence=None,
        needs_review=False,
        flags=flags or [],
        note=note,
    )


def test_direct_ridgeline_match() -> None:
    result = match_line(line("RL171482 bearing"))
    assert result.ridgeline_part_number == "RL171482"
    assert result.match_method.value == "ridgeline_part_number"
    assert result.confidence == 1.0


def test_cross_reference_match() -> None:
    result = match_line(line("APX-BB-6204RS"))
    assert result.ridgeline_part_number == "RL171482"
    assert result.match_method.value == "cross_reference"


def test_ambiguous_mapping_is_reviewed() -> None:
    result = match_line(line("NF-610338"))
    assert result.ridgeline_part_number is None
    assert "ambiguous_mapping" in result.flags
    assert result.needs_review


def test_description_match() -> None:
    result = match_line(line("Deep groove ball bearing 6204-2RS"))
    assert result.match_method.value == "description"
    assert result.ridgeline_part_number is not None
    assert result.confidence >= 0.8


def test_discontinued_replacement_is_reviewed() -> None:
    result = match_line(line("RL150432"))
    assert "discontinued_product" in result.flags
    assert "replacement:RL120374" in result.flags
    assert result.needs_review


def test_preserves_extraction_flags() -> None:
    result = match_line(line("RL171482 bearing", flags=["missing_unit"]))
    assert "missing_unit" in result.flags


def test_match_draft() -> None:
    draft = RFQDraft(
        rfq_id="test",
        customer_id=None,
        lines=[line("RL171482 bearing")],
    )
    result = match_draft(draft)
    assert len(result.lines) == 1
    assert result.lines[0].ridgeline_part_number == "RL171482"


if __name__ == "__main__":
    tests = [
        test_direct_ridgeline_match,
        test_cross_reference_match,
        test_ambiguous_mapping_is_reviewed,
        test_description_match,
        test_discontinued_replacement_is_reviewed,
        test_preserves_extraction_flags,
        test_match_draft,
    ]
    for test in tests:
        test()
        print(f"PASS {test.__name__}")
