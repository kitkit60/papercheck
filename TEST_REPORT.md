# PaperCheck — Test Report

2026-11-29. Python 3.14.9, Linux 6.8.0-124-generic, audit venv with hypothesis 6.170.23 / ruff 0.17.6 / bandit 1.9.4 / pip-audit 2.10.1.

| Command | Result |
|---|---|
| `python -m unittest discover -v` (baseline) | 21 tests, OK |
| `python -m unittest discover -v` (final) | **30 tests, OK** in 1.7 s |
| `ruff check .` | 0 findings |
| `bandit -q -r papercheck.py` | 1 medium assessed false positive, 0 high |
| `pip-audit -r requirements-audit.txt` | No known vulnerabilities |
| `python -m build` | wheel + sdist built |
| Fresh venv wheel install | `papercheck 0.1.1`; clean fixture exit 0; fault fixture exit 1 with 2 errors/2 warnings; offline DOI reports `DOI_UNVERIFIED` |

Adversarial coverage: absolute include path, malformed/empty API payloads, real mismatches, duplicate keys, unterminated BibTeX entries, invalid timeouts/workers, Unicode paths and keys, CRLF, 5000-entry bibliography, existing-cache preservation, 40 Hypothesis fuzz examples over TeX/BibTeX-like text, 300 deterministic fuzz cases during investigation (0 crashes).

Mutation testing (scratch copies, repository untouched): disabling the non-empty-title check killed 2 tests; disabling malformed-entry diagnostics killed 1 test. 2/2 mutants killed.

Fixed: PC-1..PC-6 (see ENGINEERING_AUDIT.md). No unresolved functional defect.
