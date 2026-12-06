"""Tests for the personal-data guard (scripts/check_personal_data.py).

The guard must catch real-shaped card numbers and VINs on added lines and
must accept the documented synthetic markers. Values here are invented.
"""
import importlib.util
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "check_personal_data", ROOT / "scripts" / "check_personal_data.py"
)
assert SPEC is not None
SPEC.loader = SPEC.loader or importlib.machinery.SourceFileLoader(SPEC.name, SPEC.origin or "")
guard = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = guard
SPEC.loader.exec_module(guard)


def test_synthetic_card_prefix_is_allowed():
    assert guard.line_findings('card = "I999000000000001"', set()) == []


def test_real_looking_card_number_is_flagged_and_masked():
    token = "I" + "100000123456789"
    found = guard.line_findings(f'card = "{token}"', set())
    assert found == [("card-number", guard.mask(token))]
    assert token not in str(found)


def test_hyphenated_card_number_is_flagged():
    token = "I-" + "12345678901234"
    assert guard.line_findings(f'card = "{token}"', set()) == [("card-number", guard.mask(token))]
    assert guard.line_findings('card = "I999-00000000000001"', set()) == []


def test_plate_is_flagged_but_synthetic_plate_is_allowed():
    plate = "ZZ" + "000" + "ZZ"
    assert guard.line_findings(f'plate = "{plate}"', set()) == [("plate", guard.mask(plate))]
    assert guard.line_findings('plate = "ZZ999ZZ"', {"ZZ999ZZ"}) == []
    assert guard.line_findings('plate = "ZZ999ZZ"', set()) == [("plate", guard.mask("ZZ999ZZ"))]


def test_bare_16_digit_run_is_not_a_card_number():
    # Tachograph card numbers carry a member-state letter; a bare 16-digit
    # run is a timestamp, serial or test value, not the card format.
    token = "12345678" + "90123456"
    assert guard.line_findings(f"number = {token}", set()) == []


def test_vin_is_flagged_but_testvin_is_allowed():
    vin = "WVWZZZ1JZ3W" + "386752"
    assert guard.line_findings(f'vin = "{vin}"', set()) == [("VIN", guard.mask(vin))]
    assert guard.line_findings('vin = "TESTVIN0000000000"', set()) == []


def test_exact_allowlist_suppresses_known_fixture():
    token = "I" + "100000123456789"
    assert guard.line_findings(f'"{token}"', {token}) == []


def test_hex_and_oid_runs_are_not_card_numbers():
    assert guard.line_findings("oid = 2b2403030208010107", set()) == []
    assert guard.line_findings("sha = abcdef0123456789abcdef", set()) == []


def test_added_lines_parses_unified_diff():
    diff = (
        "diff --git a/x.py b/x.py\n"
        "--- a/x.py\n"
        "+++ b/x.py\n"
        "@@ -1,0 +1,2 @@\n"
        "+one\n"
        "+two\n"
    )
    assert guard.added_lines(diff) == [("x.py", 1, "one"), ("x.py", 2, "two")]


def _repo(path):
    path.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=path, check=True)
    subprocess.run(["git", "config", "user.email", "qa@example.invalid"], cwd=path, check=True)
    subprocess.run(["git", "config", "user.name", "QA"], cwd=path, check=True)
    return path


def test_mask_path_reveals_no_component():
    path = "Rossi Mario/AB123CD/secret.ddd"
    masked = guard.mask_path(path)
    assert masked.startswith("<file .ddd, sha256:")
    assert masked.endswith(">")
    assert len(masked.rsplit(":", 1)[1].rstrip(">")) == 8
    for part in ("Rossi", "Mario", "AB123CD", "secret", "/"):
        assert part not in masked
    assert masked == guard.mask_path(path)


def test_scan_all_finds_a_ddd_with_a_non_ascii_name(tmp_path, monkeypatch):
    repo = _repo(tmp_path / "repo")
    (repo / "café.ddd").write_bytes(b"not a real download")
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", "add"], cwd=repo, check=True)

    monkeypatch.setattr(guard, "ROOT", repo)
    problems = guard.scan_all(set())
    text = "\n".join(problems)
    assert guard.mask_path("café.ddd") in text
    for part in ("café", "caf", "/"):
        assert part not in text


def test_changed_paths_follows_a_staged_rename_to_ddd(tmp_path, monkeypatch):
    repo = _repo(tmp_path / "repo")
    (repo / "notes.txt").write_text("plain notes", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", "add"], cwd=repo, check=True)
    subprocess.run(["git", "mv", "notes.txt", "renamed.ddd"], cwd=repo, check=True)

    monkeypatch.setattr(guard, "ROOT", repo)
    assert "renamed.ddd" in guard.changed_paths(None, True)


def test_changed_paths_follows_a_committed_rename_to_ddd(tmp_path, monkeypatch):
    repo = _repo(tmp_path / "repo")
    (repo / "notes.txt").write_text("plain notes", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", "add"], cwd=repo, check=True)
    subprocess.run(["git", "mv", "notes.txt", "renamed.ddd"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", "rename"], cwd=repo, check=True)

    monkeypatch.setattr(guard, "ROOT", repo)
    assert "renamed.ddd" in guard.changed_paths("HEAD^", False)


def test_scan_all_masks_a_sensitive_ddd_name(tmp_path, monkeypatch):
    repo = _repo(tmp_path / "repo")
    sensitive = repo / "Rossi Mario" / "AB123CD"
    sensitive.mkdir(parents=True)
    (sensitive / "DRIVER_SURNAME_123.ddd").write_bytes(b"not a real download")
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", "add"], cwd=repo, check=True)

    monkeypatch.setattr(guard, "ROOT", repo)
    text = "\n".join(guard.scan_all(set()))
    for part in ("DRIVER_SURNAME", "Rossi", "AB123CD", "/"):
        assert part not in text
    assert ".ddd" in text


def test_staged_guard_masks_a_rejected_ddd_name(tmp_path, monkeypatch, capsys):
    repo = _repo(tmp_path / "repo")
    (repo / "scripts").mkdir()
    allow = repo / "scripts" / "personal_data_allowlist.txt"
    allow.write_text("", encoding="utf-8")
    (repo / "private").mkdir()
    (repo / "private" / "SECRET_DRIVER_123.ddd").write_bytes(b"not a real download")
    subprocess.run(["git", "add", "."], cwd=repo, check=True)

    monkeypatch.setattr(guard, "ROOT", repo)
    monkeypatch.setattr(guard, "ALLOWLIST", allow)
    assert guard.main(["--staged"]) == 1
    output = capsys.readouterr()
    assert "SECRET_DRIVER_123" not in (output.out + output.err)
    assert "private" not in (output.out + output.err)
    assert ".ddd" in output.out


def test_scan_all_rejects_a_tracked_ddd_and_a_real_shaped_number(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "qa@example.invalid"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "QA"], cwd=repo, check=True)
    (repo / "sample.ddd").write_bytes(b"not a real download")
    fake = "I" + "100000123456789"
    (repo / "notes.txt").write_text(f'card = "{fake}"', encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", "add"], cwd=repo, check=True)

    monkeypatch.setattr(guard, "ROOT", repo)
    problems = guard.scan_all(set())
    assert f"real download file tracked: {guard.mask_path('sample.ddd')}" in problems
    assert "real download file tracked: sample.ddd" not in problems
    assert any("notes.txt:1: card-number-like identifier" in p for p in problems)


# ── C01: the only tracked .ddd files are the reviewed anonymised samples ─────

def _c01_tree(tmp_path, *, anonymised=True, sha=None, content=b"SAMPLE"):
    import hashlib
    import json
    c01 = tmp_path / "tests" / "c01"
    (c01 / "samples").mkdir(parents=True)
    (c01 / "samples" / "C01-X.ddd").write_bytes(content)
    entry = {"file": "samples/C01-X.ddd", "anonymised": anonymised,
             "sha256": sha or hashlib.sha256(content).hexdigest()}
    (c01 / "manifest.json").write_text(json.dumps({"samples": [entry]}), encoding="utf-8")
    return c01 / "manifest.json"


def test_a_listed_anonymised_c01_sample_is_admitted(tmp_path):
    manifest = _c01_tree(tmp_path)
    assert guard.reviewed_c01_sample("tests/c01/samples/C01-X.ddd", manifest)


def test_a_c01_sample_that_does_not_match_the_manifest_is_refused(tmp_path):
    rel = "tests/c01/samples/C01-X.ddd"
    assert not guard.reviewed_c01_sample(rel, _c01_tree(tmp_path / "a", sha="0" * 64))
    assert not guard.reviewed_c01_sample(rel, _c01_tree(tmp_path / "b", anonymised=False))
    manifest = _c01_tree(tmp_path / "c")
    (manifest.parent / "samples" / "C01-X.ddd").write_bytes(b"CHANGED")
    assert not guard.reviewed_c01_sample(rel, manifest)


def test_only_the_c01_samples_folder_is_excepted(tmp_path):
    manifest = _c01_tree(tmp_path)
    for rel in ("DDD/C01-X.ddd", "tests/c01/C01-X.ddd", "tests/c01/samples/sub/C01-X.ddd",
                "tests/c01/samples/C01-Y.ddd", "tests/mock_data/C01-X.ddd"):
        assert not guard.reviewed_c01_sample(rel, manifest), rel


def test_the_committed_c01_samples_pass_the_guard():
    import json
    manifest = json.loads((ROOT / "tests" / "c01" / "manifest.json").read_text("utf-8"))
    files = [entry["file"] for entry in manifest["samples"]]
    assert len(files) == 6
    for name in files:
        assert guard.reviewed_c01_sample("tests/c01/" + name)
