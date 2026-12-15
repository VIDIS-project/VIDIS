# Historical experimental results

This page preserves aggregate values reported by the academic project. No experiments were repeated and no historical metrics were changed for this publication. Underlying row-level annotations, source excerpts and per-document result files are excluded.

| Work | Scope | Historical result | What it does not establish |
|---|---|---|---|
| Catalogue implementation | 77 entries, including 75 priority rows | 66 selectable fields: 64 priority and 2 auxiliary | Field availability is not extraction coverage or accuracy. |
| OCR baseline M1 | 11 pages from one patient; 41 text crops | Character error rate: 7.00% for PP-OCRv6 small; 16.12% for Tesseract | A small OCR comparison, not broad document or clinical validation. |
| Assisted extraction #94 | 11 documents, 3 fields; profile V2 without thinking | Precision 57.6%, recall 82.6%, F1 67.9% | Exploratory performance on a small sample; not generalizable validation. |
| Synthetic catalogue #164 | 25 PDFs, 10 variables; 43 of 250 document-variable pairs evaluable | Precision 55.6%, recall 100%, F1 71.4%; 13 of 20 hits had all required support | A limited synthetic annotation exercise, not clinical performance. |
| Visual model #95 | Same 11 documents as #94 | VLM F1 63.5%, compared with 67.9% for OCR + LLM | A small exploratory comparison, not a validated model selection result. |

The real-document evaluations used small samples and incomplete references, with known difficulties involving handwriting, dates and episode interpretation. They do not establish clinical validity, catalogue-wide performance, or a measured reduction in research workload. Individual suggestions require human review. Catalogue coverage, experimental model performance and clinical validation are separate concepts.

The original detailed reports and individual clinical evidence remain in the academic source repository and are not redistributed here. The project team and Ceres authorized publication of these aggregated results.
