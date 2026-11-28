"""Tests for papercheck: comment-aware parsing, multi-file refs, DOI verification."""

import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import papercheck as pc

PAPER = Path(__file__).parent / "fixtures" / "paper" / "main.tex"
CLEAN = Path(__file__).parent / "fixtures" / "clean" / "main.tex"
SCRIPT = str(Path(pc.__file__).resolve())


class FakeJSONResponse:
    def __init__(self, payload):
        self.payload = payload

    def read(self, size=-1):
        return json.dumps(self.payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def crossref(title):
    return {"message": {"title": [title]}}


def http_404(request, timeout=None):
    raise urllib.error.HTTPError(request.full_url, 404, "Not Found", {}, None)


class ParsingTests(unittest.TestCase):
    def test_comments_and_escaped_percent(self):
        text = "% \\input{ghost}\n\\label{fig:real} 50\\% done\n"
        cleaned = pc.strip_comments(text)
        self.assertNotIn("ghost", cleaned)
        self.assertIn("\\label{fig:real}", cleaned)
        self.assertIn("50\\%", cleaned)

    def test_verbatim_body_is_ignored(self):
        text = "\\begin{verbatim}\n\\cite{ghost}\n\\end{verbatim}\n\\cite{real}\n"
        cleaned = pc.strip_comments(text)
        self.assertNotIn("ghost", cleaned)
        self.assertIn("\\cite{real}", cleaned)

    def test_recursive_includes_and_bibliography(self):
        project = pc.scan_project(PAPER)
        names = [path.name for path in project.tex_files]
        self.assertEqual(names, ["main.tex", "intro.tex", "methods.tex"])
        self.assertEqual([path.name for path in project.bib_files], ["refs.bib"])
        self.assertFalse(any(d.code == "MISSING_INCLUDE" for d in project.diagnostics))
        self.assertFalse(any("ghost" in d.message for d in project.diagnostics))

    def test_bib_fields_and_line_numbers(self):
        bib = Path(PAPER).parent / "refs.bib"
        entries = pc.parse_bib(bib, Path(PAPER).parent)
        keys = {entry.key: entry for entry in entries}
        self.assertEqual(keys["real2024"].fields["doi"], "10.1000/real2024")
        self.assertEqual(keys["real2024"].fields["author"], "Doe, Jane and Roe, John")
        self.assertEqual(keys["fake2024"].line, 8)
        self.assertTrue(all(entry.line > 0 for entry in entries))

    def test_line_numbers_are_from_the_correct_nested_file(self):
        report = pc.lint(pc.scan_project(PAPER))
        diagnostics = report["diagnostics"]
        undefined = [item for item in diagnostics if item["code"] == "UNDEFINED_CITE"]
        self.assertEqual(len(undefined), 1)
        self.assertEqual(undefined[0]["file"], "main.tex")
        self.assertEqual(undefined[0]["line"], 8)
        orphan = [item for item in diagnostics if item["code"] == "UNREFERENCED_LABEL"]
        self.assertEqual(orphan[0]["file"], "sections/methods.tex")

    def test_real_missing_include_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "main.tex").write_text("\\input{ghost}\n", encoding="utf-8")
            diagnostics = pc.scan_project(root / "main.tex").diagnostics
            self.assertEqual(diagnostics[0].code, "MISSING_INCLUDE")
            self.assertEqual(diagnostics[0].line, 1)

    def test_duplicate_label_is_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "main.tex"
            path.write_text("\\label{fig:a}\n\\label{fig:a}\n", encoding="utf-8")
            report = pc.lint(pc.scan_project(path))
            codes = [d["code"] for d in report["diagnostics"]]
            self.assertEqual(codes.count("DUPLICATE_LABEL"), 2)

    def test_clean_project_has_no_findings(self):
        report = pc.lint(pc.scan_project(CLEAN))
        self.assertEqual(report["errors"], 0)
        self.assertEqual(report["warnings"], 0)
        self.assertEqual(report["diagnostics"], [])

    def test_paper_fixture_reports_expected_codes(self):
        report = pc.lint(pc.scan_project(PAPER))
        codes = {item["code"] for item in report["diagnostics"]}
        self.assertIn("UNDEFINED_REF", codes)
        self.assertIn("UNDEFINED_CITE", codes)
        self.assertIn("UNREFERENCED_LABEL", codes)
        self.assertIn("UNUSED_BIB_ENTRY", codes)
        self.assertNotIn("MISSING_GRAPHIC", codes)


class DoiTests(unittest.TestCase):
    def entry(self, doi="10.1000/real2024", title="A Real Paper on Graphs"):
        return pc.BibEntry("k1", "article", {"title": title, "doi": doi}, "refs.bib", 1)

    def test_matching_crossref_title_is_verified(self):
        with patch.object(pc.urllib.request, "urlopen",
                          return_value=FakeJSONResponse(crossref("A Real Paper on Graphs"))):
            status, detail = pc.verify_one(self.entry(), {}, False, 1)
        self.assertEqual(status, "VERIFIED")
        self.assertGreaterEqual(detail["similarity"], pc.TITLE_MATCH_THRESHOLD)

    def test_different_title_is_mismatch(self):
        with patch.object(pc.urllib.request, "urlopen",
                          return_value=FakeJSONResponse(crossref("A Totally Different Study"))):
            status, _ = pc.verify_one(self.entry(), {}, False, 1)
        self.assertEqual(status, "TITLE_MISMATCH")

    def test_both_apis_404_is_not_found(self):
        with patch.object(pc.urllib.request, "urlopen", side_effect=http_404):
            status, _ = pc.verify_one(self.entry(doi="10.99999/ghost.2024"), {}, False, 1)
        self.assertEqual(status, "NOT_FOUND")

    def test_network_failure_is_unavailable_not_not_found(self):
        def broken(request, timeout=None):
            raise urllib.error.URLError("offline")
        with patch.object(pc.urllib.request, "urlopen", side_effect=broken):
            status, detail = pc.verify_one(self.entry(), {}, False, 1)
        self.assertEqual(status, "UNAVAILABLE")
        self.assertIn("URLError", detail["reason"])

    def test_offline_uses_cache(self):
        cache = {"10.1000/real2024": {"status": "VERIFIED", "checked_at": time.time()}}
        with patch.object(pc.urllib.request, "urlopen", side_effect=AssertionError("network")):
            status, detail = pc.verify_one(self.entry(), cache, True, 1)
        self.assertEqual(status, "VERIFIED")
        self.assertTrue(detail["cached"])

    def test_offline_without_cache_is_inconclusive(self):
        status, detail = pc.verify_one(self.entry(), {}, True, 1)
        self.assertEqual(status, "UNAVAILABLE")
        self.assertIn("offline", detail["reason"])

    def test_invalid_and_missing_doi(self):
        self.assertEqual(pc.verify_one(self.entry(doi="not-a-doi"), {}, True, 1)[0], "INVALID_DOI")
        self.assertEqual(pc.verify_one(self.entry(doi=""), {}, True, 1)[0], "NO_DOI")

    def test_verify_entries_writes_cache_and_emits_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache_file = Path(tmp) / "cache.json"
            with patch.object(pc.urllib.request, "urlopen", side_effect=http_404):
                diagnostics, results = pc.verify_entries([self.entry(doi="10.99999/ghost.2024")],
                                                         cache_file, False, 1)
            self.assertEqual(diagnostics[0].code, "DOI_NOT_FOUND")
            self.assertEqual(diagnostics[0].severity, "error")
            self.assertIn("10.99999/ghost.2024", json.loads(cache_file.read_text()))


class CliTests(unittest.TestCase):
    def run_cli(self, args):
        return subprocess.run([sys.executable, SCRIPT] + args, capture_output=True,
                              text=True, timeout=60)

    def test_clean_and_broken_exit_codes(self):
        clean = self.run_cli(["lint", str(CLEAN)])
        self.assertEqual(clean.returncode, 0, clean.stderr)
        self.assertIn("No issues found", clean.stdout)
        broken = self.run_cli(["lint", str(PAPER)])
        self.assertEqual(broken.returncode, 1, broken.stderr)
        self.assertIn("main.tex:8: error: UNDEFINED_CITE", broken.stdout)
        self.assertIn("sections/methods.tex", broken.stdout)

    def test_json_output_and_runtime_error(self):
        run = self.run_cli(["lint", str(PAPER), "--format", "json"])
        self.assertEqual(run.returncode, 1, run.stderr)
        payload = json.loads(run.stdout)
        self.assertGreater(payload["errors"], 0)
        self.assertEqual(payload["version"], "0.1.0")
        missing = self.run_cli(["lint", "/no/such/paper.tex"])
        self.assertEqual(missing.returncode, 2)
        self.assertIn("error:", missing.stderr)
        self.assertIn("0.1.0", self.run_cli(["--version"]).stdout)

    def test_strict_fails_on_warnings(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "main.tex").write_text("\\label{fig:lonely}\n", encoding="utf-8")
            out = io.StringIO()
            with redirect_stdout(out):
                normal = pc.main(["lint", str(root / "main.tex")])
            with redirect_stdout(out):
                strict = pc.main(["lint", str(root / "main.tex"), "--strict"])
            self.assertEqual(normal, 0)
            self.assertEqual(strict, 1)

    def test_verify_doi_offline_is_inconclusive_not_fatal(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "cache.json"
            out = io.StringIO()
            with redirect_stdout(out):
                code = pc.main(["lint", str(PAPER), "--verify-doi", "--offline",
                                "--cache-file", str(cache), "--format", "json"])
            self.assertEqual(code, 1)  # structural errors still present
            payload = json.loads(out.getvalue())
            codes = {item["code"] for item in payload["diagnostics"]}
            self.assertIn("DOI_UNVERIFIED", codes)
            self.assertFalse(any(item["severity"] == "error" and
                                 item["code"].startswith("DOI_") for item in payload["diagnostics"]))


if __name__ == "__main__":
    unittest.main()
