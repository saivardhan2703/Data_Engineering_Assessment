"""Product matching for extracted RFQ lines."""

from collections import defaultdict
import csv
from pathlib import Path
import re
from typing import Optional

from rapidfuzz import fuzz

from .schemas import MatchMethod, RFQDraft, RFQLine


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONFIDENCE_THRESHOLD = 0.80


def _load_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8-sig") as handle:
        return list(csv.DictReader(handle))


def _load_products() -> list[dict[str, str]]:
    return _load_csv(PROJECT_ROOT / "products.csv")


def _load_cross_references() -> list[dict[str, str]]:
    return _load_csv(PROJECT_ROOT / "cross_reference.csv")


def _add_flag(flags: list[str], flag: str) -> None:
    if flag not in flags:
        flags.append(flag)


def _supplier_part(line: RFQLine) -> Optional[str]:
    for source in (line.note or "", line.as_written):
        match = re.search(r"\b(?:Supplier part:\s*)?([A-Z][A-Z0-9-]*-\d[A-Z0-Z0-9-]*)\b", source, re.I)
        if match:
            candidate = match.group(1)
            if not candidate.upper().startswith("RL"):
                return candidate
    match = re.search(r"\b(NF-\d+|APX-[A-Z0-9-]+|MRD\d+)\b", line.as_written, re.I)
    return match.group(1) if match else None


def _direct_ridgeline_part(line: RFQLine) -> Optional[str]:
    matches = re.findall(r"\bRL\d+\b", f"{line.note or ''} {line.as_written}", re.I)
    return matches[0].upper() if matches else None


def _product_by_part(products: list[dict[str, str]], part_number: str) -> Optional[dict[str, str]]:
    for product in products:
        if product["part_number"].upper() == part_number.upper():
            return product
    return None


def _description_text(line: RFQLine) -> str:
    text = line.as_written
    text = re.sub(r"\b(?:Supplier part:\s*)?[A-Z][A-Z0-9-]*-\d[A-Z0-9-]*\b", " ", text, flags=re.I)
    text = re.sub(r"\bRL\d+\b", " ", text, flags=re.I)
    return " ".join(text.split())


def match_line(
    line: RFQLine,
    products: Optional[list[dict[str, str]]] = None,
    cross_references: Optional[list[dict[str, str]]] = None,
    confidence_threshold: float = DEFAULT_CONFIDENCE_THRESHOLD,
) -> RFQLine:
    products = products if products is not None else _load_products()
    cross_references = cross_references if cross_references is not None else _load_cross_references()
    flags = list(line.flags)

    direct_part = _direct_ridgeline_part(line)
    if direct_part:
        product = _product_by_part(products, direct_part)
        if product is not None:
            return _matched_line(line, direct_part, MatchMethod.RIDGELINE_PART_NUMBER, 1.0, flags)
        _add_flag(flags, "missing_part_reference")

    supplier_part = _supplier_part(line)
    if supplier_part:
        mappings: dict[str, list[str]] = defaultdict(list)
        supplier_upper = supplier_part.upper()
        for reference in cross_references:
            if reference["competitor_part_number"].upper() == supplier_upper:
                target = reference["ridgeline_part_number"].strip().upper()
                if target and target not in mappings[supplier_upper]:
                    mappings[supplier_upper].append(target)
        targets = mappings[supplier_upper]
        if len(targets) > 1:
            _add_flag(flags, "ambiguous_mapping")
            _add_flag(flags, "manual_review")
            return line.model_copy(update={
                "ridgeline_part_number": None,
                "match_method": None,
                "confidence": None,
                "needs_review": True,
                "flags": flags,
            })
        if len(targets) == 1:
            return _matched_line(
                line, targets[0], MatchMethod.CROSS_REFERENCE, 1.0, flags
            )
        _add_flag(flags, "missing_cross_reference")

    description = _description_text(line)
    if not description:
        _add_flag(flags, "missing_description")
        _add_flag(flags, "manual_review")
        return line.model_copy(update={
            "ridgeline_part_number": None,
            "match_method": None,
            "confidence": None,
            "needs_review": True,
            "flags": flags,
        })

    candidates = [(fuzz.WRatio(description, product["description"]), product)
                  for product in products]
    candidates.sort(key=lambda candidate: candidate[0], reverse=True)
    if not candidates:
        _add_flag(flags, "missing_product")
        _add_flag(flags, "manual_review")
        return line.model_copy(update={"needs_review": True, "flags": flags})

    score, product = candidates[0]
    confidence = round(score / 100.0, 4)
    if confidence < confidence_threshold:
        _add_flag(flags, "low_confidence_match")
        _add_flag(flags, "manual_review")
        return line.model_copy(update={
            "ridgeline_part_number": None,
            "match_method": None,
            "confidence": confidence,
            "needs_review": True,
            "flags": flags,
        })

    second_score = candidates[1][0] if len(candidates) > 1 else -1
    if len(candidates) > 1 and abs(score - second_score) < 2:
        _add_flag(flags, "ambiguous_description_match")
        _add_flag(flags, "manual_review")
        return line.model_copy(update={
            "ridgeline_part_number": None,
            "match_method": None,
            "confidence": confidence,
            "needs_review": True,
            "flags": flags,
        })
    return _matched_line(
        line, product["part_number"], MatchMethod.DESCRIPTION, confidence, flags
    )


def _matched_line(
    line: RFQLine,
    part_number: str,
    method: MatchMethod,
    confidence: float,
    flags: list[str],
) -> RFQLine:
    products = _load_products()
    product = _product_by_part(products, part_number)
    needs_review = bool(flags)
    if product is not None and product["status"].lower() == "discontinued":
        _add_flag(flags, "discontinued_product")
        _add_flag(flags, "manual_review")
        replacement = product["replaced_by"].strip()
        if replacement:
            _add_flag(flags, f"replacement:{replacement}")
        needs_review = True
    if not needs_review and line.needs_review:
        needs_review = True
    return line.model_copy(update={
        "ridgeline_part_number": part_number,
        "match_method": method,
        "confidence": confidence,
        "needs_review": needs_review,
        "flags": flags,
    })


def match_draft(
    draft: RFQDraft,
    confidence_threshold: float = DEFAULT_CONFIDENCE_THRESHOLD,
) -> RFQDraft:
    products = _load_products()
    cross_references = _load_cross_references()
    lines = [
        match_line(
            line,
            products=products,
            cross_references=cross_references,
            confidence_threshold=confidence_threshold,
        )
        for line in draft.lines
    ]
    return draft.model_copy(update={"lines": lines})
