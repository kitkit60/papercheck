# Contributing

```bash
python3 -m venv .venv && . .venv/bin/activate
python -m pip install -e '.[dev]'
python -m ruff check .
python -m unittest discover -v
```

Add a regression test with every fix. Use local/mocked fixtures — no live API calls in tests. Do not alter existing tags/releases or use destructive Git commands. Report security issues per SECURITY.md.
