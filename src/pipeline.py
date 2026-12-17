"""Executable RFQ processing pipeline."""

import argparse
import json
from pathlib import Path

from pydantic import ValidationError

from .extract import extract_rfq
from .match import match_draft
from .schemas import RFQDraft, RFQLine


ROOT = Path(__file__).resolve().parent.parent
RFQ_DIR = ROOT / "rfqs"
OUTPUT_DIR = ROOT / "outputs"
SUPPORTED_SUFFIXES = {".txt", ".pdf", ".xlsx", ".xls", ".png", ".jpg", ".jpeg", ".tif", ".tiff"}


def failure_stub(rfq_id: str, error: Exception) -> RFQDraft:
    """Create a review-required document for a processing failure."""
    message = f"Processing failure; manual review required: {type(error).__name__}: {error}"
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
                flags=["stub", "processing_failure"],
                note=message,
            )
        ],
        non_item_rows=[],
    )


def process_rfq(path: Path, confidence_threshold: float = 0.7) -> RFQDraft:
    if path.suffix.lower() not in SUPPORTED_SUFFIXES:
        raise ValueError(f"unsupported RFQ format: {path.suffix}")
    extracted = extract_rfq(path)
    matched = match_draft(extracted, confidence_threshold=confidence_threshold)
    return RFQDraft.model_validate(matched)


def run_pipeline(rfq_dir: Path = RFQ_DIR, output_dir: Path = OUTPUT_DIR, confidence_threshold: float = 0.7) -> list[dict]:
    output_dir.mkdir(parents=True, exist_ok=True)
    results = []

    for path in sorted(rfq_dir.iterdir(), key=lambda item: item.name):
        if path.is_file() and path.suffix.lower() in SUPPORTED_SUFFIXES:
            try:
                draft = process_rfq(path, confidence_threshold)
            except (Exception, ValidationError) as error:
                draft = failure_stub(path.stem, error)

            try:
                draft = RFQDraft.model_validate(draft)
            except ValidationError as error:
                draft = failure_stub(path.stem, error)

            output_path = output_dir / f"{path.stem}.json"
            output_path.write_text(
                json.dumps(draft.model_dump(mode="json"), indent=2) + "\n",
                encoding="utf-8",
            )
            results.append(
                {
                    "rfq": path.stem,
                    "lines": len(draft.lines),
                    "review_required": sum(line.needs_review for line in draft.lines),
                    "output": str(output_path),
                }
            )

    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="Extract and match RFQ files")
    parser.add_argument("--rfq-dir", type=Path, default=RFQ_DIR)
    parser.add_argument("--output-dir", type=Path, default=OUTPUT_DIR)
    parser.add_argument("--threshold", type=float, default=0.7)
    args = parser.parse_args()

    results = run_pipeline(args.rfq_dir, args.output_dir, args.threshold)
    print("RFQ pipeline summary")
    for result in results:
        print(
            f"{result['rfq']}: extracted/review lines={result['lines']}/{result['review_required']}"
        )
    print(f"Generated {len(results)} JSON files in {args.output_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
