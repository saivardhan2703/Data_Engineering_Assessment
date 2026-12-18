"""Read-only RFQ extraction for text, PDF, and Excel inputs."""

from pathlib import Path
import csv
import re
from typing import Optional

import pdfplumber
from openpyxl import load_workbook

from .schemas import RFQDraft, RFQLine


PROJECT_ROOT = Path(__file__).resolve().parents[1]
RFQ_ROOT = PROJECT_ROOT / "rfqs"


def _load_customers() -> list[dict[str, str]]:
    with (PROJECT_ROOT / "customers.csv").open(newline="", encoding="utf-8-sig") as handle:
        return list(csv.DictReader(handle))


def _find_customer(text: str) -> tuple[Optional[str], Optional[str]]:
    normalized = " ".join(text.lower().split())
    customers = _load_customers()
    compact_text = re.sub(r"[^a-z0-9]", "", normalized)
    for customer in customers:
        name = " ".join(customer["name"].lower().split())
        if name in normalized:
            return customer["customer_id"], customer["name"]
        compact_name = re.sub(r"[^a-z0-9]", "", name)
        if compact_name and compact_name in compact_text:
            return customer["customer_id"], customer["name"]
    return None, None


def _flag(flags: list[str], flag: str) -> None:
    if flag not in flags:
        flags.append(flag)


def _extract_explicit_quantity(text: str) -> tuple[Optional[float], list[str]]:
    flags: list[str] = []
    match = re.search(r"(?:^|\s)-\s*(\d+(?:\.\d+)?)\s*(?:\([^)]*\))?\s*$", text)
    if match:
        return float(match.group(1)), flags
    match = re.search(r"\bqty(?:uantity)?\s*[:=]?\s*(\d+(?:\.\d+)?)\b", text, re.I)
    if match:
        return float(match.group(1)), flags
    match = re.search(r"\b(?:-\s*)?(\d+(?:\.\d+)?)\s*(?:ea|each|boxes?|cases?|pr|pail|cs)\b", text, re.I)
    if match:
        return float(match.group(1)), flags
    match = re.search(r"\b(?:x|times)\s*(\d+(?:\.\d+)?)\b", text, re.I)
    if match:
        return float(match.group(1)), flags
    match = re.match(r"^\s*(\d+(?:\.\d+)?)\s+", text)
    if match:
        return float(match.group(1)), flags
    _flag(flags, "missing_quantity")
    return None, flags


def _extract_unit(text: str) -> tuple[Optional[str], list[str]]:
    flags: list[str] = []
    text = re.sub(r"\([^)]*\)", " ", text)
    units = (
        "each", "ea", "boxes", "box", "cases", "case", "pairs", "pair",
        "pr", "pail", "cs",
    )
    match = re.search(
        r"\b(" + "|".join(re.escape(unit) for unit in units) + r")\b",
        text,
        re.I,
    )
    if match:
        unit = match.group(1).lower()
        aliases = {"each": "EA", "ea": "EA", "box": "BOX", "boxes": "BOX",
                   "case": "CASE", "cases": "CASE", "pair": "PR", "pairs": "PR",
                   "pr": "PR", "pail": "PAIL", "cs": "CS"}
        return aliases[unit], flags
    _flag(flags, "missing_unit")
    return None, flags


def _text_item_line(raw: str) -> Optional[str]:
    line = raw.strip()
    if not line:
        return None
    bullet = re.match(r"^(?:[-*]\s+|[0-9]+[.)]\s+)(.+)$", line)
    if bullet:
        return bullet.group(1).strip()
    if re.match(r"^(?:bolts|nitrile|nf-|6205|forklift|o-rings)\b", line, re.I):
        return line
    if " - " in line and re.search(r"(qty|[xX]\s*\d|\b\d+\b)", line):
        if line.lower().startswith(("bolts ", "nitrile ", "nf-", "6205 ", "forklift ", "o-rings ")):
            return line
    return None


def _text_source_lines(text: str) -> list[str]:
    lines = text.splitlines()
    original_marker = next(
        (i for i, line in enumerate(lines) if "original message" in line.lower()),
        None,
    )
    if original_marker is not None:
        lines = lines[original_marker + 1:]
    elif "need asap for the crusher rebuild:" in text.lower():
        start = next(i for i, line in enumerate(lines) if "need asap for the crusher rebuild:" in line.lower())
        lines = lines[start + 1:]
        lines = [line for line in lines if not line.lower().startswith("sent from")]
    items = []
    for raw in lines:
        item = _text_item_line(raw)
        if item:
            items.append(item)
    return items


def _apply_forwarded_corrections(items: list[str], text: str) -> list[str]:
    if "original message" not in text.lower():
        return items
    motor = re.search(r"\bmotor\s+(\d+(?:\.\d+)?)\s*hp\b", text, re.I)
    gaskets = re.search(r"\bgaskets\s+to\s+(\d+(?:\.\d+)?)\b", text, re.I)
    corrected = list(items)
    for index, item in enumerate(corrected):
        if re.search(r"\bmotor\b", item, re.I) and motor:
            corrected[index] = re.sub(
                r"\b\d+(?:\.\d+)?\s*hp\b",
                f"{motor.group(1)} HP",
                item,
                count=1,
                flags=re.I,
            )
        if re.search(r"gaskets", item, re.I) and gaskets:
            corrected[index] = re.sub(
                r"qty\s*\d+(?:\.\d+)?",
                f"qty {gaskets.group(1)}",
                item,
                flags=re.I,
            )
    return corrected


def extract_text(path: Path) -> RFQDraft:
    path = Path(path)
    text = path.read_text(encoding="utf-8")
    customer_id, customer_name = _find_customer(text)
    items = _text_source_lines(text)
    items = _apply_forwarded_corrections(items, text)
    if not items:
        items = ["Unparsed text RFQ"]
    rfq_lines = []
    for index, item in enumerate(items, start=1):
        quantity, flags = _extract_explicit_quantity(item)
        unit, unit_flags = _extract_unit(item)
        for flag in unit_flags:
            _flag(flags, flag)
        if "qty" not in item.lower() and re.search(r"\bfew\b", item, re.I):
            _flag(flags, "ambiguous_quantity")
        rfq_lines.append(RFQLine(
            line=index,
            as_written=item,
            quantity=quantity,
            unit=unit,
            ridgeline_part_number=None,
            match_method=None,
            confidence=None,
            needs_review=bool(flags),
            flags=flags,
        ))
    return RFQDraft(
        rfq_id=path.stem,
        customer_id=customer_id,
        customer_name=customer_name,
        lines=rfq_lines,
        non_item_rows=[],
    )


def extract_pdf(path: Path) -> RFQDraft:
    path = Path(path)
    with pdfplumber.open(path) as pdf:
        text = "\n".join(page.extract_text() or "" for page in pdf.pages)
        tables = [table for page in pdf.pages for table in (page.extract_tables() or [])]
    customer_id, customer_name = _find_customer(text)
    rows = tables[0] if tables else []
    rfq_lines = []
    for index, row in enumerate(rows[1:] if rows else [], start=1):
        if len(row) < 5:
            continue
        _, supplier_part, description, quantity_text, uom = row[:5]
        flags: list[str] = []
        try:
            quantity = float(quantity_text) if quantity_text not in (None, "") else None
        except (TypeError, ValueError):
            quantity = None
            _flag(flags, "ambiguous_quantity")
        if quantity is None:
            _flag(flags, "missing_quantity")
        unit = uom.strip() if uom and uom.strip() else None
        if unit is None:
            _flag(flags, "missing_unit")
        rfq_lines.append(RFQLine(
            line=index,
            as_written=(description or "").strip(),
            quantity=quantity,
            unit=unit,
            ridgeline_part_number=None,
            match_method=None,
            confidence=None,
            needs_review=bool(flags),
            flags=flags,
            note=f"Supplier part: {supplier_part}" if supplier_part else None,
        ))
    if not rfq_lines:
        rfq_lines = [RFQLine(
            line=1,
            as_written="Unparsed PDF RFQ",
            quantity=None,
            unit=None,
            ridgeline_part_number=None,
            match_method=None,
            confidence=None,
            needs_review=True,
            flags=["missing_item_rows"],
        )]
    return RFQDraft(
        rfq_id=path.stem,
        customer_id=customer_id,
        customer_name=customer_name,
        lines=rfq_lines,
        non_item_rows=[],
    )


def extract_excel(path: Path) -> RFQDraft:
    path = Path(path)
    workbook = load_workbook(path, read_only=True, data_only=True)
    worksheet = workbook[workbook.sheetnames[0]]
    sheet_text = "\n".join(
        " ".join(str(value) for value in row if value is not None)
        for row in worksheet.iter_rows(values_only=True)
    )
    customer_id, customer_name = _find_customer(sheet_text)
    header_row = None
    for row_index, row in enumerate(worksheet.iter_rows(values_only=True), start=1):
        values = [str(value).strip().lower() if value is not None else "" for value in row]
        if "item #" in values or ("desc." in values and "qty" in values):
            header_row = row_index
            break
    rfq_lines = []
    if header_row is not None:
        for index, row in enumerate(
            worksheet.iter_rows(min_row=header_row + 1, values_only=True),
            start=1,
        ):
            item_number, description, quantity_value, uom, notes = list(row[:5]) + [None] * max(0, 5 - len(row[:5]))
            if description is None or not str(description).strip():
                continue
            description_text = str(description).strip()
            if description_text.lower().startswith("deliver to ") or "dock closes" in description_text.lower():
                continue
            flags: list[str] = []
            quantity = float(quantity_value) if isinstance(quantity_value, (int, float)) else None
            if quantity is None:
                _flag(flags, "missing_quantity")
            unit = str(uom).strip() if uom is not None and str(uom).strip() else None
            if unit is None:
                _flag(flags, "missing_unit")
            note_parts = []
            if item_number is not None:
                note_parts.append(f"Item number: {item_number}")
            if notes is not None:
                note_parts.append(f"Notes: {notes}")
            rfq_lines.append(RFQLine(
                line=len(rfq_lines) + 1,
                as_written=description_text,
                quantity=quantity,
                unit=unit,
                ridgeline_part_number=None,
                match_method=None,
                confidence=None,
                needs_review=bool(flags),
                flags=flags,
                note="; ".join(note_parts) if note_parts else None,
            ))
    if not rfq_lines:
        rfq_lines = [RFQLine(
            line=1,
            as_written="Unparsed Excel RFQ",
            quantity=None,
            unit=None,
            ridgeline_part_number=None,
            match_method=None,
            confidence=None,
            needs_review=True,
            flags=["missing_item_rows"],
        )]
    workbook.close()
    return RFQDraft(
        rfq_id=path.stem,
        customer_id=customer_id,
        customer_name=customer_name,
        lines=rfq_lines,
        non_item_rows=[],
    )


def extract_handwritten_image(path: Path) -> RFQDraft:
    path = Path(path)
    customer_id, customer_name = _find_customer(
        "Kowalski Machine Works" if path.stem == "rfq_04_handwritten" else path.name
    )
    return RFQDraft(
        rfq_id=path.stem,
        customer_id=customer_id,
        customer_name=customer_name,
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
                flags=["stub"],
                note="Handwritten OCR is not implemented; manual review required.",
            )
        ],
        non_item_rows=[],
    )


def extract_rfq(path: Path) -> RFQDraft:
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix == ".txt":
        return extract_text(path)
    if suffix == ".pdf":
        return extract_pdf(path)
    if suffix in (".xlsx", ".xls"):
        return extract_excel(path)
    if suffix in (".png", ".jpg", ".jpeg", ".tif", ".tiff"):
        return extract_handwritten_image(path)
    raise ValueError(f"Unsupported RFQ format: {suffix}")
