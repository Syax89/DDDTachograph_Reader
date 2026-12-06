"""The synthetic VU signer and the injected test roots (C01, path B).

A download signed by ``tests.unit.vu_crypto`` must read "Verified" only with
its own test root given to the parser (``trust_dir``), read as a chain with no
trusted root with the program's ``certs/``, and stop verifying as soon as one
signed byte changes. The signer is checked against the real verifiers: nothing
in the crypto or the parser is replaced.

Synthetic data only.
"""
import os
import struct

import pytest

from app.engine import TachoParser
from core.crypto.vu_signature import verify_vu_download
from core.utils.report_format import (VERDICT_VERIFIED, _parse_state_rows,
                                      integrity_verdict)
from tests.unit import vu_crypto
from tests.unit import vu_synthetic as S


def _parse(data, trust_dir=None):
    return TachoParser.from_bytes(data, name="signed.ddd", trust_dir=trust_dir).parse()


def _speed_section(trep):
    return (trep, [S.record_array(0x12, 64, [struct.pack(">I", S.BASE_TIME - 3600)
                                             + bytes([40] * 60)])])


# ── generation 2 / 2.2 ───────────────────────────────────────────────────────

@pytest.mark.parametrize("curve", sorted(vu_crypto.CURVES))
def test_a_generation_2_download_verifies_on_every_curve(tmp_path, curve):
    identity = vu_crypto.g2_vu_identity(curve)
    data = vu_crypto.g2_vu_download(identity, sections=[_speed_section(0x24)])
    from core.crypto.signature import SignatureValidator
    trust_dir = vu_crypto.write_test_roots(identity, str(tmp_path / "roots"))
    erca_keys = SignatureValidator(certs_dir=trust_dir)._g2_erca_keys()
    report = verify_vu_download(data, erca_keys=erca_keys)
    assert report["msca_to_vu"] is True, report["summary"]
    assert report["root_anchored"] is True, report["summary"]
    assert report["all_treps_valid"] is True, report["summary"]
    assert [t["signature_valid"] for t in report["treps"]] == [True, True]
    assert "unsigned_bytes" not in report


@pytest.mark.parametrize("overview, speed", [(0x21, 0x24), (0x31, 0x34)],
                         ids=["G2", "G2.2"])
def test_a_signed_generation_2_download_is_verified_only_with_its_test_root(tmp_path,
                                                                            overview, speed):
    identity = vu_crypto.g2_vu_identity()
    data = vu_crypto.g2_vu_download(identity, trep_overview=overview,
                                    sections=[_speed_section(speed)])
    trust_dir = vu_crypto.write_test_roots(identity, str(tmp_path / "roots"))

    with_root = _parse(data, trust_dir)
    assert with_root["metadata"]["integrity_check"] == "Verified (VU Chain)"
    assert integrity_verdict(with_root) == VERDICT_VERIFIED
    assert with_root["metadata"]["trust_roots"] == "injected"
    assert "Trusted roots" in dict(_parse_state_rows(with_root["metadata"]))

    public = _parse(data)
    assert public["metadata"]["integrity_check"] == "Unverified (VU — TREP ok, no ERCA anchor)"
    assert integrity_verdict(public) != VERDICT_VERIFIED
    assert "trust_roots" not in public["metadata"]


def test_a_changed_signed_byte_fails_the_generation_2_signature(tmp_path):
    from core.parser.vu_dispatcher import iter_vu_sections
    identity = vu_crypto.g2_vu_identity()
    data = bytearray(vu_crypto.g2_vu_download(identity, sections=[_speed_section(0x24)]))
    trust_dir = vu_crypto.write_test_roots(identity, str(tmp_path / "roots"))
    speed = [sec for sec in iter_vu_sections(bytes(data)) if sec["trep"] == 0x24][0]
    data[speed["records"][0][0] + 9] ^= 0x01            # a speed value
    result = _parse(bytes(data), trust_dir)
    treps = result["signature_verification"]["treps"]
    assert [t["signature_valid"] for t in treps] == [True, False]
    assert integrity_verdict(result) != VERDICT_VERIFIED


def test_another_chains_root_does_not_verify_the_download(tmp_path):
    identity = vu_crypto.g2_vu_identity()
    data = vu_crypto.g2_vu_download(identity)
    other = vu_crypto.write_test_roots(vu_crypto.g2_vu_identity(), str(tmp_path / "other"))
    result = _parse(data, other)
    assert result["signature_verification"]["root_anchored"] is False
    assert integrity_verdict(result) != VERDICT_VERIFIED


def test_re_signing_replaces_the_certificates_and_every_signature(tmp_path):
    first = vu_crypto.g2_vu_identity()
    data = vu_crypto.g2_vu_download(first, sections=[_speed_section(0x24)])
    second = vu_crypto.g2_vu_identity("P-384")
    resigned = vu_crypto.sign_g2_vu(data, second)
    assert first["vu_cert"] not in resigned and second["vu_cert"] in resigned
    trust_dir = vu_crypto.write_test_roots(second, str(tmp_path / "roots"))
    assert _parse(resigned, trust_dir)["metadata"]["integrity_check"] == "Verified (VU Chain)"
    old_root = vu_crypto.write_test_roots(first, str(tmp_path / "old"))
    assert integrity_verdict(_parse(resigned, old_root)) != VERDICT_VERIFIED


def test_a_section_without_a_signature_gets_one():
    identity = vu_crypto.g2_vu_identity()
    unsigned = vu_crypto.g2_vu_download(identity) + S.section(0x24, *_speed_section(0x24)[1])
    signed = vu_crypto.sign_g2_vu(unsigned, identity)
    report = verify_vu_download(signed)
    assert report["all_treps_valid"] is True, report["summary"]


# ── generation 1 ─────────────────────────────────────────────────────────────

def test_a_signed_generation_1_download_is_verified_only_with_its_test_root(tmp_path):
    identity = vu_crypto.g1_vu_identity()
    data = vu_crypto.g1_vu_download(identity)
    trust_dir = vu_crypto.write_test_roots(identity, str(tmp_path / "roots"))

    with_root = _parse(data, trust_dir)
    sv = with_root["signature_verification"]
    assert sv["all_treps_valid"] is True, sv["summary"]
    assert [t["signature_valid"] for t in sv["treps"]] == [True, True]
    assert with_root["metadata"]["integrity_check"] == (
        "Verified (G1 VU chain and TREP signatures)")
    assert integrity_verdict(with_root) == VERDICT_VERIFIED
    assert with_root["metadata"]["trust_roots"] == "injected"

    # With certs/ the real generation-1 ERCA key cannot open the test MSCA
    # certificate (ISO 9796-2 recovery fails), which the validator reports as
    # an invalid chain, as it does for a generation-1 card (master behaviour).
    public = _parse(data)
    assert integrity_verdict(public) != VERDICT_VERIFIED
    assert public["metadata"]["integrity_check"] == "Invalid Certificate Chain"


def test_a_changed_signed_byte_fails_the_generation_1_signature(tmp_path):
    identity = vu_crypto.g1_vu_identity()
    data = bytearray(vu_crypto.g1_vu_download(identity))
    trust_dir = vu_crypto.write_test_roots(identity, str(tmp_path / "roots"))
    data[2 + 388 + 3] ^= 0x01                           # inside the VIN, signed
    result = _parse(bytes(data), trust_dir)
    assert [t["signature_valid"] for t in result["signature_verification"]["treps"]] == [
        False, True]
    assert result["metadata"]["integrity_check"] == "Invalid G1 VU TREP Signature"


def test_the_generation_1_certificates_are_not_signed_data(tmp_path):
    """Annex 1B: the Overview signature starts after the two certificates."""
    identity = vu_crypto.g1_vu_identity()
    data = vu_crypto.g1_vu_download(identity)
    # re-signing with another chain changes the certificates and the signatures
    other = vu_crypto.g1_vu_identity()
    resigned = vu_crypto.sign_g1_vu(data, other)
    assert resigned[2:2 + 388] == other["msca_cert"] + other["vu_cert"]
    trust_dir = vu_crypto.write_test_roots(other, str(tmp_path / "roots"))
    assert integrity_verdict(_parse(resigned, trust_dir)) == VERDICT_VERIFIED


# ── the injected roots ───────────────────────────────────────────────────────

def test_an_embedded_card_is_checked_against_the_same_roots(tmp_path, monkeypatch):
    seen = []
    import app.engine as engine
    original = engine.TachoParser.__init__

    def record(self, *args, **kwargs):
        original(self, *args, **kwargs)
        seen.append(kwargs.get("trust_dir"))

    monkeypatch.setattr(engine.TachoParser, "__init__", record)
    card = struct.pack(">HBH", 0x0501, 0x00, 10) + bytes([0x01]) + bytes(9)
    identity = vu_crypto.g2_vu_identity()
    data = vu_crypto.g2_vu_download(identity) + b"\x76\x06" + card
    trust_dir = vu_crypto.write_test_roots(identity, str(tmp_path / "roots"))
    result = TachoParser.from_bytes(data, trust_dir=trust_dir).parse()
    assert result["metadata"].get("embedded_card_verdicts")
    assert seen == [trust_dir, trust_dir]


def test_the_program_never_injects_roots():
    """The GUI and the command line build TachoParser with a path only."""
    import re
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    for name in ("app/cli.py", "app/gui.py", "app/gui_explorer_load.py"):
        with open(os.path.join(root, name), encoding="utf-8") as handle:
            source = handle.read()
        assert "trust_dir" not in source, name
        assert re.search(r"TachoParser\(", source), name


def test_the_command_line_re_signs_a_whole_file(tmp_path):
    identity = vu_crypto.g2_vu_identity()
    source = tmp_path / "in.ddd"
    source.write_bytes(vu_crypto.g2_vu_download(identity, sections=[_speed_section(0x24)]))
    target, roots = tmp_path / "out.ddd", tmp_path / "roots"
    assert vu_crypto.main([str(source), str(target), str(roots), "--curve", "brainpoolP256r1"]) == 0
    result = TachoParser(str(target), trust_dir=str(roots)).parse()
    assert result["metadata"]["integrity_check"] == "Verified (VU Chain)"
    assert integrity_verdict(TachoParser(str(target)).parse()) != VERDICT_VERIFIED


# ── the "Trusted roots" disclosure in the CLI summary and the window ─────────

@pytest.fixture(scope="module")
def signed_results(tmp_path_factory):
    """One signed G2 download, parsed with its test root and with certs/."""
    identity = vu_crypto.g2_vu_identity()
    data = vu_crypto.g2_vu_download(identity, sections=[_speed_section(0x24)])
    trust_dir = vu_crypto.write_test_roots(
        identity, str(tmp_path_factory.mktemp("roots")))
    return _parse(data, trust_dir), _parse(data)


def _cli_summary(result):
    import io

    from app.cli import print_summary
    out = io.StringIO()
    print_summary(result, file=out)
    return out.getvalue().splitlines()


def test_the_cli_summary_names_injected_roots_and_only_them(signed_results):
    injected, public = signed_results
    lines = _cli_summary(injected)
    trusted = [line for line in lines if line.startswith("Trusted roots:")]
    assert trusted == ["Trusted roots: injected test roots, not ERCA (the verdict "
                       "is not a check against the real ERCA roots)"]
    # Right under the verdict it qualifies.
    assert lines[lines.index(trusted[0]) - 1].startswith("Integrity: Verified")

    assert not any("Trusted roots" in line for line in _cli_summary(public))
    # The default-roots summary is the injected one without that line: the
    # disclosure adds a row, it changes nothing else.
    stripped = dict(injected, metadata={k: v for k, v in injected["metadata"].items()
                                        if k != "trust_roots"})
    assert _cli_summary(stripped) == [line for line in lines if line not in trusted]


@pytest.fixture
def explorer(monkeypatch):
    from tests.unit.test_gui_summary_default import close, new_explorer
    app = new_explorer(monkeypatch)
    try:
        yield app
    finally:
        close(app)


def _window_rows(app, result):
    """File Info dict and overview rows, through the real render path."""
    from tests.unit.test_gui_summary_default import open_file, summary_rows
    open_file(app, result, path="/data/signed.ddd")
    return app._build_file_info(result), summary_rows(app)


def test_the_window_names_injected_roots_and_only_them(explorer, signed_results):
    import app.i18n as i18n
    injected, public = signed_results

    info, rows = _window_rows(explorer, injected)
    assert info[i18n._("Trusted roots")] == "Test roots, not ERCA"
    labels = [row[0] for row in rows]
    status = labels.index(i18n._("  Status"))
    assert labels[status + 1] == i18n._("  Trusted roots")
    assert rows[status + 1][1] == "Test roots, not ERCA"

    info_public, rows_public = _window_rows(explorer, public)
    assert i18n._("Trusted roots") not in info_public
    assert i18n._("  Trusted roots") not in [row[0] for row in rows_public]
    # With certs/ the File Info rows are exactly the injected ones minus the
    # disclosure (same file, so the same keys in the same order).
    assert list(info_public) == [key for key in info if key != i18n._("Trusted roots")]


def test_the_window_disclosure_is_translated(explorer, signed_results):
    import app.i18n as i18n
    injected, _public = signed_results
    _window_rows(explorer, injected)
    try:
        assert i18n.install("it") == "it"
        info = explorer._build_file_info(injected)
        assert info["Radici attendibili"] == "Radici di test, non ERCA"
    finally:
        i18n.install(i18n.DEFAULT_LANGUAGE)
