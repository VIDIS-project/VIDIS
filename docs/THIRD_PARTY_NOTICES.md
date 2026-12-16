# Third-party software and asset notices

Project-authored software code is licensed under GNU AGPL-3.0-only. This inventory records visible direct tools and bundled assets, not every transitive dependency or a legal compatibility determination. Check the package metadata and license files of the exact locked versions before redistribution or deployment. The code license does not relicense separate data, dictionary, documentation or third-party assets whose permissions are stated elsewhere.

| Component | Role | License/notice to review |
|---|---|---|
| PyMuPDF / MuPDF | PDF handling; direct Python dependency | AGPL-3.0 or a commercial license. VIDIS is released under AGPL-3.0-only, so the AGPL option is available for this combination; a commercial PyMuPDF deployment must follow its separate terms. Consult the [official licensing page](https://pymupdf.io/licensing). |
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

The software license is not an omnibus license for all repository contents. The REDCap dictionary and the synthetic clinical collection are included under their documented publication permissions, not relicensed here; no broad reuse license for those materials is asserted. Historical aggregate results are retained under the separately granted publication permission. Inter remains under OFL-1.1. PaddleOCR, Tesseract, Ollama and downloaded models are optional tools/resources and are not bundled in this repository; their own notices and model terms apply.

No material incompatibility was identified in the reviewed direct dependencies and bundled font asset: permissively licensed software remains under its own terms, PyMuPDF offers an AGPL route, and the bundled Inter font keeps its OFL notice. This is a practical notice summary, not exhaustive legal advice or a transitive-dependency SBOM.
