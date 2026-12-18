# Ridgeline Quote Desk

## Repository

- Repository: https://github.com/saivardhan2703/Data_Engineering_Assessment.git
- Primary implementation: `src/`, `rfqs/`, `products.csv`, `customers.csv`, and `cross_reference.csv`
- Pipeline outputs: `outputs/`
- Evaluation outputs: `evaluation/results.json`
- This repository contains an assessment implementation, not an automatic quoting or production purchasing system.

## How to Run

Create or activate the existing virtual environment on Windows:

```powershell
python -m venv .venv
.\\.venv\\Scripts\\Activate.ps1
python -m pip install -r requirements.txt
```

Run extraction tests and matching tests:

```powershell
.\\.venv\\Scripts\\python.exe test_extraction.py
.\\.venv\\Scripts\\python.exe test_matching.py
```

Run the pipeline for all RFQs and optionally change the confidence threshold:

```powershell
.\\.venv\\Scripts\\python.exe -m src.pipeline
.\\.venv\\Scripts\\python.exe -m src.pipeline --confidence-threshold 0.80
```

The pipeline's initial implementation threshold remains **0.80**; this is separate from the threshold selected from the evaluation report.

Run evaluation against the three answer-keyed RFQs:

```powershell
.\\.venv\\Scripts\\python.exe -m src.evaluate
```

All repository paths are resolved relative to the repository root through module-level project-root paths.

## Approach

### Implemented extraction

`src/extract.py` dispatches text, PDF, Excel, and image inputs:

- Text RFQs use line-oriented parsing, customer-name resolution, quantity/unit patterns, forwarded-email correction handling, and source-line order preservation.
- PDF RFQs use PDFPlumber table extraction.
- Excel RFQs use OpenPyXL and header-row detection.
- The handwritten image RFQ is a permitted stub with `as_written="entire RFQ"`, null unknown values, `needs_review=true`, `flags=["stub"]`, and a manual-OCR reason. No OCR result is invented.

Missing or ambiguous quantities and units remain null or are flagged; known units are not inferred from parenthetical usage notes. Extraction flags are retained in later stages.

### Implemented matching

`src/match.py` uses:

1. Exact direct Ridgeline part numbers.
2. Exact competitor cross-reference mappings.
3. RapidFuzz description matching.

It handles ambiguous mappings and descriptions, discontinued products and replacements, missing references, low-confidence matches, and manual-review flags. The initial configurable description threshold is 0.80. The implementation does not invent part numbers or prices.

### Implemented pipeline and evaluation

`src/pipeline.py` combines extraction, matching, Pydantic validation, and per-file failure handling, and writes one JSON draft per supported RFQ. `src/evaluate.py` is isolated from extraction and matching and only compares three answer-keyed RFQs with corresponding generated drafts.

## Evaluation

The current measured values are read from `evaluation/results.json`.

### Metric definitions

- **Extraction accuracy:** mean fraction of evaluated checks passed across the three answer-keyed RFQs. The implemented evaluator checks customer ID, line count, and, by source line position, quantity and unit.
- **Match precision:** `true positives / (true positives + false positives)` for accepted predictions.
- **Match recall:** `true positives / (true positives + false negatives)` for expected matches.
- **Match coverage:** fraction of actual output lines that have a match accepted at the evaluated threshold.
- **Review coverage:** fraction of actual lines that are marked for review or do not have an accepted match at the evaluated threshold.
- **Missing lines:** expected matched lines not predicted/accepted.
- **Extra lines:** predictions made for expected unmatched lines.
- **Incorrect matches:** accepted predictions that differ from the expected part.

`expected_part_number`, where present, is the answer-key label used only for evaluation.

### Actual results

The independently generated report contains:

- Extraction accuracy: **0.87037**
- Selected threshold: **0.80**
- Precision: **0.90**
- Recall: **0.5625**
- Review coverage: **0.638889**
- Match coverage: **0.483333**

Threshold comparison:

| Threshold | Precision | Recall | Review coverage | Match coverage |
|---|---:|---:|---:|---:|
| 0.70 | 0.90 | 0.5625 | 0.638889 | 0.483333 |
| 0.80 | 0.90 | 0.5625 | 0.638889 | 0.483333 |
| 0.90 | 0.90 | 0.5625 | 0.638889 | 0.483333 |

The three threshold comparisons are identical in the measured data. In the observed predictions, no evaluated candidate confidence is between 0.70 and 0.90; accepted sets therefore do not change. Precision is prioritized, and 0.80 is retained as the selected initial/implementation threshold among tied precision/recall/coverage results. This tie should not be interpreted as evidence that thresholds are generally equivalent.

The evaluator's selected threshold **0.80** and `evaluation/results.json`'s selected threshold are consistent. The pipeline execution default remains the initial implementation threshold **0.80**.

The report records 9 true positives, 1 false positive, and 7 false negatives at each evaluated threshold, plus one incorrect match on Clearwater line 3. Missing and extra-line details are available in `evaluation/results.json`.

### Limitations

- The handwritten RFQ is not OCR-extracted.
- Extraction and matching are limited by available parsers, master-data coverage, and conservative ambiguity handling.
- The evaluation uses only the three answer-keyed RFQs.
- The 0.87037 extraction score and match figures are dataset-specific and should not be generalized.
- The current evaluator cannot prove global threshold behavior because the measured confidences do not span the threshold boundaries.
- The pipeline is not a substitute for human review, inventory/pricing verification, or quotation approval.
- No automatic quote sending or invented prices are implemented.

## Production

The following is proposed production architecture, not all of which is implemented locally.

```mermaid
flowchart LR
    A[RFQ ingestion\nemail/PDF/Excel/image] --> B[US-region object storage]
    B --> C[Format detection]
    C --> D[Extraction workers\ntext/PDF/OCR]
    D --> E[Pydantic validation]
    E --> F[Product matching]
    F --> G[Existing pricing system]
    F --> H[Existing inventory system]
    G --> I[Human approval]
    H --> I
    I --> J[Approved quote/ERP workflow]
    J --> K[Feedback collection]
    K --> L[Label/retrain/correction store]
    L --> F
    M[Monitoring and alerts] --> C
    M --> D
    M --> F
    M --> I
```

### Production failure handling

Per-document failures should create a review-required stub, retain the original document and parse error, avoid silent match acceptance, quarantine unsupported formats, and make retries idempotent. Extraction/matching failures should not flow into automatic pricing or sending.

### New document formats

Add format detectors and isolated adapters for e-mail attachments, scanned PDFs, additional spreadsheets, images, and EDI/API sources. Maintain format-specific tests and schemas; handwritten OCR should include confidence and manual-review gates.

### Monitoring and alerts

Monitor per-format success, extraction failures, schema failures, match coverage, confidence distributions, review queue age, downstream latency, and queue depth. Alert on spike/error thresholds, master-data freshness, OCR degradation, repeated parsing failures, and unexpected downstream/API failures.

### Cost and latency assumptions

As an illustrative estimate, assume 100 RFQs/day, 5 pages or equivalent per RFQ, US-region serverless/container execution, and mostly deterministic local parsing. Conservative planning assumptions:

- Text/Excel: roughly 1–5 seconds document processing.
- PDF: roughly 2–10 seconds.
- Image OCR: format/provider-dependent and potentially 5–30 seconds.
- Local deterministic processing could remain in a low tens of dollars per month for small volumes, but document OCR, managed storage, observability, and API egress can materially increase cost.

These are planning assumptions, not measured production costs or latency. Load tests and provider pricing should replace them.

### Human approval and feedback

Human reviewers should approve unknown quantities/specifications, low-confidence matches, ambiguous mappings, discontinued replacements, and final quotations. Corrections should be captured with reviewer, timestamp, source document, before/after values, and reason, then audited for retraining and regression tests.

### US data residency

Production should use US-region storage and processing where policy requires, document retention and deletion controls, encryption in transit/at rest, least-privilege access, audit logs, and vendor review for US-only processing obligations. Cross-region replication or support access should be disabled or explicitly approved.

### Next two weeks

1. Add reproducible extraction/matching test fixtures and broader thresholds/confidence distributions.
2. Improve low-confidence and ambiguous match handling with targeted description and specification features.
3. Add document-format adapters and handwritten OCR behind an explicit review gate.
4. Instrument structured logs, metrics, failure alerts, and review-queue aging.
5. Add human-correction storage and an evaluation pipeline that prevents answer-key leakage.
6. Conduct pricing/inventory integration and US-residency threat/reliability reviews.
