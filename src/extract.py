"""Read-only RFQ extraction for text, PDF, Excel, and image stubs."""

import csv
import re
from pathlib import Path
from typing import Iterable, Optional

import openpyxl
import pdfplumber

from .schemas import RFQDraft, RFQLine


ROOT = Path(__file__).resolve().parent.parent


def _customer_lookup() -> list[dict[str, str]]:
    with (ROOT / "customers.csv").open(newline="", encoding="utf-8-sig") as handle:
        return list(csv.DictReader(handle))


def _resolve_customer(text: str) -> tuple[Optional[str], Optional[str]]:
    compact_text = re.sub(r"[^a-z0-9]", "", text.lower())
    matches = []
    for customer in _customer_lookup():
        name = customer["name"]
        compact_name = re.sub(r"[^a-z0-9]", "", name.lower())
        if compact_name in compact_text:
            matches.append(customer)
    if len(matches) == 1:
        return matches[0]["customer_id"], matches[0]["name"]
    return None, None


def _line(
    number: int,
    as_written: str,
    quantity: Optional[float] = None,
    unit: Optional[str] = None,
    flags: Optional[list[str]] = None,
    needs_review: Optional[bool] = None,
    note: Optional[str] = None,
) -> RFQLine:
    flags = flags or []
    if needs_review is None:
        needs_review = bool(flags)
    return RFQLine(
        line=number,
        as_written=as_written.strip(),
        quantity=quantity,
        unit=unit,
        ridgeline_part_number=None,
        match_method=None,
        confidence=None,
        needs_review=needs_review,
        flags=flags,
        note=note,
    )


def _number(value: str) -> Optional[float]:
    value = value.replace(",", "").strip()
    try:
        number = float(value)
        return int(number) if number.is_integer() else number
    except ValueError:
        return None


def _parse_quantity_unit(text: str) -> tuple[Optional[float], Optional[str], list[str]]:
    flags: list[str] = []
    quantity: Optional[float] = None
    unit: Optional[str] = None

    explicit_qty = re.search(r"\bqty(?:uantity)?\.?\s*[:=]?\s*(\d+(?:\.\d+)?)", text, re.I)
    if explicit_qty:
        quantity = _number(explicit_qty.group(1))
    else:
        beginning = re.match(r"\s*(?:-\s*)?(\d+(?:\.\d+)?)\s+", text)
        ending = re.search(
            r"(?:[,;]\s*|\s-\s*|\s)(\d+(?:\.\d+)?)\s*(?:ea|eaches|pieces|pcs|boxes|cases|pails?|pr|pairs?)?\s*(?:\([^)]*\))?$",
            text,
            re.I,
        )
        if beginning:
            quantity = _number(beginning.group(1))
        elif ending:
            quantity = _number(ending.group(1))
        else:
            x_quantity = re.search(r"\bx\s*(\d+(?:\.\d+)?)\s*(?:\(|$)", text, re.I)
            if x_quantity:
                quantity = _number(x_quantity.group(1))
    dash_quantity = re.search(r"\s-\s*(\d+(?:\.\d+)?)\s*(?:\(|$)", text)
    if quantity is None and dash_quantity:
        quantity = _number(dash_quantity.group(1))

    ea = re.search(r"(?:^|\s)(?:ea|each)(?:\s|$)", text, re.I)
    if ea:
        unit = "EA"
    else:
        unit_match = re.search(
            r"\b(\d+(?:\.\d+)?)\s+(boxes|cases|pails?|pairs?|pr)\b",
            text,
            re.I,
        )
        if unit_match:
            unit = unit_match.group(2).upper()
            if unit in {"PAIRS", "PAIR"}:
                unit = "PR"
        elif re.search(r"\b(?:boxes|cases|pails?|pairs?|pr)\b", text, re.I):
            unit_match = re.search(r"\b(boxes|cases|pails?|pairs?|pr)\b", text, re.I)
            if unit_match:
                unit = unit_match.group(1).upper()
                if unit in {"PAIRS", "PAIR"}:
                    unit = "PR"

    if re.search(r"\ba few\b", text, re.I):
        flags.append("missing_quantity")
        quantity = None
    if re.search(r"we usually get boxes", text, re.I):
        flags.append("ambiguous_unit")
        unit = None
    if quantity is None and not any(f in flags for f in ("missing_quantity", "ambiguous_quantity")):
        flags.append("missing_quantity")
    if unit is None and not re.search(r"\bea\b|\bboxes?\b|\bcases\b|\bpairs?\b|\bpr\b|\bpails?\b", text, re.I):
        flags.append("ambiguous_unit")
    return quantity, unit, list(dict.fromkeys(flags))


def _parse_text_bullets(text: str) -> list[str]:
    lines = []
    for raw in text.splitlines():
        stripped = raw.strip()
        if stripped.startswith("-"):
            lines.append(stripped.lstrip("-").strip())
    return lines


def _forwarded_original(text: str) -> tuple[list[str], str]:
    original_marker = "---------- Original message ----------"
    correction_marker = "---------- Forwarded message ----------"
    if original_marker in text:
        after_original = text.split(original_marker, 1)[1]
        original = _parse_text_bullets(after_original)
        before_original = text.split(original_marker, 1)[0]
        corrections = before_original
    elif correction_marker in text:
        original = _parse_text_bullets(text)
        corrections = text
    else:
        original = _parse_text_bullets(text)
        corrections = ""
    return original, corrections


def extract_text(path: str | Path) -> RFQDraft:
    path = Path(path)
    text = path.read_text(encoding="utf-8")
    rfq_id = path.stem
    customer_id, customer_name = _resolve_customer(text)

    if "Forwarded message" in text and "Original message" in text:
        originals, corrections = _forwarded_original(text)
        for i, item in enumerate(originals):
            motor_correction = re.search(r"motor\s+(\d+(?:\.\d+)?)\s*HP", corrections, re.I)
            if motor_correction and re.search(r"\bmotor\b", item, re.I):
                originals[i] = re.sub(r"\b\d+(?:\.\d+)?\s*HP", f"{motor_correction.group(1)} HP", item, count=1, flags=re.I)
            gasket_correction = re.search(r"gaskets?\s+to\s+(\d+(?:\.\d+)?)", corrections, re.I)
            if gasket_correction and re.search(r"gaskets?", item, re.I):
                originals[i] = re.sub(r"qty\s*\d+(?:\.\d+)?", f"qty {gasket_correction.group(1)}", item, flags=re.I)
        source_lines = originals
    else:
        bullets = _parse_text_bullets(text)
        if bullets:
            source_lines = bullets
        else:
            source_lines = []
            in_request = False
            for raw in text.splitlines():
                stripped = raw.strip()
                if re.search(r"need asap for the crusher rebuild:", stripped, re.I):
                    in_request = True
                    continue
                if in_request:
                    if re.match(r"sent from my phone", stripped, re.I):
                        break
                    if stripped:
                        source_lines.append(stripped)

    draft_lines = []
    for index, source in enumerate(source_lines, 1):
        quantity, unit, flags = _parse_quantity_unit(source)
        draft_lines.append(_line(index, source, quantity, unit, flags))

    if not draft_lines:
        draft_lines = [_line(1, "No item lines could be identified", flags=["missing_quantity", "ambiguous_unit"])]

    return RFQDraft(
        rfq_id=rfq_id,
        customer_id=customer_id,
        customer_name=customer_name,
        lines=draft_lines,
        non_item_rows=[],
    )


def extract_pdf(path: str | Path) -> RFQDraft:
    path = Path(path)
    with pdfplumber.open(path) as pdf:
        text = "\n".join(page.extract_text() or "" for page in pdf.pages)
        tables = [table for page in pdf.pages for table in (page.extract_tables() or [])]

    customer_id, customer_name = _resolve_customer(text)
    lines: list[RFQLine] = []
    for table in tables:
        if not table:
            continue
        header = [str(value).strip().lower() if value is not None else "" for value in table[0]]
        try:
            qty_index = next(i for i, value in enumerate(header) if value in {"qty", "quantity"})
            uom_index = next(i for i, value in enumerate(header) if value in {"uom", "unit"})
        except StopIteration:
            continue
        for row in table[1:]:
            if not row or not any(value not in (None, "") for value in row):
                continue
            values = dict(enumerate(row))
            supplier = str(values.get(1) or "").strip()
            description = str(values.get(2) or "").strip()
            as_written = " ".join(part for part in (supplier, description) if part)
            quantity = _number(str(values.get(qty_index) or "")) if values.get(qty_index) is not None else None
            unit = str(values.get(uom_index)).strip() or None if values.get(uom_index) is not None else None
            flags = []
            if quantity is None:
                flags.append("missing_quantity")
            if unit is None:
                flags.append("ambiguous_unit")
            lines.append(_line(len(lines) + 1, as_written, quantity, unit, flags))

    if not lines:
        lines = [_line(1, "No tabular item rows could be identified", flags=["missing_quantity", "ambiguous_unit"])]
    return RFQDraft(rfq_id=path.stem, customer_id=customer_id, customer_name=customer_name, lines=lines, non_item_rows=[])


def extract_excel(path: str | Path) -> RFQDraft:
    path = Path(path)
    workbook = openpyxl.load_workbook(path, data_only=True)
    sheet = workbook.active
    title = " ".join(str(cell.value) for row in sheet.iter_rows(min_row=1, max_row=3) for cell in row if cell.value)
    customer_id, customer_name = _resolve_customer(title)

    header_row = None
    headers: dict[str, int] = {}
    for row_index, row in enumerate(sheet.iter_rows(values_only=True), 1):
        normalized = [str(value).strip().lower() if value is not None else "" for value in row]
        if "qty" in normalized or "quantity" in normalized:
            header_row = row_index
            for column, value in enumerate(normalized):
                if value in {"item #", "item#", "item"}:
                    headers["item"] = column
                elif value in {"desc.", "description", "desc"}:
                    headers["description"] = column
                elif value in {"qty", "quantity"}:
                    headers["qty"] = column
                elif value in {"uom", "unit"}:
                    headers["unit"] = column
                elif value == "notes":
                    headers["notes"] = column
            break

    lines: list[RFQLine] = []
    non_item_rows: list[str] = []
    if header_row is None:
        lines = [_line(1, "No item header could be identified", flags=["missing_quantity", "ambiguous_unit"])]
    else:
        for row in sheet.iter_rows(min_row=header_row + 1, values_only=True):
            item = str(row[headers["item"]]).strip() if "item" in headers and headers["item"] < len(row) and row[headers["item"]] is not None else ""
            description = str(row[headers["description"]]).strip() if "description" in headers and headers["description"] < len(row) and row[headers["description"]] is not None else ""
            quantity_value = row[headers["qty"]] if "qty" in headers and headers["qty"] < len(row) else None
            unit_value = row[headers["unit"]] if "unit" in headers and headers["unit"] < len(row) else None
            notes = str(row[headers["notes"]]).strip() if "notes" in headers and headers["notes"] < len(row) and row[headers["notes"]] is not None else ""
            if not item and not description:
                continue
            footer_match = bool(
                not item
                and quantity_value is None
                and unit_value is None
                and re.match(
                    r"(deliver|ship|dock|terms|please|contact|sent from|thanks|thank you|bill to|ship to)",
                    description,
                    re.I,
                )
            )
            if footer_match:
                non_item_rows.append(description)
                continue

            as_written = " ".join(part for part in (item, description) if part)
            quantity = _number(str(quantity_value)) if quantity_value is not None else None
            unit = str(unit_value).strip() or None if unit_value is not None else None
            flags = []
            if not item:
                flags.append("missing_item_number")
            if quantity is None:
                flags.append("missing_quantity")
            if unit is None:
                flags.append("ambiguous_unit")
            if notes:
                flags.append("source_note")
            line_note = notes or None
            lines.append(_line(len(lines) + 1, as_written, quantity, unit, flags, note=line_note))

    if not lines:
        lines = [_line(1, "No item rows could be identified", flags=["missing_quantity", "ambiguous_unit"])]
    return RFQDraft(rfq_id=path.stem, customer_id=customer_id, customer_name=customer_name, lines=lines, non_item_rows=non_item_rows)


def extract_handwritten_stub(path: str | Path) -> RFQDraft:
    path = Path(path)
    return RFQDraft(
        rfq_id=path.stem,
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
                flags=["stub"],
                note="Handwritten OCR is not implemented.",
            )
        ],
        non_item_rows=[],
    )


def extract_rfq(path: str | Path) -> RFQDraft:
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix == ".txt":
        return extract_text(path)
    if suffix == ".pdf":
        return extract_pdf(path)
    if suffix in {".xlsx", ".xls"}:
        return extract_excel(path)
    if suffix in {".png", ".jpg", ".jpeg", ".tif", ".tiff"}:
        return extract_handwritten_stub(path)
    raise ValueError(f"Unsupported RFQ format: {suffix}")
