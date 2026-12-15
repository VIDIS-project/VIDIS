# Privacy, permissions and publication scope

This distribution was prepared as a new repository with a clean Git history. It preserves the VIDIS application, its technical documentation, variable catalogue, tests and dependencies while excluding materials that are not authorized for this public copy. The team is considering whether to publish the original repository to preserve its collaborative history; the local audit and recommendation are in [Original repository audit](ORIGINAL_REPOSITORY_AUDIT.md).

## Confirmed permissions

- Ceres confirmed publication of the source code, architecture, REDCap variable dictionary and aggregated experimental results.
- The project team holds the project exploitation rights. The four authors are credited equally: Lucas Andrea Martínez Calveiro, Martín Rodríguez Penedo, Santiago Pereira Olmeda and Carlos Rodríguez Pérez.
- The supplied `examples/clinical-demo/` documents were written from scratch and are authorized for publication.
- All four authors are represented equally; links are included only for profiles identifiable from the original repository/team accounts.

These permissions do not extend to real clinical source documents, individual evidence, screenshots, historical video or uncleared presentation materials. The original demonstration video is known to show real anonymized IDIS documentation and is excluded. The presentation is also excluded because its redistribution was not cleared.

## Included

- Application code, frontend and backend.
- The REDCap variable catalogue and application configuration required to run VIDIS.
- Technical architecture, interface and contract specifications, and setup documentation.
- Existing automated tests and their small regression fixtures.
- The synthetic HTTP revision contract fixture under `docs/fixtures/revision-http-examples.json`, required by the frontend revision-contract tests and containing fictional example data.
- Locked Python and frontend dependencies.
- The authorized fictitious clinical demonstration collection.
- Aggregate historical result summaries only.

## Excluded

- Real clinical documents and patient-level source material.
- Individual evaluation rows, evidence excerpts and detailed case reports.
- Historical screenshots, videos and presentations.
- Credentials, personal contact addresses, institutional secrets or sensitive runtime configuration.
- The original repository’s Git history and internal planning files.

The original video and presentation are excluded. The video is known to show anonymized real IDIS records; the presentation has no specific redistribution clearance. Detailed per-document evaluation reports and seven per-case result JSON files were excluded rather than copied into this clean-history distribution. A separate local audit of original Git history and GitHub discussions found additional individual evidence in historical Markdown and JSON; see the [audit](ORIGINAL_REPOSITORY_AUDIT.md). The original academic repository was not modified; local remote-tracking refs were refreshed for the audit.

The four `onco_*` PDFs under `tests/fixtures/`, one contradiction PDF in the frontend and the three supplied `examples/clinical-demo/` PDFs are retained as fictional regression/demo inputs. Their documentation and metadata were reviewed for real names, clinical identifiers and author metadata. They are separate fixtures from the original clinical materials.

## Runtime privacy

VIDIS is designed for local execution. The documented Ollama procedure disables cloud inference, but that is not an absolute privacy guarantee. Users must verify their endpoint, settings, OCR resources, and handling of input and exported files. VIDIS is not validated against live IANUS or institutional REDCap services.

## Licensing

The team’s exploitation rights and permission to publish do not by themselves select a public software license. No license was added. The production frontend bundles the Inter font files, distributed under SIL Open Font License 1.1; retain the font notice. PyMuPDF is available under AGPL or a commercial license, so review that dependency's terms for the intended distribution and use. Other dependency notices remain in their package metadata and locks; see [third-party notices](THIRD_PARTY_NOTICES.md). The local results and limitations are recorded in the [verification report](VERIFICATION_REPORT.md). This is an attribution summary, not legal advice or a blanket license for VIDIS.
