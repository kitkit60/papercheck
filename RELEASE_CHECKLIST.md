# PaperCheck — Release Checklist

## Versioning

`v0.1.0` already exists (tag = current main at baseline, published 2026-11-28) and must not be overwritten. These are backward-compatible repairs plus new diagnostics, so the next version is **v0.1.1**.

| Gate | Status | Evidence |
|---|---|---|
| Clean baseline tree / no destructive Git operations | PASS | Phase Zero inventory |
| Implementation audit | PASS | ENGINEERING_AUDIT.md |
| 30 tests pass | PASS | `python -m unittest discover -v` |
| Lint / SAST / dependency audit | PASS | ruff 0, bandit 0 high, pip-audit clean |
| Mutation testing | PASS | 2/2 mutants killed |
| Clean install from built wheel | PASS | fresh venv, fixtures exercised |
| Simulated DOI verification, explicitly labelled | PASS | mocked provider + offline cache tests |
| Documentation set complete | PASS | audit, security, test, validation, README, CHANGELOG, CONTRIBUTING, SECURITY |
| CI green on release commit | PASS | run `46212426753`, all 5 matrix jobs success on `47849f5cc9af869098be0a77b0a52d8c35a26a1e` |
| Tag and Release v0.1.1 with artifacts/checksums | PASS | https://github.com/kitkit60/papercheck/releases/tag/v0.1.1 (wheel, sdist, SHA256SUMS) |
| Clean install from published artifact | PASS | fresh venv, downloaded wheel passed clean/fault fixtures and offline DOI check; checksums verified |

Status: **PRODUCTION READY** — all functional, security, packaging, CI and published-artifact gates pass. No unresolved critical or high-severity security issue.
