# papercheck

Pre-submission LaTeX & BibTeX linter that flags broken cross-references, unresolved citations, unreferenced figures and malformed bibliography entries. DOI checks are advisory and require manual confirmation.

Runs in under 10 seconds to set up: `pipx install .` or `python3 papercheck.py`. No TeX Live, no compiler, no config file. It parses your `.tex` tree directly and reports `file:line` diagnostics a panicked grad student can act on immediately.

## What it finds

- Undefined `\ref` / `\cref` / `\autoref` keys, duplicate `\label`s, and `fig:` / `tab:` labels nobody references
- Undefined `\cite` keys against every loaded `.bib` file, duplicate keys, malformed entries, plus bibliography entries never cited
- Missing `\input{}` / `\include{}` targets and missing `\bibliography{}` files across nested folders
- Missing `\includegraphics` files and orphaned image files
- Commented-out traps are ignored: `% \cite{ghost}` and `\begin{verbatim}` blocks never produce findings
- Optional DOI verification against free CrossRef / OpenAlex APIs with a local disk cache

## Install

```bash
pipx install .                       # isolated CLI
uvx --from . papercheck --help       # no install (also works from a Git URL)
python3 -m pip install .
python3 papercheck.py --help         # single-script mode
```

Python 3.9+, standard library only.

## Usage

```bash
papercheck lint main.tex
papercheck lint main.tex --format json
papercheck lint main.tex --strict          # warnings also fail CI
papercheck lint main.tex --verify-doi
papercheck lint main.tex --verify-doi --offline   # cached results only, zero network
papercheck lint main.tex --verify-doi --cache-file ./papercheck-cache.json
```

Real output from the intentional-fault fixture:

```text
papercheck: tests/fixtures/paper — 2 error(s), 2 warning(s)
  main.tex:8: error: UNDEFINED_CITE: citation 'undefined9999' is not in any loaded .bib file
  main.tex:9: error: UNDEFINED_REF: reference 'fig:nonexistent' has no matching \label
  refs.bib:22: warning: UNUSED_BIB_ENTRY: @misc {orphan2021} is never cited
  sections/methods.tex:8: warning: UNREFERENCED_LABEL: label 'tab:orphan' is never referenced
```

And the clean project:

```text
papercheck: tests/fixtures/clean — 0 error(s), 0 warning(s)
  No issues found.
```

Paths and line numbers come from the nested file where the command actually appears, not from `main.tex`.

## DOI verification — honest classifications

`--verify-doi` queries CrossRef first, then OpenAlex, for each DOI, with bounded workers across entries and a 5-second timeout. Results are cached for 7 days in `~/.cache/papercheck/doi-cache.json`.

| Result | Severity | Meaning |
|---|---|---|
| `VERIFIED` | — | DOI resolved and title similarity ≥ 0.62 |
| `DOI_TITLE_MISMATCH` | error | DOI resolves to a different title — check the reference manually; not proof of fabrication |
| `DOI_NOT_FOUND` | error | Both APIs return 404 — verify manually |
| `DOI_INVALID` | error | DOI does not match `10.NNNN/...` |
| `DOI_UNVERIFIED` | warning | Network unavailable or `--offline` without a cache entry — inconclusive, never called fake |
| `DOI_MISSING` | warning | Entry has no DOI to check |

Title comparison is a heuristic similarity score, not proof of authorship. A mismatch is a strong prompt to check the reference, not an accusation.

## Exit codes for CI

| Code | Meaning |
|---|---|
| `0` | No errors (warnings allowed unless `--strict`) |
| `1` | At least one error, or warnings with `--strict` |
| `2` | Runtime error (missing file, unreadable input) |

```yaml
- name: Check paper before submission
  run: python -m pip install . && papercheck lint main.tex
```

## For labs and PIs

Individuals run the CLI free. A shared bibliography dashboard, collaborative hygiene rules and Overleaf Git sync are the hosted layer — not implemented here. This repository stays local, deterministic and dependency-free.

## Limitations

- Parses common LaTeX/BibTeX syntax, not a full TeX expansion engine; macros that generate `\cite`/`\label` are invisible.
- Citation checks only cover `.bib` files reached through `\bibliography{}`.
- Title-based DOI matching can produce false mismatches for abbreviated or non-English titles; use `--offline` plus curated cache entries if that matters.
- The two DOI APIs are free but rate-limited; repeated large runs should reuse the cache.
- `fig:` / `tab:` label checks are warnings by default, so an unreferenced figure does not fail CI unless `--strict`.

## Tests

```bash
python3 -m pip install -e '.[dev]'
python3 -m unittest discover -v   # 30 tests: parsing, refs, DOI classifications,
                                  # adversarial inputs, property-based fuzzing, CLI exit codes
python3 -m ruff check .
```

## Project documentation

- [Engineering audit](ENGINEERING_AUDIT.md), [Security audit](SECURITY_AUDIT.md), [Test report](TEST_REPORT.md), [Real-world validation](REAL_WORLD_VALIDATION.md)
- [Changelog](CHANGELOG.md), [Release checklist](RELEASE_CHECKLIST.md), [Contributing](CONTRIBUTING.md), [Security policy](SECURITY.md)

## License

MIT — see [LICENSE](LICENSE).
