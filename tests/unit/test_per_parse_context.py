"""One context per parse (S04).

* A card embedded in a vehicle-unit download is parsed from memory: its bytes
  (personal data) are never written to a temporary file.
* The shared decoder registry is not rebuilt by that nested parse.
* Decoder failures are counted per parse: the nested parse and a parse on
  another thread no longer reset the count of the parse that is running.
* ``TachoParser.from_bytes`` gives the same results as a parse of the file.

Synthetic data only.
"""
import logging
import struct
import tempfile
import threading

import pytest

import core.utils.logger as logger_module
from app.engine import TachoParser
from core.registry.registry import DecoderRegistry
from tests.unit import vu_synthetic as S

TIME = S.BASE_TIME


def _stap(tag, dtype, value):
    return struct.pack(">HBH", tag, dtype, len(value)) + value


def _card_image():
    ident = bytes([0x01, 0x00, 0x00]) + bytes(7)
    events = b"".join(bytes([0x05]) + struct.pack(">II", begin, begin + 600)
                      + bytes([0x1A, 0x01]) + b"ZZ999ZZ".ljust(13, b" ")
                      for begin in (TIME - 7200, TIME - 3600))
    return _stap(0x0501, 0x00, ident) + _stap(0x0502, 0x00, events)


def _vu_with_embedded_card():
    return (S.section(0x31, S.record_array(0x0A, 17, [S.VIN.encode("ascii")]),
                      S.signature_record())
            + b"\x76\x06" + _card_image()
            + b"\x76\x24"
            + S.record_array(0x12, 64, [struct.pack(">I", TIME) + bytes(60)])
            + S.signature_record())


def _no_temporary_files(monkeypatch):
    def refuse(*_args, **_kwargs):
        raise AssertionError("a temporary file was created")
    for name in ("NamedTemporaryFile", "mkstemp", "TemporaryFile", "mkdtemp"):
        monkeypatch.setattr(tempfile, name, refuse)


# ── the embedded card ────────────────────────────────────────────────────────

def test_an_embedded_card_is_parsed_without_a_temporary_file(tmp_path, monkeypatch):
    path = tmp_path / "vu.ddd"
    path.write_bytes(_vu_with_embedded_card())
    _no_temporary_files(monkeypatch)
    result = TachoParser(str(path)).parse()
    section = result["metadata"]["vu_card_download_sections"][0]
    assert section["plain_card_parse"] == "ok"
    verdicts = result["metadata"]["embedded_card_verdicts"]
    assert len(verdicts) == 1 and verdicts[0]["bytes"] == len(_card_image())
    # the card's records reached the vehicle-unit result
    assert len(result["events"]) >= 2


def test_the_nested_parse_keeps_the_shared_registry(tmp_path, monkeypatch):
    path = tmp_path / "vu.ddd"
    path.write_bytes(_vu_with_embedded_card())
    registry = DecoderRegistry.instance()
    rebuilt = []
    monkeypatch.setattr(DecoderRegistry, "reset_instance",
                        classmethod(lambda cls: rebuilt.append(True)))
    result = TachoParser(str(path)).parse()
    assert result["metadata"]["embedded_card_verdicts"]
    assert not rebuilt
    assert DecoderRegistry.instance() is registry


# ── decoder failures, per parse ──────────────────────────────────────────────

def test_the_embedded_card_does_not_reset_the_vehicle_units_failures(tmp_path, monkeypatch):
    """Before, the nested parse reset the shared counter: the failures the
    vehicle unit had logged until then were lost from its count."""
    path = tmp_path / "vu.ddd"
    path.write_bytes(_vu_with_embedded_card())
    log = logger_module.get_logger()
    original = TachoParser._mark_last_recorded_day

    def log_two_failures(self):
        if self.is_vu:
            log.debug("synthetic outer decode failed (1)")
            log.debug("synthetic outer decode failed (2)")
        return original(self)

    monkeypatch.setattr(TachoParser, "_mark_last_recorded_day", log_two_failures)
    result = TachoParser(str(path)).parse()
    assert result["metadata"]["embedded_card_verdicts"]
    failures = result["metadata"]["decoder_failures"]
    assert "synthetic outer decode failed (1)" in failures
    assert "synthetic outer decode failed (2)" in failures
    assert result["metadata"]["decoder_failure_count"] >= 2


def test_a_nested_tally_is_added_to_the_outer_one():
    log = logger_module.get_logger()
    outer = logger_module.begin_failure_tally()
    try:
        log.debug("outer failed")
        inner = logger_module.begin_failure_tally()
        try:
            log.debug("inner failed")
            assert logger_module.decoder_failure_count() == 1
            assert logger_module.decoder_failures() == ["inner failed"]
        finally:
            logger_module.end_failure_tally(inner)
        assert logger_module.decoder_failure_count() == 2
        assert logger_module.decoder_failures() == ["outer failed", "inner failed"]
    finally:
        logger_module.end_failure_tally(outer)


def test_parses_on_two_threads_count_their_own_failures():
    log = logger_module.get_logger()
    both_counting = threading.Barrier(2)
    seen = {}

    def parse(name, failures):
        token = logger_module.begin_failure_tally()
        try:
            both_counting.wait()
            for i in range(failures):
                log.debug("%s decode failed %d", name, i)
            both_counting.wait()
            seen[name] = (logger_module.decoder_failure_count(),
                          logger_module.decoder_failures())
        finally:
            logger_module.end_failure_tally(token)

    threads = [threading.Thread(target=parse, args=("a", 3)),
               threading.Thread(target=parse, args=("b", 5))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert seen["a"][0] == 3 and all(m.startswith("a ") for m in seen["a"][1])
    assert seen["b"][0] == 5 and all(m.startswith("b ") for m in seen["b"][1])


def test_outside_a_parse_the_shared_counter_still_counts():
    logger_module.reset_decoder_failures()
    logging.getLogger("ddd_tacho")
    logger_module.get_logger().debug("standalone decode failed")
    assert logger_module.decoder_failure_count() == 1
    logger_module.reset_decoder_failures()


# ── from_bytes ───────────────────────────────────────────────────────────────

def _comparable(result):
    result = dict(result)
    meta = dict(result.pop("metadata"))
    meta.pop("filename", None)
    meta.pop("parsed_at", None)
    result.pop("generations", None)
    return repr(sorted((k, repr(v)) for k, v in result.items())), repr(sorted(
        (k, repr(v)) for k, v in meta.items()))


@pytest.mark.parametrize("data", [_vu_with_embedded_card(), _card_image()],
                         ids=["vu", "card"])
def test_from_bytes_gives_the_results_of_the_file(tmp_path, data):
    path = tmp_path / "sample.ddd"
    path.write_bytes(data)
    from_file = TachoParser(str(path)).parse()
    from_memory = TachoParser.from_bytes(data, name="sample.ddd").parse()
    assert from_memory["metadata"]["filename"] == "sample.ddd"
    assert from_memory["metadata"]["file_size_bytes"] == len(data)
    assert _comparable(from_memory) == _comparable(from_file)


def test_from_bytes_reads_no_file(monkeypatch):
    import builtins
    real_open = builtins.open

    def no_ddd(path, *args, **kwargs):
        assert not str(path).endswith(".ddd"), "a .ddd file was opened"
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", no_ddd)
    _no_temporary_files(monkeypatch)
    result = TachoParser.from_bytes(_card_image(), name="nowhere.ddd").parse()
    assert result["metadata"]["integrity_check"] != "File Not Found"
    assert len(result["events"]) == 2


def test_from_bytes_keeps_the_input_limits():
    from app.engine import MAX_CARD_FILE_BYTES
    result = TachoParser.from_bytes(b"\x05" * (MAX_CARD_FILE_BYTES + 1)).parse()
    assert result["metadata"]["parse_error"]["code"] == "file_too_large"
    assert TachoParser.from_bytes(b"").parse()["metadata"]["parse_error"]["code"] == "empty_file"


def test_the_embedded_card_parsed_from_memory_shares_its_files_budget(tmp_path):
    """The nested parse charges the vehicle unit's decoded-size budget (S05)."""
    from core.utils import decode_budget
    path = tmp_path / "vu.ddd"
    path.write_bytes(_vu_with_embedded_card())
    budget, token = decode_budget.begin()
    try:
        before = []
        original = TachoParser._parse_card_bytes

        def measure(self, chunk):
            before.append(budget.card_used)
            return original(self, chunk)

        TachoParser._parse_card_bytes = measure
        try:
            result = TachoParser(str(path)).parse()
        finally:
            TachoParser._parse_card_bytes = original
    finally:
        decode_budget.end(token)
    assert result["metadata"]["embedded_card_verdicts"]
    assert before and budget.card_used > before[0]
