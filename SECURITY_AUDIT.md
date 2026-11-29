# PaperCheck — Security Audit

2026-11-29. Scope: `papercheck.py`, packaging, workflow, fixtures.

## Automated checks

- Bandit: 1 medium (B310 `urlopen`), 0 high. Assessed as expected behaviour: URLs are fixed CrossRef/OpenAlex endpoints built from a DOI supplied by the operator; no `file:` scheme can reach `urlopen`.
- Ruff (`E4,E7,E9,F,W`, py39): 0 findings after removing four pre-existing unused locals/imports. No mass modernization.
- pip-audit: no known vulnerabilities (stdlib-only runtime; setuptools audited).
- Secret scan: no credentials or keys in tracked files or history. DOI cache stores titles/DOIs and timestamps only; no tokens.
- Workflow: `permissions: contents: read`; no untrusted interpolation in `run:`; actions/checkout@v4 and actions/setup-python@v5 are tag-pinned (low residual supply-chain risk).

## Threat model and controls

| Threat | Control | Evidence |
|---|---|---|
| Path traversal via `\input{...}` | Files outside root no longer crash; rendered with `safe_relative` | regression test; 300-case fuzz found no other crashes |
| Fabrication claim from failed lookup | `UNAVAILABLE` for network failure/empty metadata; `NOT_FOUND`/mismatch wording requires manual verification | unit + adversarial tests |
| Resource exhaustion | 2 MB response cap; timeout and worker validation; bounded cache file | source review, CLI tests |
| Unsafe deserialization / injection | JSON only; no pickle/eval/shell | source review |
| Cache poisoning | malformed cache entries never crash verification (thread exceptions converted to `UNAVAILABLE`) | probe E cases |

## Residual risks

- Low: a project may deliberately include files outside its root; the linter will read them. This is local, user-invoked behaviour, documented in ENGINEERING_AUDIT.md.
- Low: DOI provider indexes are incomplete; `DOI_NOT_FOUND` is advisory and its message says to verify manually. It is not a fabricated-citation accusation.
- No unresolved critical or high-severity security issue.
