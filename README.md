# VIDIS — Clinical information extraction for research

![Python](https://img.shields.io/badge/Python-3776AB?style=for-the-badge&logo=python&logoColor=white) ![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=for-the-badge&logo=fastapi&logoColor=white) ![Pydantic](https://img.shields.io/badge/Pydantic-E92063?style=for-the-badge&logo=pydantic&logoColor=white) ![PaddleOCR](https://img.shields.io/badge/PaddleOCR-2B67D1?style=for-the-badge) ![Ollama](https://img.shields.io/badge/Ollama-111111?style=for-the-badge&logo=ollama&logoColor=white)<br>
![React](https://img.shields.io/badge/React-149ECA?style=for-the-badge&logo=react&logoColor=white) ![TypeScript](https://img.shields.io/badge/TypeScript-3178C6?style=for-the-badge&logo=typescript&logoColor=white) ![Bun](https://img.shields.io/badge/Bun-8C6A43?style=for-the-badge&logo=bun&logoColor=white) ![REDCap](https://img.shields.io/badge/REDCap-7D2D40?style=for-the-badge) ![AGPL-3.0](https://img.shields.io/badge/License-AGPL--3.0-A42E2B?style=for-the-badge)

[Español](README.es.md) · English

VIDIS (CU-04) helps researchers turn clinical documents into structured study data. The local application ingests PDFs and notes for one declared patient, proposes values with source evidence, maps candidates to a REDCap variable catalogue, and supports human review before local CSV export.

**Academic project · BSc in Artificial Intelligence, University of Santiago de Compostela · IDIS-FPGMX use case.** VIDIS is a research prototype, not a clinically validated product or institutional deployment.

## Video demos

Both recordings use the fictional clinical demonstration collection.

### Demo 1 — Clinical document extraction and evidence review (2:42)

<p align="center">
  <a href="docs/assets/vidis-demo-1.mp4?raw=true"><img src="docs/assets/vidis-demo-1.jpg" alt="VIDIS extraction and review of a fictional discharge report" width="720"></a><br>
  <a href="docs/assets/vidis-demo-1.mp4?raw=true">▶ Watch / download demo 1 (MP4)</a>
</p>

### Demo 2 — Oncology variable review and correction (3:28)

<p align="center">
  <a href="docs/assets/vidis-demo-2.mp4?raw=true"><img src="docs/assets/vidis-demo-2.jpg" alt="VIDIS review of extracted values from a fictional oncology follow-up" width="720"></a><br>
  <a href="docs/assets/vidis-demo-2.mp4?raw=true">▶ Watch / download demo 2 (MP4)</a>
</p>

## Capabilities

- Digital, scanned and hybrid PDF ingestion, plus pasted notes.
- OCR and assisted structured extraction with local Ollama or deterministic rules.
- Mapping and validation against the included REDCap variable catalogue.
- Source evidence with document, page and text location.
- Integrated PDF viewer and review workflow: accept, correct, reject or leave pending.
- Local CSV export of reviewed research data.
- Existing Python backend, React/TypeScript frontend, tests and locked dependencies.

## Technology

| Technology | Use in this repository |
|---|---|
| Python, FastAPI, Pydantic | Backend, local API and validated contracts. |
| PyMuPDF | Digital PDF text and document handling. |
| PaddleOCR, Tesseract | Optional local OCR paths; OCR engines and weights must be installed separately. |
| Ollama | Optional local LLM over the local HTTP endpoint; no cloud inference is required by the app. |
| React, TypeScript, Vite | Browser application and production build. |
| Bun | Locked frontend dependency installation and scripts. |
| uv | Locked Python environment and dependencies. |
| Vitest, unittest | Frontend tests use Vitest; Python tests use `unittest`. |

## Architecture

```mermaid
flowchart TB
    DOC["DOC-001<br/>Document ingestion<br/>PDF · notes · OCR"]
    CLI["CLI-001<br/>Clinical extraction<br/>Candidates · coverage · evidence"]
    RCP["RCP-001<br/>REDCap preparation<br/>Map + validate"]
    REV["REV-001<br/>Human review<br/>Required · check source"]
    CSV["Local CSV export<br/>Reviewed values"]
    INC["INC-001<br/>Institutional REDCap<br/>Not validated"]

    DOC -->|"Document contract"| CLI
    CLI -->|"Clinical contract"| RCP
    RCP -->|"Preparation contract"| REV
    REV -->|"Reviewed values"| CSV
    REV -.->|"Optional route · not validated"| INC
```

DOC supplies source blocks and provenance under the [document contract](src/cu04/contracts/documental.py). CLI returns candidate values, search coverage and evidence references under the [clinical contract](src/cu04/contracts/clinico.py); it does not make the final study decision. RCP maps candidates using the selected catalogue and preserves the evidence chain under the [preparation contract](src/cu04/contracts/preparacion.py). A reviewer inspects the original and accepts, corrects, rejects or leaves each proposal pending. Only after review can the user export a local CSV or proceed to the optional INC path. The INC module exists, but live institutional integration has not been validated. See [architecture and contracts](ARCHITECTURE.md#trazabilidad-y-acceso-a-evidencias).

See the [architecture and contracts](ARCHITECTURE.md) and [technical documentation index](docs/README.md).

## Run VIDIS locally

Requirements: `just`, `uv`, Python 3.13+, Bun and Node.js 24. Install the pinned application dependencies:

```bash
just setup
```

For local LLM inference, start Ollama with cloud inference disabled. Use separate terminals:

```bash
# Terminal 1
OLLAMA_NO_CLOUD=1 OLLAMA_HOST=127.0.0.1:11434 OLLAMA_NUM_PARALLEL=1 ollama serve
```

```bash
# Terminal 2, from the repository root
curl -fsS http://127.0.0.1:11434/api/status  # cloud.disabled should be true
ollama pull qwen2.5:1.5b                    # first download requires network
CU04_OLLAMA_TIMEOUT=240 just web-lotes
```

Open `http://127.0.0.1:8000`, select the local Ollama model in Settings and save. For a quick tour, upload [`01_informe_alta_ficticio.pdf`](examples/clinical-demo/01_informe_alta_ficticio.pdf) and paste [`03_nota_ficticia.txt`](examples/clinical-demo/03_nota_ficticia.txt). Declare one patient, select two or three available fields, run extraction, inspect the evidence in the original, review the proposals and export the reviewed CSV. The model may abstain. See the [complete hybrid MVP guide](frontend/README.md#demostración-del-mvp-híbrido).

For a quick check, choose **Código OpenLis (2)**, **Sexo (39)** and **Edad diagnóstico (308)**. These fields are present in the included diagnostic configuration and have reference values in the fictional collection README. Upload [`01_informe_alta_ficticio.pdf`](examples/clinical-demo/01_informe_alta_ficticio.pdf) and paste [`03_nota_ficticia.txt`](examples/clinical-demo/03_nota_ficticia.txt). These values are manual references, not model outputs or an evaluation set. For the OCR route, also upload [`02_seguimiento_oncologia_escaneado_ficticio.pdf`](examples/clinical-demo/02_seguimiento_oncologia_escaneado_ficticio.pdf). It is a raster scan without a text layer and requires OCR resources installed locally.

`just demo-coleccion` is a deterministic simulation using a test double; it does not provide a real LLM response. Run `just check` for the project’s existing checks.

## Experimental comparisons

The charts visualize the same historical aggregate results shown below; they do not represent new experiments. The OCR comparison uses 11 pages from one patient and 41 text crops. The extraction comparison uses the same 11 documents and 3 fields; its references are incomplete. These small samples do not establish clinical validity or broad performance.

![Historical character error rate comparison: Tesseract and PP-OCRv6 small](docs/assets/ocr-cer-comparison.svg)

![Historical extraction F1 comparison: OCR plus LLM and VLM](docs/assets/model-f1-comparison.svg)

## Historical experiments

These historical small-sample results are exploratory and do not establish clinical validity. Catalogue coverage, extraction performance and clinical validation are different measures.

| Work | Historical aggregate result |
|---|---|
| Catalogue implementation | 66 selectable fields among 77 entries: 64 of 75 priority rows plus two auxiliary fields. |
| OCR baseline M1 | 11 pages from one patient; CER on 41 text crops: 7.00% PP-OCRv6 small and 16.12% Tesseract. |
| Assisted extraction #94 | 11 documents, 3 fields: precision 57.6%, recall 82.6%, F1 67.9%. |
| Synthetic catalogue #164 | 25 PDFs, 10 variables, 43 of 250 pairs evaluable: precision 55.6%, recall 100%, F1 71.4%. |
| Visual model #95 | Same 11 documents as #94: VLM F1 63.5% vs OCR + LLM F1 67.9%. |

The evaluations had small samples, incomplete references and difficulties with handwriting, dates and episodes. The synthetic catalogue results included 13 hits with complete required support out of 20. These figures do not demonstrate generalization to the catalogue or a measured reduction in research workload. Each candidate requires human review. See the [aggregate results summary](docs/RESULTS_SUMMARY.md); row-level reports and individual evidence are intentionally excluded.

## Examples, privacy and publication

The `examples/clinical-demo/` collection was written from scratch and authorized for publication. The app is designed to run locally; the documented Ollama workflow disables cloud inference, but this is not an absolute privacy guarantee. Operators should verify their local endpoint, settings, OCR resources, and handling of input and exported files. VIDIS is not connected to IANUS or a live institutional REDCap instance.

Publication of the source code, architecture, REDCap variable dictionary and aggregated experimental results has been confirmed by Ceres. The team holds the project exploitation rights. Real clinical source documents, individual evidence, historical screenshots, historical video and the uncleared presentation are excluded. The [privacy and publication report](docs/PORTFOLIO_PRIVACY.md) and [file inventory](docs/PUBLICATION_INVENTORY.md) describe this clean-history distribution, prepared from the [original academic repository](https://github.com/lucasmtnz23/cu04-extraccion-clinica).

## License and data rights

Project-authored software code is licensed under **GNU AGPL-3.0-only**; see [`LICENSE`](LICENSE). This code license does not relicense third-party software or assets, the REDCap dictionary, experimental datasets/results, or the fictional clinical examples. Their notices and publication permissions remain separate; see [third-party notices](docs/THIRD_PARTY_NOTICES.md) and the [privacy report](docs/PORTFOLIO_PRIVACY.md).

## Team

**[Lucas Andrea Martínez Calveiro](https://github.com/lucasmtnz23) · [Martín Rodríguez Penedo](https://github.com/marrtinpenedo) · [Santiago Pereira Olmeda](https://github.com/santipereeira) · [Carlos Rodríguez Pérez](https://github.com/carlosrodriguezperez)** — project authors, with equal attribution.

Academic project developed for the BSc in Artificial Intelligence at USC in the context of an IDIS-FPGMX use case. This attribution does not imply employment by IDIS or clinical validation of the application.
