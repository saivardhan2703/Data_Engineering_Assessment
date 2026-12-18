"""Basic read-only extraction smoke tests."""

from pathlib import Path

from src.extract import extract_rfq


PROJECT_ROOT = Path(__file__).resolve().parent


def main() -> None:
    cases = [
        PROJECT_ROOT / "rfqs" / "rfq_01_email.txt",
        PROJECT_ROOT / "rfqs" / "rfq_02_clearwater.pdf",
        PROJECT_ROOT / "rfqs" / "rfq_03_tricounty.xlsx",
        PROJECT_ROOT / "rfqs" / "rfq_04_handwritten.png",
        PROJECT_ROOT / "rfqs" / "rfq_05_forwarded_chain.txt",
        PROJECT_ROOT / "rfqs" / "rfq_06_messy.txt",
    ]
    for path in cases:
        draft = extract_rfq(path)
        draft.model_validate(draft.model_dump())
        print(
            f"{path.name}: customer={draft.customer_id or 'null'}, "
            f"lines={len(draft.lines)}, "
            f"review={sum(line.needs_review for line in draft.lines)}"
        )
        for line in draft.lines:
            print(
                f"  {line.line}: {line.as_written} "
                f"qty={line.quantity if line.quantity is not None else 'null'} "
                f"unit={line.unit or 'null'} flags={line.flags}"
            )


if __name__ == "__main__":
    main()
