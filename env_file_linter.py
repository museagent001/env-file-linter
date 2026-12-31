#!/usr/bin/env python3
"""env-file-linter: static checker for .env files.

Finds the mistakes that make an app silently read the wrong config:
duplicate keys, unclosed quotes, unquoted values with spaces, references
to variables that are never defined, and values that look like real
secrets someone is about to commit.

Single file, zero dependencies, Python 3.8+.

Usage:
    python env_file_linter.py .env
    python env_file_linter.py --json .env            # machine-readable output
    python env_file_linter.py --strict .env          # warnings also fail
    python env_file_linter.py --allow HOME,PATH .env # vars defined outside the file

Exit code: 0 clean, 1 errors found (or warnings under --strict).
"""

import argparse
import json
import re
import sys

__version__ = "1.0.0"

KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
UPPER_SNAKE_RE = re.compile(r"^[A-Z][A-Z0-9_]*$")
VAR_REF_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")

# Values that look like real credentials, not placeholders.
SECRET_PATTERNS = [
    (re.compile(r"^AKIA[0-9A-Z]{16}$"), "AWS access key"),
    (re.compile(r"^ghp_[A-Za-z0-9]{36}$"), "GitHub personal access token"),
    (re.compile(r"^github_pat_[A-Za-z0-9_]{22,}$"), "GitHub fine-grained token"),
    (re.compile(r"^sk-[A-Za-z0-9]{20,}$"), "OpenAI-style API key"),
    (re.compile(r"^xox[baprs]-[A-Za-z0-9-]{10,}$"), "Slack token"),
    (re.compile(r"^SQ0AT-[A-Za-z0-9_-]{22}$"), "Square access token"),
]


class Finding:
    def __init__(self, code, level, line, message):
        self.code = code
        self.level = level
        self.line = line
        self.message = message

    def to_dict(self):
        return {
            "code": self.code,
            "level": self.level,
            "line": self.line,
            "message": self.message,
        }

    def __str__(self):
        loc = "line %d" % self.line if self.line else "file"
        return "%s [%s] %s: %s" % (self.level, self.code, loc, self.message)


def _strip_inline_comment(value):
    """Split an unquoted value at ' #' (comment start). Returns (value, had_comment)."""
    idx = value.find(" #")
    if idx != -1:
        return value[:idx], True
    return value, False


def lint_file(path, allow):
    """Lint one file. Returns (findings, defined_keys)."""
    findings = []
    defined = {}  # key -> first line number
    refs = []  # (line, var) collected for the second pass

    try:
        with open(path, "rb") as fh:
            raw_bytes = fh.read()
    except OSError as exc:
        findings.append(Finding("E000", "error", 0, "cannot read file: %s" % exc))
        return findings, defined

    if raw_bytes.startswith(b"\xef\xbb\xbf"):
        findings.append(
            Finding("W008", "warning", 1, "file starts with a UTF-8 BOM; some parsers keep it in the first key")
        )
        raw_bytes = raw_bytes[3:]

    text = raw_bytes.decode("utf-8", errors="replace")
    lines = text.split("\n")
    crlf_reported = False

    for lineno, raw_line in enumerate(lines, start=1):
        line = raw_line
        if line.endswith("\r"):
            line = line[:-1]
            if not crlf_reported:
                findings.append(
                    Finding("W007", "warning", lineno, "CRLF line ending; some parsers keep the \\r in the value")
                )
                crlf_reported = True
        if line != line.rstrip(" \t"):
            findings.append(Finding("W006", "warning", lineno, "trailing whitespace"))
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue

        body = stripped
        if body.startswith("export "):
            body = body[len("export "):].lstrip()

        if "=" not in body:
            findings.append(
                Finding("E001", "error", lineno, "line has no '=': %r" % stripped[:60])
            )
            continue

        key, _, value = body.partition("=")
        key = key.strip()
        value = value.strip()

        if not KEY_RE.match(key):
            findings.append(
                Finding("E004", "error", lineno, "invalid key name %r (must start with a letter or _, then letters/digits/_)" % key)
            )
            continue
        if not UPPER_SNAKE_RE.match(key):
            findings.append(
                Finding("W004", "warning", lineno, "key %r is not UPPER_SNAKE_CASE" % key)
            )
        if key in defined:
            findings.append(
                Finding("E002", "error", lineno, "duplicate key %r (first defined on line %d); later value wins silently" % (key, defined[key]))
            )
        else:
            defined[key] = lineno

        quoted = None
        if value.startswith('"') or value.startswith("'"):
            quote = value[0]
            if len(value) >= 2 and value.endswith(quote):
                value = value[1:-1]
                quoted = quote
            else:
                findings.append(
                    Finding("E003", "error", lineno, "unclosed %s quote in value of %r" % (quote, key))
                )
                value = value[1:]
                quoted = quote
        else:
            if "#" in value:
                findings.append(
                    Finding("W003", "warning", lineno, "unquoted value of %r contains '#'; quote it or the value may be cut at the #" % key)
                )
            value, _ = _strip_inline_comment(value)
            if any(ch in value for ch in " \t"):
                findings.append(
                    Finding("W002", "warning", lineno, "unquoted value of %r contains whitespace; quote it" % key)
                )

        if value == "":
            findings.append(Finding("W001", "warning", lineno, "empty value for %r" % key))

        for pattern, label in SECRET_PATTERNS:
            if pattern.match(value):
                findings.append(
                    Finding("W009", "warning", lineno, "value of %r looks like a real %s; do not commit this file" % (key, label))
                )
                break

        for match in VAR_REF_RE.finditer(value):
            refs.append((lineno, key, match.group(1)))

    # Second pass: ${VAR} references.
    for lineno, key, var in refs:
        if var not in defined and var not in allow:
            findings.append(
                Finding("W005", "warning", lineno, "%r references ${%s}, which is not defined in this file" % (key, var))
            )

    findings.sort(key=lambda f: (f.line or 0, f.code))
    return findings, defined


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Static checker for .env files."
    )
    parser.add_argument("files", nargs="+", help=".env file(s) to check")
    parser.add_argument("--json", action="store_true", help="machine-readable JSON output")
    parser.add_argument("--strict", action="store_true", help="warnings also fail the check")
    parser.add_argument(
        "--allow",
        default="",
        help="comma-separated variable names defined outside the file (e.g. HOME,PATH)",
    )
    parser.add_argument("--version", action="version", version="env-file-linter " + __version__)
    args = parser.parse_args(argv)

    allow = {name.strip() for name in args.allow.split(",") if name.strip()}

    all_findings = []
    per_file = {}
    for path in args.files:
        findings, _ = lint_file(path, allow)
        per_file[path] = [f.to_dict() for f in findings]
        all_findings.extend(findings)

    errors = sum(1 for f in all_findings if f.level == "error")
    warnings = sum(1 for f in all_findings if f.level == "warning")

    if args.json:
        print(json.dumps(
            {"files": per_file, "errors": errors, "warnings": warnings},
            indent=2, ensure_ascii=False,
        ))
    else:
        for path in args.files:
            for item in per_file[path]:
                loc = "line %d" % item["line"] if item["line"] else "file"
                print("%s [%s] %s:%s: %s" % (item["level"], item["code"], path, loc, item["message"]))
        if not all_findings:
            print("OK: no problems found")
        else:
            print("%d error(s), %d warning(s)" % (errors, warnings))

    if errors:
        return 1
    if args.strict and warnings:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
