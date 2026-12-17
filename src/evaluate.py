"""Standalone evaluation against the provided answer keys.

Answer-key access is isolated to this module; extraction and matching modules do
not import or reference it.
"""

import argparse
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
ANSWER_KEY_DIR = ROOT / "answer_key"
OUTPUT_DIR = ROOT / "outputs"
RESULT_PATH = ROOT / "evaluation" / "results.json"
EVALUATED_RFQS = ("rfq_01_email", "rfq_02_clearwater", "rfq_03_tricounty")
THRESHOLDS = (0.70, 0.80, 0.90)


def _load_json(path: Path) -> dict:
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def _safe_ratio(numerator: int, denominator: int) -> float:
    return numerator / denominator if denominator else 0.0


def evaluate(thresholds=THRESHOLDS):
    extraction_correct = 0
    extraction_fields = 0
    missing_lines = []
    extra_lines = []
    incorrect_lines = []
    threshold_results = {}
    match_tp = match_fp = match_fn = 0

    for rfq_id in EVALUATED_RFQS:
        expected = _load_json(ANSWER_KEY_DIR / f"{rfq_id}.json")
        generated = _load_json(OUTPUT_DIR / f"{rfq_id}.json")
        expected_lines = expected.get("lines", [])
        generated_lines = generated.get("lines", [])
        expected_by_line = {line.get("line"): line for line in expected_lines}
        generated_by_line = {line.get("line"): line for line in generated_lines}

        for line_number in sorted(set(expected_by_line) | set(generated_by_line)):
            if line_number not in expected_by_line:
                extra_lines.append(f"{rfq_id}:line {line_number}")
            elif line_number not in generated_by_line:
                missing_lines.append(f"{rfq_id}:line {line_number}")

        for line_number, expected_line in expected_by_line.items():
            generated_line = generated_by_line.get(line_number)
            if generated_line is None:
                continue
            for field in ("as_written", "quantity", "unit"):
                extraction_fields += 1
                if generated_line.get(field) == expected_line.get(field):
                    extraction_correct += 1
                else:
                    incorrect_lines.append(f"{rfq_id}:line {line_number}.{field}")

    extraction_accuracy = _safe_ratio(extraction_correct, extraction_fields)

    for threshold in thresholds:
        tp = fp = fn = 0
        covered = 0
        matched_predictions = 0
        for rfq_id in EVALUATED_RFQS:
            expected = _load_json(ANSWER_KEY_DIR / f"{rfq_id}.json")
            generated = _load_json(OUTPUT_DIR / f"{rfq_id}.json")
            expected_by_line = {line["line"]: line for line in expected.get("lines", [])}
            generated_by_line = {line["line"]: line for line in generated.get("lines", [])}

            for line_number, expected_line in expected_by_line.items():
                expected_part = expected_line.get("expected_part_number")
                generated_line = generated_by_line.get(line_number)
                if generated_line is None:
                    if expected_part:
                        fn += 1
                    continue

                confidence = generated_line.get("confidence")
                predicted_part = generated_line.get("ridgeline_part_number")
                is_covered = (
                    predicted_part is not None
                    and confidence is not None
                    and confidence >= threshold
                )
                if is_covered:
                    covered += 1
                    matched_predictions += 1
                    if predicted_part == expected_part:
                        tp += 1
                    else:
                        fp += 1
                elif expected_part:
                    fn += 1

        precision = _safe_ratio(tp, tp + fp)
        recall = _safe_ratio(tp, tp + fn)
        coverage = _safe_ratio(covered, sum(
            1
            for rfq_id in EVALUATED_RFQS
            for line in _load_json(ANSWER_KEY_DIR / f"{rfq_id}.json").get("lines", [])
        ))
        threshold_results[str(threshold)] = {
            "threshold": threshold,
            "match_precision": precision,
            "match_recall": recall,
            "coverage": coverage,
            "true_positives": tp,
            "false_positives": fp,
            "false_negatives": fn,
        }

    # Precision-first recommendation, breaking ties by coverage and recall.
    recommended = max(
        thresholds,
        key=lambda threshold: (
            threshold_results[str(threshold)]["match_precision"],
            threshold_results[str(threshold)]["coverage"],
            threshold_results[str(threshold)]["match_recall"],
            -threshold,
        ),
    )
    selected = threshold_results[str(recommended)]

    return {
        "threshold": recommended,
        "extraction_accuracy": extraction_accuracy,
        "match_precision": selected["match_precision"],
        "match_recall": selected["match_recall"],
        "additional_metrics": {
            "coverage": selected["coverage"],
            "threshold_comparison": threshold_results,
            "missing_lines": missing_lines,
            "extra_lines": extra_lines,
            "incorrect_lines": incorrect_lines,
            "recommended_threshold_basis": "precision first, then coverage, then recall",
            "evaluated_rfqs": list(EVALUATED_RFQS),
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate RFQ outputs against answer keys")
    parser.add_argument("--output", type=Path, default=RESULT_PATH)
    args = parser.parse_args()

    results = evaluate()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")

    print(json.dumps(results, indent=2))
    print(f"Wrote {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
