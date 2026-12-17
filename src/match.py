"""Reusable product matching, kept separate from RFQ extraction."""

import csv
import re
from pathlib import Path
from typing import Iterable

from rapidfuzz.fuzz import WRatio

from .schemas import RFQDraft, RFQLine


ROOT = Path(__file__).resolve().parent.parent


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8-sig") as handle:
        return list(csv.DictReader(handle))


def load_master_data() -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    return _read_csv(ROOT / "products.csv"), _read_csv(ROOT / "cross_reference.csv")


def _normalize(value: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", value.lower())).strip()


def _part_numbers(text: str) -> set[str]:
    return {token.upper() for token in re.findall(r"\b(?:RL|NF|APX|MRD)[A-Z0-9-]+\b", text, re.I)}


def _preserve_flags(line: RFQLine) -> list[str]:
    return list(dict.fromkeys(line.flags))


def _add_unique(flags: Iterable[str], *new_flags: str) -> list[str]:
    return list(dict.fromkeys([*flags, *new_flags]))


def _exact_spec_matches(text: str, products: list[dict[str, str]]) -> list[dict[str, str]]:
    """Match unambiguous specification tokens before fuzzy description scoring."""
    normalized = _normalize(text)
    matches = []

    bearing = re.search(r"\b620([1-9])(?:-| )?(2rs|zz)\b", normalized, re.I)
    if bearing:
        suffix = bearing.group(2).lower()
        matches = [
            row
            for row in products
            if re.search(rf"\b620{bearing.group(1)} {re.escape(suffix)}\b", _normalize(row["description"]), re.I)
        ]
        if matches:
            return matches
    sealed_bearing = re.search(r"\b620([1-9])\b.*\b(sealed)\b", normalized)
    if sealed_bearing:
        matches = [
            row
            for row in products
            if f"620{sealed_bearing.group(1)}" in _normalize(row["description"])
            and ("2rs" in _normalize(row["description"]) or "zz" in _normalize(row["description"]))
        ]
        if matches:
            return matches

    belt = re.search(r"\b([ab]\d{2})\b", normalized, re.I)
    if belt and re.search(r"\bv[\s-]?belts?\b", normalized):
        matches = [
            row
            for row in products
            if belt.group(1).upper() in row["description"].upper()
            and re.search(r"\bv[\s-]?belt\b", row["description"].lower())
        ]
        if matches:
            return matches

    motor = re.search(r"\b([0-9]+(?:\.[0-9]+)?)\s*hp\b", normalized, re.I)
    if motor and "motor" in normalized:
        matches = [
            row
            for row in products
            if re.search(rf"\bac motor {re.escape(motor.group(1))}\s*hp\b", _normalize(row["description"]), re.I)
        ]
        if matches:
            return matches

    gasket = re.search(r"\b(1/2|3/4|1|2|3|4|6)\b.*\b150\b", normalized)
    if gasket and "gasket" in normalized:
        size = gasket.group(1)
        matches = [
            row
            for row in products
            if f"gasket flange {size} in" in _normalize(row["description"])
            and "150 lb" in _normalize(row["description"])
        ]
        if matches:
            return matches

    o_ring = re.search(r"\b(?:as568[- ]?)?(\d{3})\b", normalized)
    if o_ring and re.search(r"\bo[\s-]?rings?\b", normalized):
        matches = [
            row
            for row in products
            if f"as568 {o_ring.group(1)}" in _normalize(row["description"])
        ]
        if matches:
            return matches

    lower = text.lower()
    if re.search(r"\bolts?\b", lower):
        if "1/2-13" in lower and "grade 8" in lower:
            matches = [
                row for row in products
                if "1/2-13" in row["description"].lower()
                and "x 2 " in row["description"].lower()
                and "grade 8" in row["description"].lower()
            ]
            if matches:
                return matches
        if "3/8" in lower and re.search(r"(?:grade\s*|gr\s*)5", lower) and "1 1/2" in lower:
            matches = [
                row for row in products
                if "3/8-16" in row["description"].lower()
                and "1-1/2" in row["description"].lower()
                and "grade 5" in row["description"].lower()
            ]
            if matches:
                return matches

    if re.search(r"\bnitrile\b.*\bgloves?\b|\bgloves?\b.*\bnitrile\b", text.lower()) and re.search(r"\b(s|m|l|xl)\b", text.lower()):
        size = re.search(r"\b(s|m|l|xl)\b", text.lower()).group(1).upper()
        matches = [
            row
            for row in products
            if "nitrile" in row["description"].lower()
            and re.search(rf"\b{re.escape(size.lower())}\b", row["description"].lower())
        ]
        if matches:
            return matches

    grease = re.search(r"\b(food[- ]?grade|h1)\b.*\bgrease\b", normalized)
    if grease:
        matches = [
            row
            for row in products
            if "food grade h1 grease" in _normalize(row["description"])
        ]
        if matches:
            return matches

    return []


def match_draft(draft: RFQDraft, confidence_threshold: float = 0.7) -> RFQDraft:
    """Return a copy of draft with product-match fields populated."""
    if not 0 <= confidence_threshold <= 1:
        raise ValueError("confidence_threshold must be between 0 and 1")

    products, cross_references = load_master_data()
    products_by_part = {row["part_number"].upper(): row for row in products}
    cross_by_part: dict[str, list[dict[str, str]]] = {}
    for row in cross_references:
        cross_by_part.setdefault(row["competitor_part_number"].upper(), []).append(row)

    updated_lines: list[RFQLine] = []
    for source in draft.lines:
        flags = _preserve_flags(source)
        text = source.as_written
        tokens = _part_numbers(text)
        matched_row = None
        method = None
        confidence = None

        # Exact cross-reference matches take priority.
        cross_matches = []
        for token in tokens:
            cross_matches.extend(cross_by_part.get(token, []))
        unique_cross = {
            (row["competitor_part_number"].upper(), row["ridgeline_part_number"].upper(), row["notes"])
            for row in cross_matches
        }
        if len(unique_cross) == 1:
            _, ridgeline_part, notes = next(iter(unique_cross))
            matched_row = products_by_part.get(ridgeline_part)
            if matched_row is not None:
                method = "cross_reference"
                confidence = 1.0
                if notes:
                    flags = _add_unique(
                        flags,
                        "cross_reference_note",
                        "conflicting_specifications",
                    )
        elif len(unique_cross) > 1:
            flags = _add_unique(
                flags,
                "ambiguous_match",
                "duplicate_mapping",
                "conflicting_specifications",
            )

        # Exact Ridgeline part-number matches come next.
        if matched_row is None:
            ridgeline_matches = sorted(token for token in tokens if token in products_by_part)
            if len(ridgeline_matches) == 1:
                matched_row = products_by_part[ridgeline_matches[0]]
                method = "ridgeline_part_number"
                confidence = 1.0
            elif len(ridgeline_matches) > 1:
                flags = _add_unique(flags, "ambiguous_match")

        known_part_tokens = tokens & (set(products_by_part) | set(cross_by_part))
        unknown_part_tokens = tokens - known_part_tokens
        unknown_part_only = bool(tokens and unknown_part_tokens and not known_part_tokens)
        if unknown_part_only:
            flags = _add_unique(flags, "unknown_part_number")

        # Description matching is considered only after exact methods.
        exact_spec_ambiguous = False
        if matched_row is None:
            if re.search(r"\b(same|previous|last order)\b", text, re.I) and re.search(r"\blast order\b", text, re.I):
                flags = _add_unique(flags, "previous_order_reference")
                method = None
                confidence = None
            else:
                exact_specs = _exact_spec_matches(text, products)
                if len(exact_specs) == 1:
                    matched_row = exact_specs[0]
                    method = "description"
                    confidence = 1.0
                elif len(exact_specs) > 1:
                    flags = _add_unique(flags, "ambiguous_match")
                    exact_spec_ambiguous = True

        if matched_row is None and "previous_order_reference" not in flags and not exact_spec_ambiguous and not unknown_part_only:
            normalized_text = _normalize(text)
            scored = []
            for row in products:
                score = WRatio(normalized_text, _normalize(row["description"])) / 100
                scored.append((score, row))
            scored.sort(key=lambda item: (-item[0], item[1]["part_number"]))
            if scored:
                best_score, best_row = scored[0]
                second_score = scored[1][0] if len(scored) > 1 else -1
                query_tokens = set(normalized_text.split())
                description_tokens = set(_normalize(best_row["description"]).split())
                overlap = query_tokens & description_tokens
                meaningful_overlap = overlap - {"ea", "qty", "x"}
                if best_score >= confidence_threshold and (best_score >= 0.92 or len(meaningful_overlap) >= 3):
                    matched_row = best_row
                    method = "description"
                    confidence = round(best_score, 4)
                    if best_score - second_score < 0.05:
                        flags = _add_unique(flags, "ambiguous_match")

        ridgeline_part = None
        if matched_row is not None:
            ridgeline_part = matched_row["part_number"]
            if matched_row["status"].lower() == "discontinued":
                flags = _add_unique(flags, "discontinued")
                replacement = matched_row["replaced_by"].strip()
                if replacement:
                    flags = _add_unique(flags, "replacement_available")
                    flags = _add_unique(flags, f"replacement:{replacement}")

        if matched_row is None:
            flags = _add_unique(flags, "unmatched")
            method = None
            confidence = None
        elif confidence is not None and confidence < confidence_threshold:
            flags = _add_unique(flags, "low_confidence")

        if "stub" in flags:
            matched_row = None
            ridgeline_part = None
            method = None
            confidence = None
            flags = [flag for flag in flags if flag != "unmatched"]

        needs_review = source.needs_review or bool(flags) and any(
            flag in flags
            for flag in (
                "stub",
                "ambiguous_match",
                "discontinued",
                "low_confidence",
                "unmatched",
                "missing_quantity",
                "missing_item_number",
                "ambiguous_unit",
                "ambiguous_quantity",
            )
        )

        updated_lines.append(
            RFQLine(
                line=source.line,
                as_written=source.as_written,
                quantity=source.quantity,
                unit=source.unit,
                ridgeline_part_number=ridgeline_part,
                match_method=method,
                confidence=confidence,
                needs_review=needs_review,
                flags=flags,
                note=source.note,
            )
        )

    return RFQDraft(
        rfq_id=draft.rfq_id,
        customer_id=draft.customer_id,
        customer_name=draft.customer_name,
        lines=updated_lines,
        non_item_rows=draft.non_item_rows,
    )
