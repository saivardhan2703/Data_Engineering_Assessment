"""Evaluate generated pipeline drafts against the three provided answer keys."""

import argparse
import json
from pathlib import Path
from typing import Iterable

from .extract import extract_rfq
from .match import match_draft


PROJECT_ROOT = Path(__file__).resolve().parents[1]
ANSWER_KEY_DIR = PROJECT_ROOT / "answer_key"
OUTPUT_DIR = PROJECT_ROOT / "outputs"
EVALUATED_RFQS = (
    "rfq_01_email",
    "rfq_02_clearwater",
    "rfq_03_tricounty",
)
THRESHOLDS = (0.70, 0.80, 0.90)


def _threshold_actual(rfq_id: str, threshold: float) -> dict:
    candidates = {
        ".txt": PROJECT_ROOT / "rfqs" / f"{rfq_id}.txt",
        ".pdf": PROJECT_ROOT / "rfqs" / f"{rfq_id}.pdf",
        ".xlsx": PROJECT_ROOT / "rfqs" / f"{rfq_id}.xlsx",
    }
    path = next(path for path in candidates.values() if path.exists())
    draft = extract_rfq(path)
    draft = match_draft(draft, confidence_threshold=threshold)
    return draft.model_dump(mode="json")


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _safe_float(value) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def extraction_accuracy(expected: dict, actual: dict) -> tuple[float, dict]:
    checks = 0
    passed = 0
    details = {}

    def compare(name: str, expected_value, actual_value) -> None:
        nonlocal checks, passed
        checks += 1
        ok = expected_value == actual_value
        passed += int(ok)
        details[name] = ok

    compare("customer_id", expected.get("customer_id"), actual.get("customer_id"))
    expected_lines = expected.get("lines", [])
    actual_lines = actual.get("lines", [])
    compare("line_count", len(expected_lines), len(actual_lines))
    for index, expected_line in enumerate(expected_lines):
        prefix = f"line_{index + 1}"
        if index >= len(actual_lines):
            compare(f"{prefix}_present", True, False)
            continue
        actual_line = actual_lines[index]
        compare(f"{prefix}_quantity", _safe_float(expected_line.get("quantity")), _safe_float(actual_line.get("quantity")))
        compare(f"{prefix}_unit", expected_line.get("unit"), actual_line.get("unit"))

    return (passed / checks if checks else 0.0), details


def matching_metrics(expected: dict, actual: dict, threshold: float) -> dict:
    expected_lines = expected.get("lines", [])
    actual_lines = actual.get("lines", [])
    tp = fp = fn = 0
    missing = []
    extra = []
    incorrect = []

    for index, expected_line in enumerate(expected_lines):
        expected_part = expected_line.get("expected_part_number")
        if index >= len(actual_lines):
            if expected_part is not None:
                fn += 1
                missing.append(index + 1)
            continue
        actual_line = actual_lines[index]
        confidence = _safe_float(actual_line.get("confidence"))
        predicted_part = actual_line.get("ridgeline_part_number")
        accepted = predicted_part is not None and confidence is not None and confidence >= threshold

        if accepted:
            if expected_part is not None and predicted_part == expected_part:
                tp += 1
            elif expected_part is not None:
                fp += 1
                incorrect.append(index + 1)
            else:
                fp += 1
                extra.append(index + 1)
        elif expected_part is not None:
            fn += 1
            missing.append(index + 1)

    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    reviewed = sum(
        1 for line in actual_lines
        if line.get("needs_review") is True
        or not (
            line.get("ridgeline_part_number") is not None
            and (_safe_float(line.get("confidence")) or 0.0) >= threshold
        )
    )
    coverage = sum(
        1 for line in actual_lines
        if line.get("ridgeline_part_number") is not None
        and (_safe_float(line.get("confidence")) or 0.0) >= threshold
    ) / len(actual_lines) if actual_lines else 0.0

    return {
        "precision": precision,
        "recall": recall,
        "review_coverage": reviewed / len(actual_lines) if actual_lines else 0.0,
        "match_coverage": coverage,
        "true_positives": tp,
        "false_positives": fp,
        "false_negatives": fn,
        "missing_lines": missing,
        "extra_lines": extra,
        "incorrect_matches": incorrect,
    }


def evaluate(thresholds: Iterable[float] = THRESHOLDS) -> dict:
    thresholds = tuple(thresholds)
    if 0.80 in thresholds:
        for rfq_id in EVALUATED_RFQS:
            rerun = _threshold_actual(rfq_id, 0.80)
            baseline = _read_json(OUTPUT_DIR / f"{rfq_id}.json")
            if rerun != baseline:
                raise RuntimeError(
                    f"{rfq_id} baseline pipeline output does not match an independent 0.80 rerun"
                )
    extraction_scores = []
    threshold_metrics = []
    missing_lines = {}
    extra_lines = {}
    incorrect_matches = {}

    for rfq_id in EVALUATED_RFQS:
        expected = _read_json(ANSWER_KEY_DIR / f"{rfq_id}.json")
        actual = _threshold_actual(rfq_id, 0.80)
        score, _ = extraction_accuracy(expected, actual)
        extraction_scores.append(score)

    for threshold in thresholds:
        aggregate = {"precision": 0.0, "recall": 0.0, "review_coverage": 0.0,
                     "match_coverage": 0.0, "true_positives": 0,
                     "false_positives": 0, "false_negatives": 0}
        for rfq_id in EVALUATED_RFQS:
            expected = _read_json(ANSWER_KEY_DIR / f"{rfq_id}.json")
            actual = _threshold_actual(rfq_id, threshold)
            metrics = matching_metrics(expected, actual, threshold)
            for key in ("true_positives", "false_positives", "false_negatives"):
                aggregate[key] += metrics[key]
            missing_lines.setdefault(threshold, {}).update({rfq_id: metrics["missing_lines"]})
            extra_lines.setdefault(threshold, {}).update({rfq_id: metrics["extra_lines"]})
            incorrect_matches.setdefault(threshold, {}).update({rfq_id: metrics["incorrect_matches"]})
            aggregate["precision"] += metrics["precision"]
            aggregate["recall"] += metrics["recall"]
            aggregate["review_coverage"] += metrics["review_coverage"]
            aggregate["match_coverage"] += metrics["match_coverage"]

        count = len(EVALUATED_RFQS)
        precision = aggregate["true_positives"] / (
            aggregate["true_positives"] + aggregate["false_positives"]
        ) if aggregate["true_positives"] + aggregate["false_positives"] else 0.0
        recall = aggregate["true_positives"] / (
            aggregate["true_positives"] + aggregate["false_negatives"]
        ) if aggregate["true_positives"] + aggregate["false_negatives"] else 0.0
        threshold_metrics.append({
            "threshold": threshold,
            "precision": round(precision, 6),
            "recall": round(recall, 6),
            "review_coverage": round(aggregate["review_coverage"] / count, 6),
            "match_coverage": round(aggregate["match_coverage"] / count, 6),
            "true_positives": aggregate["true_positives"],
            "false_positives": aggregate["false_positives"],
            "false_negatives": aggregate["false_negatives"],
        })

    selected = next(
        (metrics for metrics in threshold_metrics if metrics["threshold"] == 0.80),
        max(threshold_metrics, key=lambda metrics: (metrics["precision"], metrics["recall"]))
        if threshold_metrics else None,
    )
    if selected is None:
        raise RuntimeError("No threshold results available")

    return {
        "threshold": selected["threshold"],
        "extraction_accuracy": round(sum(extraction_scores) / len(extraction_scores), 6),
        "match_precision": selected["precision"],
        "match_recall": selected["recall"],
        "review_coverage": selected["review_coverage"],
        "threshold_results": threshold_metrics,
        "missing_lines": missing_lines,
        "extra_lines": extra_lines,
        "incorrect_matches": incorrect_matches,
        "additional_metrics": {
            "threshold_results": threshold_metrics,
            "review_coverage": selected["review_coverage"],
            "match_coverage": selected["match_coverage"],
            "true_positives": selected["true_positives"],
            "false_positives": selected["false_positives"],
            "false_negatives": selected["false_negatives"],
            "missing_lines": missing_lines,
            "extra_lines": extra_lines,
            "incorrect_matches": incorrect_matches,
        },
    }


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evaluate RFQ pipeline outputs")
    parser.add_argument("--output", type=Path, default=PROJECT_ROOT / "evaluation" / "results.json")
    args = parser.parse_args(list(argv) if argv is not None else None)
    results = evaluate()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(results, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
