# Local publication verification

Run against the independent clean-history distribution. No industrial or clinical models were executed, no benchmarks were rerun, and no content was sent to external inference services.

## Completed

- Added the verbatim GNU AGPL version 3 license text and identified project-authored software code as `AGPL-3.0-only` in `pyproject.toml`, `frontend/package.json`, README files and `NOTICE`. The REDCap dictionary, datasets/results, fictional examples and third-party assets are explicitly kept under their separate permissions/notices.
- Reviewed declared direct dependencies and bundled Inter notice for material conflicts. PyMuPDF offers AGPL-3.0 or a commercial route; the selected AGPL-3.0-only project license can use its AGPL route. The bundled Inter font remains under OFL-1.1. No material incompatibility was found in the reviewed direct dependencies; this was not a full transitive SBOM/legal opinion.
- Confirmed quick-demo fields **Código OpenLis (2)**, **Sexo (39)** and **Edad diagnóstico (308)** against the included diagnostic configuration and fictional example reference sheet.
- Restored only `demo/ocr_benchmark/fixtures.py` and `demo/ocr_benchmark/sintetico.json`, both synthetic inputs required by the retained OCR unit tests. Excluded OCR benchmark source corpora and real-document annotations remain absent.
- Removed dependencies on excluded historical benchmark Markdown from two tests by replacing their inputs with minimal synthetic manifests; the validation and selection behavior remains covered.
- Frontend lockfile installation completed with Bun. `bun run typecheck` passed. Production build and independent demo build passed (`vite v8.4.1`; 2,250 and 2,256 modules respectively).
- Python suite `tests.test_cu04_benchmark_web_94`: 18 tests passed. OCR suite `tests.test_ocr_benchmark`: 29 passed and 1 skipped because Tesseract is unavailable. The additional two changed manifest tests passed in the combined run as well.
- Reviewed the included PDFs' metadata fields and checked for author/contact/institution markers. The fictional demo PDFs contain ordinary author/creator metadata fields; no personal email or institutional marker was detected. The regression PDFs contain only format metadata.
- Checked all seven included `agregado.json` files for case-level keys, evidence excerpts, patient identifiers and quotes; none were found. `experiments/extraccion_clinica_poc/casos.py` describes and constructs fictional S1–S12 scenarios with placeholder entities, not source records.
- Scanned public text/config files for credentials, contact addresses and institutional configuration. The pattern scan found expected keyring/credential handling and a test placeholder, not a live secret; no email address was found. This is a heuristic check, not a proof of absence.
- Confirmed no historical video or image assets are included. The only PDFs are the fictional demonstration and synthetic regression inputs.
- Generated the two SVG charts with `scripts/generate_results_charts.py` from the already authorized historical aggregate metrics only.
- The chart script also exports 3× PNGs (3000 × 990) from those editable SVGs using the project's locked PyMuPDF dependency. Both PNGs were inspected at full resolution; colors, labels, bars and footnotes are sharp, complete and free of the SVG viewer artifacts reported.
- The deterministic collection demo starts with a local synthetic test double, but the sandbox denied binding to loopback; a browser HTTP smoke check could not complete here.

## Pending / environment limitations

- Both frontend builds and type-check pass. The Vitest runner did not complete under the installed Bun runtime: its worker pool raises a Bun/Vitest stream error, and the forks pool stalls in this sandbox. Node.js is absent. Tests were retained; this runtime issue was not hidden by deleting or skipping tests.
- Mermaid CLI/browser rendering could not be run in the restricted environment. Validate the equivalent standalone source `docs/architecture.mmd` from a machine with Node.js using:

  ```bash
  npx --yes @mermaid-js/mermaid-cli -i docs/architecture.mmd -o /tmp/vidis-architecture.svg
  ```

  A successful exit and generated SVG validate the diagram syntax; inspect the SVG in both light and dark backgrounds before publication.
- No full Python discovery run is claimed. The two focused Python suites above passed; a prior full-suite attempt did not finish in this low-resource environment.

## Original repository status

The original checkout was only read and fetched to refresh local remote-tracking refs. It remains at its pre-existing dirty working state; no original files or remote references were changed. The ZIP and untracked data directory in that checkout were not opened. See [the separate history and GitHub discussion audit](ORIGINAL_REPOSITORY_AUDIT.md).
