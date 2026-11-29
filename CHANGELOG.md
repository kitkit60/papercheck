# Changelog

## 0.1.1 — 2026-11-29

### Fixed
- External `\input{}` paths no longer crash report rendering with an unhandled exception.
- Empty/malformed DOI provider metadata is now inconclusive (`UNAVAILABLE`), not a title mismatch.
- Duplicate BibTeX keys are reported with the first definition's location.
- Unterminated or fieldless bibliography entries are reported as warnings.
- `--timeout` and `--workers` are validated.
- CI now covers the declared Python 3.9+ range.

### Added
- 9 adversarial/property-based regression tests (30 total); two mutations killed.
- Audit, security, test, validation and release documentation.

## 0.1.0 — 2026-11-28

- Initial release: comment-aware LaTeX/BibTeX linter with optional cached DOI verification.
