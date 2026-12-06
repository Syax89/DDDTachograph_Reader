#!/usr/bin/env python3
"""Block real tachograph downloads and personal identifiers in new code.

Rules
-----
* A tracked ``.ddd``/``.DDD`` file is an error: real downloads contain
  driver names, card numbers, plates and VINs and must never enter the repo.
  The only exception is an anonymised C01 sample in ``tests/c01/samples/``
  that ``tests/c01/manifest.json`` lists with ``"anonymised": true`` and its
  exact SHA-256 (:func:`reviewed_c01_sample`).
* Added lines are scanned for card-number-shaped and VIN-shaped identifiers.
  The check is deliberately narrow (added lines only) so it does not rewrite
  the project's long-standing synthetic fixtures, but a new real value is
  stopped before it is committed.
* Values that are obviously synthetic are allowed: the ``I999`` card prefix,
  the ``TESTVIN`` prefix, or an exact token in
  ``scripts/personal_data_allowlist.txt``.

Usage
-----
    python scripts/check_personal_data.py --staged
    python scripts/check_personal_data.py --base origin/master
    python scripts/check_personal_data.py --all

``--base`` compares ``BASE...HEAD`` (what a pull request adds). ``--staged``
reads the index (pre-commit). ``--all`` scans every tracked text file and is
meant for periodic audits, not for the normal PR gate.

The reported token is masked; the value is never printed, so CI logs do not
repeat the data they are protecting.
"""
from __future__ import annotations

import argparse
import hashlib
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ALLOWLIST = ROOT / "scripts" / "personal_data_allowlist.txt"

# A card number is a member-state letter plus 15-16 digits, or the displayed
# form with a hyphen after the letter and 14 digits (e.g. I999-00000000000001).
CARD_RE = re.compile(r"(?<![A-Za-z0-9])[A-Z](?:[0-9]{15,16}|-[0-9]{14})(?![A-Za-z0-9])")
VIN_RE = re.compile(r"(?<![A-Za-z0-9])[A-HJ-NPR-Z0-9]{17}(?![A-Za-z0-9])")
PLATE_RE = re.compile(r"(?<![A-Za-z0-9])[A-Z]{2}[0-9]{3}[A-Z]{2}(?![A-Za-z0-9])")
SYNTHETIC_CARD_PREFIX = "I999"
SYNTHETIC_VIN_PREFIX = "TESTVIN"
DOWNLOAD_SUFFIXES = (".ddd",)

#: The one exception to "no tracked .ddd": the anonymised C01 samples. A file
#: passes only when it sits in this folder, the C01 manifest lists it with
#: ``"anonymised": true`` and its SHA-256 is the one the manifest records (the
#: manifest is reviewed with the anonymisation report before every change).
C01_DIR = "tests/c01"
C01_MANIFEST = ROOT / C01_DIR / "manifest.json"


def reviewed_c01_sample(rel: str, manifest: Path | None = None) -> bool:
    """True when *rel* is an anonymised C01 sample recorded in the manifest."""
    import json
    rel = rel.replace("\\", "/")
    prefix = C01_DIR + "/samples/"
    if not rel.startswith(prefix) or "/" in rel[len(prefix):]:
        return False
    manifest = C01_MANIFEST if manifest is None else manifest
    try:
        samples = json.loads(manifest.read_text(encoding="utf-8")).get("samples") or []
        data = (manifest.parent / rel[len(C01_DIR) + 1:]).read_bytes()
    except (OSError, ValueError, AttributeError):
        return False
    digest = hashlib.sha256(data).hexdigest()
    return any(
        isinstance(entry, dict) and entry.get("anonymised") is True
        and entry.get("file") == rel[len(C01_DIR) + 1:]
        and entry.get("sha256") == digest
        for entry in samples)


def mask(token: str) -> str:
    """Return a token with its middle hidden, e.g. ``I1***********02``."""
    if len(token) <= 3:
        return "*" * len(token)
    return token[0] + "*" * (len(token) - 3) + token[-2:]


def mask_path(path: str) -> str:
    """Describe a rejected download without revealing any part of its path.

    Real downloads often sit in a folder named after the driver or the plate,
    so the directory is as sensitive as the file name. Only the suffix and the
    first eight hex characters of the SHA-256 of the full path are shown: two
    lines about the same file stay linkable, and nothing about the name, the
    folder or its length can be read from the log.
    """
    suffix = Path(path).suffix or "file"
    digest = hashlib.sha256(path.encode("utf-8", "surrogatepass")).hexdigest()[:8]
    return f"<file {suffix}, sha256:{digest}>"


def load_allowlist(path: Path = ALLOWLIST) -> set[str]:
    """Read exact synthetic identifiers, ignoring blanks and ``#`` comments."""
    if not path.exists():
        return set()
    values = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            values.add(line)
    return values


def is_synthetic(token: str, allowlist: set[str]) -> bool:
    """True for the documented synthetic markers and exact allowlisted values."""
    return (
        token.startswith(SYNTHETIC_CARD_PREFIX)
        or token.startswith(SYNTHETIC_VIN_PREFIX)
        or token in allowlist
    )


def line_findings(line: str, allowlist: set[str]) -> list[tuple[str, str]]:
    """Return ``(kind, masked_token)`` for identifiers worth blocking."""
    found: list[tuple[str, str]] = []
    for match in CARD_RE.finditer(line):
        token = match.group(0)
        if not is_synthetic(token, allowlist):
            found.append(("card-number", mask(token)))
    for match in VIN_RE.finditer(line):
        token = match.group(0)
        if sum(c.isalpha() for c in token) < 2 or sum(c.isdigit() for c in token) < 2:
            continue
        if not is_synthetic(token, allowlist):
            found.append(("VIN", mask(token)))
    for match in PLATE_RE.finditer(line):
        token = match.group(0)
        if not is_synthetic(token, allowlist):
            found.append(("plate", mask(token)))
    # One token can match both card regexes; report it once.
    unique: list[tuple[str, str]] = []
    for item in found:
        if item not in unique:
            unique.append(item)
    return unique


def git(*args: str) -> str:
    """Run git in the repository root and return stdout."""
    result = subprocess.run(
        ["git", "-C", str(ROOT), *args], capture_output=True, text=True
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or f"git {' '.join(args)} failed")
    return result.stdout


def added_lines(diff_text: str) -> list[tuple[str, int, str]]:
    """Parse a unified diff and return added ``(file, line, text)`` rows."""
    rows: list[tuple[str, int, str]] = []
    path = ""
    new_line = 0
    for raw in diff_text.splitlines():
        if raw.startswith("+++ b/"):
            path = raw[6:]
        elif raw.startswith("@@"):
            match = re.search(r"\+(\d+)", raw)
            new_line = int(match.group(1)) if match else 0
        elif raw.startswith("+") and not raw.startswith("+++"):
            rows.append((path, new_line, raw[1:]))
            new_line += 1
        elif raw.startswith(" "):
            new_line += 1
    return rows


def changed_paths(base: str | None, staged: bool) -> list[str]:
    """Paths added, modified or renamed by the change under test.

    ``-z`` keeps non-ASCII names intact (Git would otherwise quote them), and
    ``R`` includes both sides of a rename: renaming a file to ``.ddd`` must
    still be blocked.
    """
    args = ["-c", "core.quotePath=false", "diff", "--name-status", "-z",
            "--diff-filter=AMR"]
    if staged:
        args.insert(3, "--cached")
    else:
        assert base is not None
        args.append(f"{base}...HEAD")
    fields = [field for field in git(*args).split("\0") if field]
    paths: list[str] = []
    index = 0
    while index < len(fields):
        status = fields[index]
        index += 1
        if status and status[0] in ("R", "C"):
            if index + 1 < len(fields):
                paths.extend((fields[index], fields[index + 1]))
                index += 2
        elif index < len(fields):
            paths.append(fields[index])
            index += 1
    return paths


def diff_text(base: str | None, staged: bool) -> str:
    if staged:
        return git("-c", "core.quotePath=false", "diff", "--cached", "--unified=0", "--no-color")
    assert base is not None
    return git("-c", "core.quotePath=false", "diff", "--unified=0", "--no-color", f"{base}...HEAD")


def valid_rev(rev: str | None) -> bool:
    if not rev or set(rev) == {"0"}:
        return False
    try:
        git("rev-parse", "--verify", f"{rev}^{{commit}}")
        return True
    except RuntimeError:
        return False


def default_base() -> str | None:
    """Use the event base when possible, then the parent commit, then --all."""
    for candidate in ("origin/master", "HEAD^"):
        if valid_rev(candidate):
            return candidate
    return None


def scan_all(allowlist: set[str]) -> list[str]:
    problems: list[str] = []
    for rel in (name for name in git("ls-files", "-z").split("\0") if name):
        if rel.lower().endswith(DOWNLOAD_SUFFIXES):
            if not reviewed_c01_sample(rel):
                problems.append(f"real download file tracked: {mask_path(rel)}")
            continue
        try:
            data = (ROOT / rel).read_bytes()
        except OSError:
            continue
        if b"\x00" in data[:8192]:
            continue
        for number, line in enumerate(data.decode("utf-8", "ignore").splitlines(), 1):
            for kind, token in line_findings(line, allowlist):
                problems.append(f"{rel}:{number}: {kind}-like identifier {token}")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--staged", action="store_true", help="scan the git index")
    group.add_argument("--all", action="store_true", help="scan every tracked text file")
    parser.add_argument("--base", help="git revision to compare against (BASE...HEAD)")
    args = parser.parse_args(argv)

    allowlist = load_allowlist()
    problems: list[str] = []

    if args.all:
        problems = scan_all(allowlist)
    else:
        base = args.base if args.base else default_base()
        if base is None or not valid_rev(base):
            print("privacy guard: no usable base revision; scanning the whole tree", file=sys.stderr)
            problems = scan_all(allowlist)
        else:
            for path in changed_paths(base, args.staged):
                if path.lower().endswith(DOWNLOAD_SUFFIXES) and not reviewed_c01_sample(path):
                    problems.append(f"real download file added: {mask_path(path)}")
            for path, number, text in added_lines(diff_text(base, args.staged)):
                for kind, token in line_findings(text, allowlist):
                    problems.append(f"{path}:{number}: {kind}-like identifier {token}")

    for problem in problems:
        print(f"ERROR: {problem}")
    if problems:
        print(
            f"\n{len(problems)} personal-data finding(s). Use clearly synthetic "
            "values (I999... / TESTVIN...) or add a reviewed exact token to "
            "scripts/personal_data_allowlist.txt.",
            file=sys.stderr,
        )
        return 1
    print("privacy guard: no personal identifiers or real downloads found")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
