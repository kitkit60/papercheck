# PaperCheck — Real-World Validation

2026-11-29. No external network calls were made: DOI behaviour was validated with mocked provider responses and `--offline`.

- Fresh venv, installed `papercheck-0.1.1-py3-none-any.whl` from this tree.
- `papercheck --version` → `papercheck 0.1.1`.
- `lint tests/fixtures/clean/main.tex` → exit 0, `0 error(s), 0 warning(s)`.
- `lint tests/fixtures/paper/main.tex --format json` → exit 1, 2 errors / 2 warnings.
- `lint tests/fixtures/clean/main.tex --verify-doi --offline --cache-file ...` → exit 0 with `DOI_UNVERIFIED` (inconclusive, not fatal).
- 5000-entry BibTeX fixture parsed in the test suite without error.
- Locally verified Python 3.10.12 and 3.14.9. CI matrix covers 3.9, 3.10, 3.11, 3.12, 3.13; those versions were not available locally and are verified only by CI, not claimed as locally tested.
- No live CrossRef/OpenAlex integration was exercised. Provider behaviour was simulated with deterministic local fixtures and is labelled as such.
