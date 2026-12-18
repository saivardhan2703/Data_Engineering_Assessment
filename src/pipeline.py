"""End-to-end RFQ extraction and matching pipeline."""

import argparse
import json
from pathlib import Path
from typing import Iterable

from pydantic import ValidationError

from .extract import extract_rfq
from .match import DEFAULT_CONFIDENCE_THRESHOLD, match_draft
from .schemas import RFQDraft, RFQLine


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SUPPORTED_SUFFIXES = {".txt", ".pdf", ".xlsx", ".xls", ".png", ".jpg", ".jpeg", ".tif", ".tiff"}


def failure_draft(rfq_id: str, error: Exception) -> RFQDraft:
    return RFQDraft(
        rfq_id=rfq_id,
        customer_id=None,
        customer_name=None,
        lines=[
            RFQLine(
                line=1,
                as_written="entire RFQ",
                quantity=None,
                unit=None,
                ridgeline_part_number=None,
                match_method=None,
                confidence=None,
                needs_review=True,
                flags=["processing_failure"],
                note=f"Extraction or matching failed: {type(error).__name__}: {error}",
            )
        ],
        non_item_rows=[],
    )


def rfq_paths(rfq_directory: Path) -> list[Path]:
    return sorted(
        path for path in rfq_directory.iterdir()
        if path.is_file() and path.suffix.lower() in SUPPORTED_SUFFIXES
    )


def process_rfq(
    path: Path,
    output_directory: Path,
    confidence_threshold: float = DEFAULT_CONFIDENCE_THRESHOLD,
) -> tuple[Path, bool]:
    output_directory.mkdir(parents=True, exist_ok=True)
    output_path = output_directory / f"{path.stem}.json"
    try:
        draft = extract_rfq(path)
        draft = match_draft(draft, confidence_threshold=confidence_threshold)
        validated = RFQDraft.model_validate(draft)
    except (Exception, ValidationError) as error:
        validated = failure_draft(path.stem, error)

    output_path.write_text(
        json.dumps(validated.model_dump(mode="json", exclude_none=False), indent=2) + "\n",
        encoding="utf-8",
    )
    success = "processing_failure" not in validated.lines[0].flags
    return output_path, success


def run_pipeline(
    rfq_directory: Path = PROJECT_ROOT / "rfqs",
    output_directory: Path = PROJECT_ROOT / "outputs",
    confidence_threshold: float = DEFAULT_CONFIDENCE_THRESHOLD,
) -> list[tuple[Path, bool]]:
    rfq_directory = Path(rfq_directory)
    output_directory = Path(output_directory)
    results = [
        process_rfq(path, output_directory, confidence_threshold)
        for path in rfq_paths(rfq_directory)
    ]
    return results


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Process Ridgeline RFQs")
    parser.add_argument("--rfq-dir", type=Path, default=PROJECT_ROOT / "rfqs")
    parser.add_argument("--output-dir", type=Path, default=PROJECT_ROOT / "outputs")
    parser.add_argument(
        "--confidence-threshold",
        type=float,
        default=DEFAULT_CONFIDENCE_THRESHOLD,
    )
    args = parser.parse_args(list(argv) if argv is not None else None)

    if not 0 <= args.confidence_threshold <= 1:
        parser.error("--confidence-threshold must be between 0 and 1")

    results = run_pipeline(
        rfq_directory=args.rfq_dir,
        output_directory=args.output_dir,
        confidence_threshold=args.confidence_threshold,
    )
    successes = sum(success for _, success in results)
    print(f"Processed {len(results)} RFQs: {successes} successful, {len(results) - successes} failures")
    for path, success in results:
        status = "ok" if success else "failure"
        print(f"{path.name}: {status}")
    return 0 if successes == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
