# Privacy, permissions and publication scope

This distribution was prepared as a new repository with a clean Git history. It preserves the VIDIS application, its technical documentation, variable catalogue, tests and dependencies while excluding materials that are not authorized for this public copy.

## Confirmed permissions

- Ceres confirmed publication of the source code, architecture, REDCap variable dictionary and aggregated experimental results.
- The project team holds the project exploitation rights. The four authors are credited equally: Lucas Andrea Martínez Calveiro, Martín Rodríguez Penedo, Santiago Pereira Olmeda and Carlos Rodríguez Pérez.
- The supplied `examples/clinical-demo/` documents were written from scratch and are authorized for publication.

These permissions do not extend to real clinical source documents, individual evidence, screenshots, historical video or uncleared presentation materials. The original demonstration video is known to show real anonymized IDIS documentation and is excluded. The presentation is also excluded because its redistribution was not cleared.

## Included

- Application code, frontend and backend.
- The REDCap variable catalogue and application configuration required to run VIDIS.
- Technical architecture, interface and contract specifications, and setup documentation.
- Existing automated tests and their small regression fixtures.
- Locked Python and frontend dependencies.
- The authorized fictitious clinical demonstration collection.
- Aggregate historical result summaries only.

## Excluded

- Real clinical documents and patient-level source material.
- Individual evaluation rows, evidence excerpts and detailed case reports.
- Historical screenshots, videos and presentations.
- Credentials, personal contact addresses, institutional secrets or sensitive runtime configuration.
- The original repository’s Git history and internal planning files.

The original video and presentation were not inspected as part of this package preparation; their omission is intentional. Detailed per-document evaluation reports were excluded rather than copied into the clean-history distribution. The original academic repository remains unchanged.

The four `onco_*` PDFs under `tests/fixtures/` are retained as regression inputs: their source commits identify the digital and scanned examples as synthetic, and the application guide describes the associated sample patient as synthetic. They are separate from the newly supplied `examples/clinical-demo/` collection.

## Runtime privacy

VIDIS is designed for local execution. The documented Ollama procedure disables cloud inference, but that is not an absolute privacy guarantee. Users must verify their endpoint, settings, OCR resources, and handling of input and exported files. VIDIS is not validated against live IANUS or institutional REDCap services.

## Licensing

The team’s exploitation rights and permission to publish do not by themselves select a public software license. No license was added. Third-party dependency and asset license notices should be reviewed before choosing a license for the repository.
