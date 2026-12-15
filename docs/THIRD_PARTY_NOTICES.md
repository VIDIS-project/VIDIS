# Third-party software and asset notices

VIDIS has no project-wide open-source license. This inventory records visible direct tools and bundled assets, not every transitive dependency or a legal compatibility determination. Check the package metadata and license files of the exact locked versions before redistribution or deployment.

| Component | Role | License/notice to review |
|---|---|---|
| PyMuPDF / MuPDF | PDF handling; direct Python dependency | AGPL-3.0 or a commercial license. This is a material condition for distributing or operating the application; consult the [official licensing page](https://pymupdf.io/licensing). |
| FastAPI, Pydantic, Uvicorn, keyring | Python backend | MIT, MIT, BSD-3-Clause and MIT respectively (verify exact package metadata). See the [FastAPI project](https://github.com/fastapi/fastapi). |
| python-multipart | Python request parsing | Apache-2.0. |
| React, Vite, Vitest, TypeScript, PDF.js | Frontend/runtime and build | MIT for React/Vite/Vitest; Apache-2.0 for TypeScript and PDF.js. Preserve upstream notices when redistributing copies/bundles. |
| Inter via `@fontsource/inter` | Bundled web font | SIL Open Font License 1.1. The production build includes font files; the package notice is retained at [`docs/assets/Inter-OFL-1.1.txt`](assets/Inter-OFL-1.1.txt). See [Fontsource's Inter details](https://fontsource.org/fonts/inter/about). |
| PaddleOCR | Optional OCR engine | Apache-2.0 upstream notice; optional installation and model weights have separate notices/terms. See [PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR). |
| Tesseract | Optional OCR engine | Apache-2.0 upstream notice; language data may have separate notices. See [Tesseract](https://github.com/tesseract-ocr/tesseract). |
| Ollama | Optional local inference service | MIT upstream project license; separately downloaded language models have their own terms. See [Ollama](https://github.com/ollama/ollama/blob/main/LICENSE). |
| uv, Bun | Development/install tools | Review the bundled tool versions' upstream notices; uv is dual Apache-2.0/MIT and Bun is MIT. See [uv license policy](https://github.com/astral-sh/uv/blob/main/docs/reference/policies/license.md). |
| pytest | Not used by this repository | Mentioned in the README technology comparison only; Python tests use `unittest`. No pytest dependency is declared. |

The Inter font's installed package includes a license file at `frontend/node_modules/@fontsource/inter/LICENSE`; the generated production bundle contains Inter WOFF/WOFF2 files. Generated build output is not committed. OCR engines and Ollama are not included as binaries in this repository. No third-party PDF or image research corpus is redistributed beyond the documented synthetic fixtures.

This list is a practical notice checklist, not exhaustive legal advice. In particular, the PyMuPDF licensing choice should be resolved for the intended distribution/deployment before selecting a license for VIDIS itself.
