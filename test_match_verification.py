from pathlib import Path

from src.extract import extract_rfq
from src.match import match_draft


for rfq_path in sorted(Path("rfqs").iterdir(), key=lambda path: path.name):
    extracted = extract_rfq(rfq_path)
    matched = match_draft(extracted)
    print(f"{rfq_path.name}: extracted={len(extracted.lines)} matched={sum(line.ridgeline_part_number is not None for line in matched.lines)}")
    for line in matched.lines:
        print(
            f"  line {line.line}: part={line.ridgeline_part_number}, "
            f"method={line.match_method}, confidence={line.confidence}, "
            f"review={line.needs_review}, flags={line.flags}"
        )
