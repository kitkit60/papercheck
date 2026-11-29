# PaperCheck — Engineering Audit

Baseline commit: `70883dbba858712d3ce5fdb1710883ed1e9eac0e`. Audit: 2026-11-29.

## Feature inventory

| Capability | Implementation | Verification | Classification |
|---|---|---|---|
| Comment-aware TeX scanning (incl. `verbatim`) | `strip_comments`, `scan_project.walk` | unit tests + fuzz property test | IMPLEMENTED_AND_VERIFIED |
| Recursive `\input`/`\include`, nested line numbers | `resolve_include`, `walk` | fixture tests; adversarial outside-root test | IMPLEMENTED_AND_VERIFIED (after fix) |
| BibTeX parsing with nested braces/quotes | `parse_bib`, `_matching_brace`, `_split_fields` | unit tests + 300-case fuzz + 5000-entry fixture | IMPLEMENTED_AND_VERIFIED |
| Duplicate labels, undefined refs, unreferenced fig/tab labels | `lint` | unit tests | IMPLEMENTED_AND_VERIFIED |
| Citation-key resolution, unused entries, duplicate keys | `lint` | unit tests + new duplicate-key test | IMPLEMENTED_AND_VERIFIED (after fix) |
| Figures/graphics checks | `scan_project`, `lint` | fixture tests | IMPLEMENTED_AND_VERIFIED |
| DOI verification with local cache, offline mode | `verify_one`, `verify_entries`, `_fetch_json` | mocked CrossRef/OpenAlex tests; clean-install offline run | IMPLEMENTED_AND_VERIFIED (after fix) |
| Malformed bibliography entry reporting | `parse_bib(..., diagnostics)` | regression test | IMPLEMENTED_AND_VERIFIED (added) |
| CLI exit codes 0/1/2, JSON/text, strict mode | `main`, `render` | CLI tests + wheel install | IMPLEMENTED_AND_VERIFIED |

## Confirmed defects and repairs

1. **PC-1 (high):** an `\input{}` path outside the project root crashed report rendering with an unhandled `ValueError` (`relative_to`), exit 1 instead of 2. Fixed with `safe_relative()` used in both rendering sites. The include is still scanned (no functionality removed). Regression: `test_include_outside_project_root_does_not_crash`.
2. **PC-2 (high):** a 200 response with a payload lacking a title (malformed/unexpected metadata) produced `TITLE_MISMATCH` with similarity 0, i.e. a false claim about the citation. `verify_one` now requires a non-empty remote title, tries the next provider, and returns `UNAVAILABLE` (inconclusive) if neither yields one. Regression: `test_empty_api_metadata_is_inconclusive_not_a_mismatch`; real mismatch still detected by `test_real_title_mismatch_is_still_detected`.
3. **PC-3 (medium):** duplicate BibTeX keys silently overwrote each other in verification results. Now an `error` diagnostic `DUPLICATE_BIB_KEY` is emitted with the first definition's location. Regression: `test_duplicate_bib_keys_are_reported`.
4. **PC-4 (medium):** malformed bibliography entries (unterminated/no fields) were silently skipped. Now a `warning` diagnostic `MALFORMED_BIB_ENTRY` is emitted. Regression: `test_malformed_bibliography_entry_is_reported`.
5. **PC-5 (low):** `--timeout` and `--workers` accepted invalid values. Now validated as finite-positive / >=1 with exit 2. Regression: `test_invalid_cli_numbers_are_runtime_errors`.
6. **PC-6 (low):** CI claimed Python 3.9+ support but only tested 3.11-3.13. Matrix extended to 3.9 (ubuntu-24.04) and 3.10.

## Limitations

Not a TeX expansion engine: macros that generate commands are invisible. DOI title matching is heuristic; a mismatch is a prompt to check, never proof of fabrication. External metadata lookups are advisory and are never represented as proof when inconclusive. External includes are scanned but not restricted to the project root; review untrusted LaTeX accordingly.
