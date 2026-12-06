"""C01 samples: anonymised derivatives of real downloads, re-signed with test chains.

Each sample in ``tests/c01/manifest.json`` must:

* be the exact file the manifest records (SHA-256, size);
* read the manifest's verdict with its own test roots (``roots/<code>``,
  injected through ``trust_dir``): every sample verifies there;
* read the manifest's verdict with the program's ``certs/``: never verified,
  because the test chains are not anchored to the real ERCA roots.

The samples carry no real certificate, signature or personal value (DDD QA
anonymised them and the reviewer approved them; see the manifest).
"""
import hashlib
import json
from pathlib import Path

import pytest

from app.engine import TachoParser
from core.utils.report_format import VERDICT_VERIFIED, integrity_verdict

C01 = Path(__file__).resolve().parents[2] / "tests" / "c01"
MANIFEST = json.loads((C01 / "manifest.json").read_text(encoding="utf-8"))
SAMPLES = MANIFEST["samples"]
IDS = [sample["code"] for sample in SAMPLES]


def _parse(sample, trust_dir=None):
    data = (C01 / sample["file"]).read_bytes()
    return TachoParser.from_bytes(data, name=Path(sample["file"]).name,
                                  trust_dir=trust_dir).parse()


def test_the_set_covers_every_generation_and_kind():
    kinds = {(s["generation"].split()[0], s["type"]) for s in SAMPLES}
    assert kinds == {("G1", "driver_card"), ("G1", "vehicle_unit"),
                     ("G2", "driver_card"), ("G2", "vehicle_unit"),
                     ("G2.2", "vehicle_unit")}
    assert len(SAMPLES) == 6
    assert all(s["anonymised"] is True for s in SAMPLES)


def test_the_manifest_publishes_no_anonymisation_offset():
    text = json.dumps(MANIFEST)
    assert "shift_days" not in text
    for sample in SAMPLES:
        assert sample["odometer_check"]["offset"] == "not published"
        assert sample["date_check"]["shift"] == "not published"


@pytest.mark.parametrize("sample", SAMPLES, ids=IDS)
def test_the_sample_is_the_file_the_manifest_records(sample):
    data = (C01 / sample["file"]).read_bytes()
    assert len(data) == sample["bytes"]
    assert hashlib.sha256(data).hexdigest() == sample["sha256"]
    roots = C01 / sample["roots"]
    assert sorted(p.name for p in roots.iterdir()) == sample["roots_files"]


@pytest.mark.parametrize("sample", SAMPLES, ids=IDS)
def test_the_sample_verifies_with_its_test_roots(sample):
    result = _parse(sample, str(C01 / sample["roots"]))
    expected = sample["expected"]["test_roots"]
    assert result["metadata"]["integrity_check"] == expected["integrity_check"]
    assert integrity_verdict(result) == expected["verdict"] == VERDICT_VERIFIED
    assert result["metadata"]["trust_roots"] == "injected"
    assert result["metadata"]["origin"] == sample["type"]


@pytest.mark.parametrize("sample", SAMPLES, ids=IDS)
def test_the_sample_never_verifies_with_the_real_roots(sample):
    result = _parse(sample)
    expected = sample["expected"]["default_roots"]
    assert result["metadata"]["integrity_check"] == expected["integrity_check"]
    assert integrity_verdict(result) == expected["verdict"] != VERDICT_VERIFIED
    assert "trust_roots" not in result["metadata"]
