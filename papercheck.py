#!/usr/bin/env python3
"""papercheck - pre-submission LaTeX/BibTeX lint with optional DOI verification.

No TeX Live required. Stdlib only. Exit codes: 0 clean, 1 findings at error
severity, 2 runtime error (--strict also fails on warnings).
"""

from __future__ import annotations

import argparse
import difflib
import json
import math
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

__version__ = "0.1.1"
EXIT_OK = 0
EXIT_FINDINGS = 1
EXIT_ERROR = 2

TITLE_MATCH_THRESHOLD = 0.62
CACHE_TTL_SECONDS = 7 * 24 * 3600
CROSSREF_URL = "https://api.crossref.org/works/"
OPENALEX_URL = "https://api.openalex.org/works/doi:"
USER_AGENT = "papercheck/%s (local CLI; no commercial use)" % __version__

CITE_COMMANDS = ("cite", "citep", "citet", "parencite", "textcite", "autocite",
                 "citeauthor", "citeyear", "nocite")
REF_COMMANDS = ("ref", "cref", "Cref", "autoref", "eqref", "pageref")
COMMAND_RE = re.compile(
    r"\\(?P<cmd>label|" + "|".join(CITE_COMMANDS + REF_COMMANDS) + r"|input|include|"
    r"bibliography|includegraphics)(?:\[[^\]]*\])?\s*\{(?P<arg>[^}]*)\}")
DOI_RE = re.compile(r"^10\.\d{4,9}/\S+$", re.I)


class PapercheckError(Exception):
    """Runtime error mapping to exit code 2."""


@dataclass
class Diagnostic:
    file: str
    line: int
    severity: str          # error | warning | info
    code: str
    message: str

    def render(self) -> str:
        return "%s:%d: %s: %s: %s" % (self.file, self.line, self.severity, self.code, self.message)


@dataclass
class BibEntry:
    key: str
    entry_type: str
    fields: Dict[str, str]
    file: str
    line: int


# --------------------------------------------------------------------------
# Comment-aware TeX scanning
# --------------------------------------------------------------------------


def strip_comments(text: str) -> str:
    """Blank out % comments (but not \\%) and verbatim bodies, preserving lines."""
    output: List[str] = []
    in_verbatim = False
    for line in text.splitlines(keepends=True):
        if re.search(r"\\begin\{verbatim\*?\}", line):
            output.append("\n" * line.count("\n"))
            in_verbatim = True
            continue
        if in_verbatim:
            output.append("\n" * line.count("\n"))
            if re.search(r"\\end\{verbatim\*?\}", line):
                in_verbatim = False
            continue
        chars = list(line)
        index = 0
        while index < len(chars):
            if chars[index] == "\\":
                index += 2
                continue
            if chars[index] == "%":
                for position in range(index, len(chars)):
                    if chars[position] != "\n":
                        chars[position] = " "
                break
            index += 1
        output.append("".join(chars))
    return "".join(output)


def line_of(text: str, position: int) -> int:
    return text.count("\n", 0, position) + 1


def safe_relative(path: Path, root: Path) -> str:
    """Render a path relative to root when possible, never crash on outside paths."""
    try:
        return str(path.relative_to(root))
    except ValueError:
        return str(path)


def split_keys(argument: str) -> List[str]:
    return [part.strip() for part in argument.split(",") if part.strip()]


@dataclass
class Project:
    root: Path
    tex_files: List[Path]
    bib_files: List[Path]
    labels: List[Tuple[str, str, int]]
    refs: List[Tuple[str, str, int]]
    cites: List[Tuple[str, str, int]]
    graphics: List[Tuple[str, str, int]]
    diagnostics: List[Diagnostic]


def resolve_include(raw: str, current: Path, root: Path) -> Optional[Path]:
    candidate = raw.strip().strip("{}")
    if not candidate or "\\" in candidate:
        return None
    paths = [root / candidate, current.parent / candidate]
    if not Path(candidate).suffix:
        paths += [root / (candidate + ".tex"), current.parent / (candidate + ".tex")]
    for path in paths:
        resolved = path.resolve()
        if resolved.is_file():
            return resolved
    return None


def scan_project(main_path: Path) -> Project:
    if not main_path.is_file():
        raise PapercheckError("LaTeX file not found: %s" % main_path)
    root = main_path.resolve().parent
    project = Project(root, [], [], [], [], [], [], [])
    visited: Set[Path] = set()
    bib_paths: Set[Path] = set()

    def walk(path: Path) -> None:
        resolved = path.resolve()
        if resolved in visited:
            return
        visited.add(resolved)
        try:
            raw = resolved.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            project.diagnostics.append(Diagnostic(
                str(resolved.relative_to(root)), 1, "error", "UNREADABLE_FILE",
                "cannot read file: %s" % (exc.strerror or "error")))
            return
        cleaned = strip_comments(raw)
        rel = safe_relative(resolved, root)
        project.tex_files.append(resolved)
        for match in COMMAND_RE.finditer(cleaned):
            command, argument = match.group("cmd"), match.group("arg")
            lineno = line_of(cleaned, match.start())
            if command in ("input", "include"):
                target = resolve_include(argument, resolved, root)
                if target is None:
                    project.diagnostics.append(Diagnostic(
                        rel, lineno, "error", "MISSING_INCLUDE",
                        "included file not found: %s" % argument.strip()))
                else:
                    walk(target)
            elif command == "bibliography":
                for name in split_keys(argument):
                    candidate = root / (name.strip() + ".bib")
                    if not candidate.is_file():
                        candidate = resolved.parent / (name.strip() + ".bib")
                    if candidate.is_file():
                        bib_paths.add(candidate.resolve())
                    else:
                        project.diagnostics.append(Diagnostic(
                            rel, lineno, "error", "MISSING_BIB",
                            "bibliography file not found: %s.bib" % name.strip()))
            elif command == "label":
                project.labels.append((argument.strip(), rel, lineno))
            elif command in REF_COMMANDS:
                for key in split_keys(argument):
                    project.refs.append((key, rel, lineno))
            elif command in CITE_COMMANDS:
                for key in split_keys(argument):
                    project.cites.append((key, rel, lineno))
            elif command == "includegraphics":
                figure = argument.strip()
                project.graphics.append((figure, rel, lineno))
                if figure and not (root / figure).exists() and not (resolved.parent / figure).exists():
                    project.diagnostics.append(Diagnostic(
                        rel, lineno, "error", "MISSING_GRAPHIC",
                        "image not found: %s" % figure))

    walk(main_path)
    project.bib_files = sorted(bib_paths)
    return project


# --------------------------------------------------------------------------
# BibTeX parsing
# --------------------------------------------------------------------------


def strip_bib_comments(text: str) -> str:
    lines = []
    for line in text.splitlines(keepends=True):
        index, chars = 0, list(line)
        while index < len(chars):
            if chars[index] == "\\":
                index += 2
                continue
            if chars[index] == "%":
                for position in range(index, len(chars)):
                    if chars[position] != "\n":
                        chars[position] = " "
                break
            index += 1
        lines.append("".join(chars))
    return "".join(lines)


def _matching_brace(text: str, start: int) -> int:
    depth = 0
    index = start
    while index < len(text):
        char = text[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return index
        elif char == '"' and text[index - 1:index] != "\\":
            index += 1
            while index < len(text) and text[index] != '"':
                if text[index] == "\\":
                    index += 1
                index += 1
        index += 1
    return -1


def _split_fields(body: str) -> List[str]:
    parts, start, depth, quote = [], 0, 0, False
    for index, char in enumerate(body):
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
        elif char == '"' and (index == 0 or body[index - 1] != "\\"):
            quote = not quote
        elif char == "," and depth == 0 and not quote:
            parts.append(body[start:index])
            start = index + 1
    parts.append(body[start:])
    return parts


def parse_bib(path: Path, root: Path,
              diagnostics: Optional[List[Diagnostic]] = None) -> List[BibEntry]:
    raw = path.read_text(encoding="utf-8", errors="replace")
    text = strip_bib_comments(raw)
    entries: List[BibEntry] = []
    rel = str(path.relative_to(root)) if path.is_relative_to(root) else str(path)
    for match in re.finditer(r"@(\w+)\s*\{", text):
        open_brace = match.end() - 1
        close_brace = _matching_brace(text, open_brace)
        if close_brace == -1:
            if diagnostics is not None:
                diagnostics.append(Diagnostic(
                    rel, line_of(text, match.start()), "warning",
                    "MALFORMED_BIB_ENTRY", "unterminated bibliography entry"))
            continue
        body = text[open_brace + 1:close_brace]
        if "," not in body:
            if diagnostics is not None:
                diagnostics.append(Diagnostic(
                    rel, line_of(text, match.start()), "warning",
                    "MALFORMED_BIB_ENTRY", "bibliography entry has no fields"))
            continue
        key, field_text = body.split(",", 1)
        key = key.strip()
        fields: Dict[str, str] = {}
        for part in _split_fields(field_text):
            if "=" not in part:
                continue
            name, value = part.split("=", 1)
            value = value.strip().strip(",").strip()
            if value.startswith("{") and value.endswith("}"):
                value = value[1:-1]
            elif value.startswith('"') and value.endswith('"'):
                value = value[1:-1]
            fields[name.strip().lower()] = " ".join(value.split())
        entries.append(BibEntry(key, match.group(1), fields, rel, line_of(text, match.start())))
    return entries


# --------------------------------------------------------------------------
# DOI verification (free CrossRef / OpenAlex, cached locally)
# --------------------------------------------------------------------------


def cache_path(explicit: Optional[str] = None) -> Path:
    if explicit:
        return Path(explicit).expanduser()
    return Path.home() / ".cache" / "papercheck" / "doi-cache.json"


def load_cache(path: Path) -> Dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_cache(path: Path, data: Dict[str, Any]) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    except OSError:
        pass  # Caching is an optimisation, never a fatal error.


def _normalize_title(value: str) -> str:
    return re.sub(r"[^a-z0-9 ]+", " ", value.lower()).strip()


def _title_score(first: str, second: str) -> float:
    if not first or not second:
        return 0.0
    return difflib.SequenceMatcher(None, _normalize_title(first), _normalize_title(second)).ratio()


def _fetch_json(url: str, timeout: float) -> Tuple[Optional[dict], Optional[str]]:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT,
                                                   "Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read(2 * 1024 * 1024).decode("utf-8", "replace"))
            return payload if isinstance(payload, dict) else None, None
    except urllib.error.HTTPError as exc:
        return None, "http_%d" % exc.code
    except (urllib.error.URLError, OSError, ValueError, TimeoutError) as exc:
        return None, type(exc).__name__


def _remote_title(payload: Optional[dict], source: str) -> str:
    if not payload:
        return ""
    if source == "crossref":
        titles = payload.get("message", {}).get("title", [])
        return titles[0] if titles else ""
    titles = payload.get("title") or []
    if isinstance(titles, dict):
        return str(titles.get("title") or titles.get("primary") or "")
    return str(titles[0]) if titles else ""


def verify_one(entry: BibEntry, cache: Dict[str, Any], offline: bool,
               timeout: float) -> Tuple[str, Dict[str, Any]]:
    doi = entry.fields.get("doi", "").strip()
    normalized = doi.lower().removeprefix("https://doi.org/").rstrip(".")
    if not doi:
        return "NO_DOI", {}
    if not DOI_RE.match(normalized):
        return "INVALID_DOI", {"doi": doi}
    cached = cache.get(normalized)
    if cached and time.time() - cached.get("checked_at", 0) < CACHE_TTL_SECONDS:
        result = dict(cached)
        result["cached"] = True
        return result.get("status", "UNKNOWN"), result
    if offline:
        return "UNAVAILABLE", {"doi": doi, "reason": "offline mode; not cached"}

    findings: List[str] = []
    best_title, best_source, payload = "", "", None
    for source, url in (("crossref", CROSSREF_URL + urllib.parse.quote(normalized, safe="")),
                        ("openalex", OPENALEX_URL + urllib.parse.quote(normalized, safe=""))):
        data, error = _fetch_json(url, timeout)
        if data:
            candidate_title = _remote_title(data, source)
            if candidate_title:
                payload, best_source, best_title = data, source, candidate_title
                break
            findings.append("%s:empty_title" % source)
        else:
            findings.append("%s:%s" % (source, error))
    if payload is None:
        status = "NOT_FOUND" if any(item.endswith(":http_404") for item in findings) \
            else "UNAVAILABLE"
        return status, {"doi": doi, "status": status, "reason": ", ".join(findings),
                        "checked_at": time.time()}

    local_title = entry.fields.get("title", "")
    score = _title_score(local_title, best_title)
    status = "VERIFIED" if score >= TITLE_MATCH_THRESHOLD else "TITLE_MISMATCH"
    return status, {"doi": doi, "status": status, "title_in_api": best_title,
                    "title_in_bib": local_title, "similarity": round(score, 3),
                    "source": best_source, "checked_at": time.time()}


def verify_entries(entries: Sequence[BibEntry], cache_file: Path, offline: bool,
                   timeout: float, workers: int = 6) -> Tuple[List[Diagnostic], Dict[str, Any]]:
    cache = load_cache(cache_file)
    results: Dict[str, Tuple[str, dict]] = {}
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futures = {pool.submit(verify_one, entry, cache, offline, timeout): entry for entry in entries}
        for future in as_completed(futures):
            entry = futures[future]
            try:
                results[entry.key] = future.result()
            except Exception as exc:
                results[entry.key] = ("UNAVAILABLE", {"reason": type(exc).__name__})
    updated = dict(cache)
    diagnostics: List[Diagnostic] = []
    for entry in entries:
        status, detail = results.get(entry.key, ("UNAVAILABLE", {}))
        if detail.get("checked_at") and status in ("VERIFIED", "NOT_FOUND", "TITLE_MISMATCH"):
            updated[entry.fields.get("doi", "").lower().removeprefix("https://doi.org/")] = detail
        if status == "VERIFIED":
            continue
        if status == "NO_DOI":
            diagnostics.append(Diagnostic(entry.file, entry.line, "warning", "DOI_MISSING",
                                          "@%s {%s} has no DOI; cannot verify" % (entry.entry_type, entry.key)))
        elif status == "UNAVAILABLE":
            diagnostics.append(Diagnostic(
                entry.file, entry.line, "warning", "DOI_UNVERIFIED",
                "DOI check inconclusive for %s: %s" % (entry.key, detail.get("reason", "unavailable"))))
        elif status == "INVALID_DOI":
            diagnostics.append(Diagnostic(entry.file, entry.line, "error", "DOI_INVALID",
                                          "%s has malformed DOI: %s" % (entry.key, detail.get("doi", ""))))
        elif status == "NOT_FOUND":
            diagnostics.append(Diagnostic(
                entry.file, entry.line, "error", "DOI_NOT_FOUND",
                "%s DOI not found in CrossRef/OpenAlex — verify this reference manually" % entry.key))
        elif status == "TITLE_MISMATCH":
            diagnostics.append(Diagnostic(
                entry.file, entry.line, "error", "DOI_TITLE_MISMATCH",
                "%s DOI resolves to a different title (similarity %.2f): %s" % (
                    entry.key, detail.get("similarity", 0), detail.get("title_in_api", ""))))
    save_cache(cache_file, updated)
    return diagnostics, dict(results)


# --------------------------------------------------------------------------
# Lint orchestration
# --------------------------------------------------------------------------


def lint(project: Project, verify_doi: bool = False, cache_file: Optional[Path] = None,
         offline: bool = False, timeout: float = 5.0, workers: int = 6) -> dict:
    diagnostics = list(project.diagnostics)
    label_map: Dict[str, List[Tuple[str, int]]] = defaultdict(list)
    for label, file, line in project.labels:
        label_map[label].append((file, line))
    for label, occurrences in label_map.items():
        if len(occurrences) > 1:
            first_file, first_line = occurrences[0]
            for file, line in occurrences:
                diagnostics.append(Diagnostic(
                    file, line, "error", "DUPLICATE_LABEL",
                    "label '%s' is defined more than once (first at %s:%d)" % (
                        label, first_file, first_line)))
    referenced = {key for key, _, _ in project.refs}
    for label, file, line in project.labels:
        if label not in referenced and label.lower().startswith(("fig:", "tab:")):
            diagnostics.append(Diagnostic(
                file, line, "warning", "UNREFERENCED_LABEL",
                "label '%s' is never referenced" % label))
    for key, file, line in project.refs:
        if key not in label_map:
            diagnostics.append(Diagnostic(file, line, "error", "UNDEFINED_REF",
                                          "reference '%s' has no matching \\label" % key))

    entries: List[BibEntry] = []
    bib_diagnostics: List[Diagnostic] = []
    for bib in project.bib_files:
        try:
            entries.extend(parse_bib(bib, project.root, bib_diagnostics))
        except OSError as exc:
            diagnostics.append(Diagnostic(str(bib), 1, "error", "UNREADABLE_BIB",
                                          "cannot read: %s" % (exc.strerror or "error")))
    diagnostics.extend(bib_diagnostics)
    seen_keys: Dict[str, BibEntry] = {}
    for entry in entries:
        if entry.key in seen_keys:
            first = seen_keys[entry.key]
            diagnostics.append(Diagnostic(
                entry.file, entry.line, "error", "DUPLICATE_BIB_KEY",
                "citation key '%s' is defined more than once (first at %s:%d)" % (
                    entry.key, first.file, first.line)))
        else:
            seen_keys[entry.key] = entry
    bib_keys = {entry.key for entry in entries}
    cited = {key for key, _, _ in project.cites}
    if project.cites and not project.bib_files:
        diagnostics.append(Diagnostic(str(project.root / "main.tex"), 1, "warning", "NO_BIBLIOGRAPHY",
                                      "citation keys found but no .bib file was loaded"))
    for key, file, line in project.cites:
        if bib_keys and key not in bib_keys:
            diagnostics.append(Diagnostic(file, line, "error", "UNDEFINED_CITE",
                                          "citation '%s' is not in any loaded .bib file" % key))
    for entry in entries:
        if entry.key not in cited:
            diagnostics.append(Diagnostic(entry.file, entry.line, "warning", "UNUSED_BIB_ENTRY",
                                          "@%s {%s} is never cited" % (entry.entry_type, entry.key)))

    referenced_images = {item.split("/")[-1] for item, _, _ in project.graphics}
    for directory in {project.root, project.root / "figures"}:
        if not directory.is_dir():
            continue
        for image in sorted(directory.iterdir()):
            if image.suffix.lower() in (".png", ".jpg", ".jpeg", ".pdf", ".svg") and \
                    image.name not in referenced_images:
                diagnostics.append(Diagnostic(
                    str(image.relative_to(project.root)), 1, "warning", "ORPHANED_IMAGE",
                    "image file is not referenced by \\includegraphics"))

    verification: Dict[str, Any] = {}
    if verify_doi:
        from_diagnostics, verification = verify_entries(
            entries, cache_file or cache_path(), offline, timeout, workers)
        diagnostics.extend(from_diagnostics)

    severity_order = {"error": 0, "warning": 1, "info": 2}
    diagnostics.sort(key=lambda item: (severity_order.get(item.severity, 3), item.file, item.line,
                                       item.code))
    errors = sum(1 for item in diagnostics if item.severity == "error")
    return {"tool": "papercheck", "version": __version__,
            "checked_at": datetime.now(timezone.utc).isoformat(),
            "root": str(project.root), "tex_files": [safe_relative(p, project.root) for p in project.tex_files],
            "bib_files": [str(p.relative_to(project.root)) for p in project.bib_files],
            "labels": len(project.labels), "citations": len(project.cites),
            "errors": errors, "warnings": len(diagnostics) - errors,
            "diagnostics": [asdict(item) for item in diagnostics],
            "doi_verification": verification}


def render(report: dict, fmt: str) -> str:
    if fmt == "json":
        return json.dumps(report, indent=2, sort_keys=True)
    lines = ["papercheck: %s — %d error(s), %d warning(s)" % (
        report["root"], report["errors"], report["warnings"])]
    for item in report["diagnostics"]:
        lines.append("  %s:%d: %s: %s: %s" % (
            item["file"], item["line"], item["severity"], item["code"], item["message"]))
    if not report["diagnostics"]:
        lines.append("  No issues found.")
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="papercheck",
        description="Pre-submission LaTeX/BibTeX lint with optional DOI verification.")
    parser.add_argument("--version", action="version", version="papercheck " + __version__)
    sub = parser.add_subparsers(dest="command", required=True)
    lint_parser = sub.add_parser("lint", help="lint a LaTeX project")
    lint_parser.add_argument("main_tex")
    lint_parser.add_argument("--verify-doi", action="store_true",
                             help="check BibTeX DOIs against CrossRef/OpenAlex")
    lint_parser.add_argument("--offline", action="store_true",
                             help="use only the local DOI cache; never make network calls")
    lint_parser.add_argument("--cache-file", help="custom DOI cache JSON path")
    lint_parser.add_argument("--timeout", type=float, default=5.0)
    lint_parser.add_argument("--workers", type=int, default=6)
    lint_parser.add_argument("--strict", action="store_true", help="also fail on warnings")
    lint_parser.add_argument("--format", choices=("text", "json"), default="text")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if not math.isfinite(args.timeout) or args.timeout <= 0:
            raise PapercheckError("--timeout must be a finite positive number")
        if args.workers < 1:
            raise PapercheckError("--workers must be at least 1")
        project = scan_project(Path(args.main_tex))
        report = lint(project, args.verify_doi,
                      Path(args.cache_file) if args.cache_file else cache_path(),
                      args.offline, args.timeout, args.workers)
        print(render(report, args.format))
        if report["errors"]:
            return EXIT_FINDINGS
        if args.strict and report["warnings"]:
            return EXIT_FINDINGS
        return EXIT_OK
    except (PapercheckError, OSError, ValueError) as exc:
        print("papercheck: error: %s" % exc, file=sys.stderr)
        return EXIT_ERROR
    except KeyboardInterrupt:
        print("papercheck: error: interrupted", file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())
