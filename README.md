# Ridgeline Quote Desk

## Repository

https://github.com/saivardhan2703/Data_Engineering_Assessment

This repository contains a local RFQ extraction, matching, validation, and evaluation workflow for six supplied RFQ formats.

## How to Run

From the repository root:

```text
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python -m src.pipeline
python -m src.evaluate
```

The executable pipeline writes one JSON draft per supported RFQ to `outputs/`. Its default confidence threshold is `0.70`:

```text
python -m src.pipeline --threshold 0.70
```

The standalone evaluator reads the three answer keys under `answer_key/` and generated JSON under `outputs/`, then writes `evaluation/results.json`.

## Approach

### Implemented extraction

- Text RFQs: email headers, bullet items, forwarded-message corrections, and messy free text.
- PDF RFQs: `pdfplumber` text/table extraction.
- Excel RFQs: `openpyxl` sheet/header parsing, including rows without item numbers and separate non-item/footer rows.
- Handwritten images: review-required stub rather than unsupported OCR claims.

Unknown quantities and units remain `null` and receive ambiguity/missing-data flags; the extractor does not guess. Forwarded corrections are applied where the source text clearly identifies an update.

### Implemented matching

- Exact competitor cross-reference matches.
- Exact Ridgeline part-number matches.
- Specification-aware exact matching for supported unambiguous descriptions.
- RapidFuzz description fallback.
- Duplicate mappings, conflicting specifications, discontinued items, replacements, unknown parts, and unmatched items receive review flags.
- Exact extraction flags are preserved. Previous-order references remain unresolved.
- No prices or availability are inferred or invented.

### Schema and execution

Pydantic validates top-level drafts and lines, nullable unknown fields, supported match methods, confidence range `0–1`, sequential line numbers, and stub review requirements. Processing failures become review-required stubs.

## Evaluation

All displayed metrics are calculated by [src/evaluate.py](src/evaluate.py) from the three answer-key RFQs and generated outputs. Answer-key access is isolated to the evaluator.

### Actual results

- Extraction accuracy: `0.8070175438596491`
- Match precision: `0.9285714285714286`
- Match recall: `0.8125`
- Coverage: `0.7368421052631579`
- Recommended threshold: `0.70`

For `0.70`, `0.80`, and `0.90`, the checked run produced the same precision, recall, and coverage; 0.70 is selected by the precision-first, coverage, recall, lower-threshold tie-break and is now the pipeline/matching default.

### Metric formulas

- Extraction accuracy = correctly matched extracted fields / evaluated extracted fields.
- Match precision = true positives / (true positives + false positives).
- Match recall = true positives / (true positives + false negatives).
- Coverage = lines for which a part and confidence meet the threshold / all evaluated answer-key lines.

The evaluator's additional metrics include threshold comparisons, missing/extra lines, incorrect fields, and evaluated RFQ IDs.

### Threshold consistency

The evaluator recommends `0.70`, and [src/pipeline.py](src/pipeline.py) plus [src/match.py](src/match.py) default to `0.70`. Explicit `--threshold` overrides remain available.

### Limitations

- Handwritten OCR is not implemented.
- Text/PDF/Excel parsing is fixture-oriented and may need format-specific hardening.
- Some units and quantities are intentionally unresolved.
- Previous-order references cannot be resolved without order history.
- Current fuzzy matching can require human review for near matches.
- Evaluation covers only the three RFQs with provided answer keys.

### Labeled Dataset Growth Strategy

**Dataset growth strategy (proposed):**

1. Collect anonymized or approved RFQs spanning each supported format.
2. Store source, extraction result, matched result, human correction, reviewer, and timestamp as separate labeled records.
3. Create held-out format-stratified splits; do not tune against the held-out set.
4. Label unresolved quantities/units, ambiguous units, forwarded corrections, continuation rows, duplicate mappings, substitutions, and discontinued parts.
5. Re-train or calibrate parsers/matchers, then require precision/coverage thresholds and regression tests before promotion.

## Production

```mermaid
flowchart LR
    SRC[Email, PDF, Excel, Image ingestion] --> VAL[Format validation and quarantine]
    VAL --> STOR[(Encrypted US-region RFQ storage)]
    STOR --> EX[Extraction and Pydantic validation]
    EX --> MATCH[Cross-reference and description matching]
    MATCH --> PRICE[Existing pricing system]
    MATCH --> INV[Existing inventory system]
    PRICE --> APR[Human approval]
    INV --> APR
    APR -->|Approved or corrected| STORE[Approved draft and feedback]
    APR -->|Reject / escalate| FAIL[Failure handling and queue]
    STORE --> FB[Feedback collection and retraining labels]
    FB --> MATCH
    EX --> MON[Monitoring and alerts]
    MATCH --> MON
    PRICE --> MON
    INV --> MON
    FAIL --> MON
    US[US-region residency and access controls] -.-> STOR
    US -.-> MATCH
    US -.-> STORE
```

### Proposed production considerations

- **Failure handling:** reject unsupported or corrupted formats, quarantine parsing failures, create review stubs, retry transient service errors with bounded attempts, and route persistent failures to a human queue.
- **Monitoring and alerts:** track parse success, validation failures, match coverage, review rate, confidence distribution, downstream latency/errors, and drift; page on sustained extraction/matching or dependency failures.
- **Human approval:** required before operational downstream use; no automatic quote sending is implemented or proposed.
- **Feedback:** capture accepted/rejected matches and corrected values as labeled, access-controlled records.
- **US data residency:** proposed processing and storage should remain in approved US regions with encryption, tenant boundaries, audit logs, retention, and regional backup policies.
- **Cost and latency assumptions:** A local document with one to six lines is estimated at 1–3 seconds end-to-end with local parsers and matching, excluding human review. Cloud OCR/LLM or managed document services could add roughly 2–10 seconds and usage-dependent cost. These are planning assumptions, not measured production benchmarks.
- **Additional formats:** add format detection/adapters and fixtures; OCR providers or a vetted OCR/OCR+LLM workflow would be introduced only with accuracy and residency controls.

### Priorities for two additional weeks

1. Expand test fixtures and correct extraction edge cases, especially units and continuation rows.
2. Improve fuzzy-match guardrails and specification-aware matching.
3. Add controlled answer-key-free regression tests and CI.
4. Add an auditable human-review and correction workflow.
5. Instrument latency, failure, coverage, precision, and drift metrics.
6. Validate US-region hosting, encryption, retention, access controls, and backup requirements.

The implemented repository workflow is local and not an automated quoting or production integration. Pricing, inventory, approval, monitoring, residency, and feedback components shown above are proposed architecture, not claims of implemented production functionality.
