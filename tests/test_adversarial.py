"""Adversarial and property-based regression tests for papercheck."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

import papercheck as pc

SCRIPT = str(Path(pc.__file__).resolve())


def run_cli(args):
    return subprocess.run([sys.executable, SCRIPT, *args], capture_output=True,
                          text=True, timeout=60, check=False)


class HostileInputTests(unittest.TestCase):
    def test_include_outside_project_root_does_not_crash(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "main.tex").write_text("\\input{/etc/hostname}\n", encoding="utf-8")
            r = run_cli(["lint", str(root / "main.tex"), "--format", "json"])
            self.assertNotIn("Traceback", r.stderr)
            self.assertIn(r.returncode, (0, 1))
            report = json.loads(r.stdout)
            self.assertTrue(any("hostname" in f for f in report["tex_files"]))

    def test_empty_api_metadata_is_inconclusive_not_a_mismatch(self):
        entry = pc.BibEntry("k", "article", {"title": "A Real Paper",
                                            "doi": "10.1000/test"}, "r.bib", 1)
        for payload in ({"unexpected": 1}, {"message": {"title": []}}, {}):
            with self.subTest(payload=payload):
                with patch.object(pc, "_fetch_json", return_value=(payload, None)):
                    status, detail = pc.verify_one(entry, {}, False, 0.1)
                self.assertEqual(status, "UNAVAILABLE")
                self.assertTrue(detail.get("reason"))

    def test_real_title_mismatch_is_still_detected(self):
        entry = pc.BibEntry("k", "article", {"title": "A Real Paper",
                                            "doi": "10.1000/test"}, "r.bib", 1)
        with patch.object(pc, "_fetch_json",
                          return_value=({"message": {"title": ["An Unrelated Study"]}}, None)):
            status, _ = pc.verify_one(entry, {}, False, 0.1)
        self.assertEqual(status, "TITLE_MISMATCH")

    def test_duplicate_bib_keys_are_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "main.tex").write_text("\\bibliography{refs}\n\\cite{k}\n", encoding="utf-8")
            (root / "refs.bib").write_text(
                "@article{k, title={One}}\n@article{k, title={Two}}\n", encoding="utf-8")
            report = pc.lint(pc.scan_project(root / "main.tex"))
            dup = [d for d in report["diagnostics"] if d["code"] == "DUPLICATE_BIB_KEY"]
            self.assertEqual(len(dup), 1)
            self.assertEqual(dup[0]["severity"], "error")

    def test_malformed_bibliography_entry_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "main.tex").write_text("\\bibliography{refs}\n", encoding="utf-8")
            (root / "refs.bib").write_text(
                "@article{broken, title={unterminated\n", encoding="utf-8")
            report = pc.lint(pc.scan_project(root / "main.tex"))
            bad = [d for d in report["diagnostics"] if d["code"] == "MALFORMED_BIB_ENTRY"]
            self.assertEqual(len(bad), 1)
            self.assertEqual(bad[0]["severity"], "warning")

    def test_invalid_cli_numbers_are_runtime_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "main.tex"
            path.write_text("hello\n", encoding="utf-8")
            for args in (["--timeout", "-1"], ["--timeout", "0"],
                         ["--timeout", "nan"], ["--workers", "0"],
                         ["--workers", "-3"]):
                with self.subTest(args=args):
                    r = run_cli(["lint", str(path), *args])
                    self.assertEqual(r.returncode, 2, r.stderr)
                    self.assertNotIn("Traceback", r.stderr)

    def test_unicode_paths_crlf_and_large_bibliography(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "编辑器 文件.tex").write_text(
                "\\bibliography{ссылки}\r\n\\cite{ключ}\r\n", encoding="utf-8")
            (root / "ссылки.bib").write_text(
                "@article{ключ, title={Работа 🌍}, author={Ünïcøde}}\r\n", encoding="utf-8")
            report = pc.lint(pc.scan_project(root / "编辑器 文件.tex"))
            self.assertEqual(report["errors"], 0)
            (root / "big.bib").write_text(
                "".join("@article{k%d, title={T%d}}\n" % (i, i) for i in range(5000)),
                encoding="utf-8")
            entries = pc.parse_bib(root / "big.bib", root)
            self.assertEqual(len(entries), 5000)

    def test_partial_failure_preserves_existing_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cache = root / "cache.json"
            cache.write_text('{"stable": 1}\n', encoding="utf-8")
            (root / "refs.bib").write_text("@article{k, doi={bad-doi}}\n", encoding="utf-8")
            (root / "main.tex").write_text("\\bibliography{refs}\n", encoding="utf-8")
            r = run_cli(["lint", str(root / "main.tex"), "--verify-doi", "--offline",
                         "--cache-file", str(cache), "--format", "json"])
            self.assertEqual(r.returncode, 1)
            self.assertEqual(json.loads(cache.read_text()), {"stable": 1})


FUZZ_ALPHABET = "@%{}\\,=\n\tabcXYZ0369-\"'ü🌍"


class PropertyTests(unittest.TestCase):
    @settings(max_examples=40, deadline=None,
              suppress_health_check=[HealthCheck.too_slow])
    @given(st.text(alphabet=FUZZ_ALPHABET, max_size=300))
    def test_random_tex_and_bib_never_crash(self, text):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "main.tex").write_text("\\bibliography{f}\n" + text, encoding="utf-8")
            (root / "f.bib").write_text(text, encoding="utf-8")
            project = pc.scan_project(root / "main.tex")
            report = pc.lint(project, offline=True, cache_file=root / "cache.json")
            self.assertIn("diagnostics", report)
            self.assertGreaterEqual(report["errors"], 0)


if __name__ == "__main__":
    unittest.main()
