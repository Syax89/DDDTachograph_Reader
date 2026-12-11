"""P-5 parity: the window shows exactly the 561 results of ``cli --json --rules``.

For every synthetic sample (the cause scenarios of the core's tests, plus the
two weeks of ``regulation_561_samples.py``), on a generated mock card, and for
every transport type (not specified, goods, passenger):

* the CLI runs for real (``app.cli.main`` with ``--json FILE --rules
  [--transport]``), on a parser that returns the sample;
* the window opens the same sample, clicks Daily Activities and, for the goods
  and passenger runs, chooses the type in its menu (the worker-thread path);
* the results on screen — read row by row from the table, each checked
  against its cell and its panel — are the CLI's findings, one for one, with
  the same rule, period, status and causes (``reasons``); the KPI cards hold
  the CLI's two totals;
* :func:`app.gui_regulation.results`, the pure function the load thread runs,
  gives the same list without a window.

Synthetic data only; the mocks are generated, never real downloads.
"""
import copy
import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("tkinter")

import tkinter as tk

import app.cli as cli
import app.engine as engine
import app.gui as gui
import app.gui_regulation as reg
from app.i18n import _
from tests.unit import regulation_561_samples as samples
from tests.unit.test_regulation_561_reasons import SCENARIOS
from tests.unit.gui_wait import wait_for_daily_summary  # noqa: E402

MOCK = Path(__file__).resolve().parents[1] / "mock_data" / "mock_g1_card.ddd"
TRANSPORTS = (None, "goods", "passenger")
FIELDS = ("rule", "start", "end", "status", "reasons")

SAMPLES = {name: (data["activities"], data.get("specific_conditions") or [], samples.place_data(data))
           for name, (data, _transport, _codes) in SCENARIOS.items()}
SAMPLES["fleet_week"] = (samples.FLEET_WEEK, [], {})
SAMPLES["to_check_week"] = (samples.TO_CHECK_WEEK, [], {})

_parsed: dict = {}


def _sample(name):
    if not MOCK.is_file():
        pytest.skip("mock_g1_card.ddd is not generated")
    if "mock" not in _parsed:
        _parsed["mock"] = engine.TachoParser(str(MOCK)).parse()
    days, conditions, places = SAMPLES[name]
    return samples.card(_parsed["mock"], days, conditions, places)


def _key(finding):
    return tuple(json.dumps(finding.get(field), sort_keys=True) for field in FIELDS)


def _cli(data, transport, monkeypatch, tmp_path):
    """``cli --json FILE --rules [--transport T]`` on *data*: its 561 report."""
    class Parser:
        def __init__(self, _path):
            pass

        def parse(self):
            return copy.deepcopy(data)
    monkeypatch.setattr(engine, "TachoParser", Parser)
    source = tmp_path / "sample.ddd"
    source.write_bytes(b"\x00")
    target = tmp_path / f"out-{transport}.json"
    argv = ["tacho-cli", str(source), "--json", str(target), "--rules", "-q"]
    if transport:
        argv += ["--transport", transport]
    monkeypatch.setattr(sys, "argv", argv)
    try:
        cli.main()
    except SystemExit as exc:
        assert not exc.code, exc.code
    return json.loads(target.read_text(encoding="utf-8"))["regulation_561"]


@pytest.fixture(scope="module")
def explorer():
    class Quiet:
        def __getattr__(self, _name):
            return lambda *a, **k: None
    saved = gui.messagebox
    gui.messagebox = Quiet()
    try:
        app = gui.TachoExplorer()
    except tk.TclError:
        gui.messagebox = saved
        pytest.skip("no display available")
    try:
        yield app
    finally:
        gui.messagebox = saved
        try:
            for after_id in app.tk.call("after", "info"):
                app.tk.call("after", "cancel", after_id)
            app.destroy()
        except tk.TclError:
            pass


def _daily_node(app):
    stack = list(app.tree.get_children(""))
    while stack:
        iid = stack.pop(0)
        payload = app._payloads.get(iid)
        if payload and payload[0] == "__daily_summary__":
            return iid
        stack[0:0] = app.tree.get_children(iid)
    raise AssertionError("no Daily Activities node")


def _choose(app, transport):
    menu = app._transport_menu
    menu.current(reg.TRANSPORTS.index(transport))
    menu.event_generate("<<ComboboxSelected>>")
    end = time.monotonic() + 20
    while True:
        app.update()
        menu = app.__dict__.get("_transport_menu")
        if (transport in app._regulation["reports"] and menu is not None
                and "disabled" not in menu.state()
                and menu.get() == reg.transport_names()[reg.TRANSPORTS.index(transport)]):
            return
        assert time.monotonic() < end, "the analysis did not come back"
        time.sleep(0.02)


def _on_screen(app):
    """The results the window shows, row by row, checked against cell and panel."""
    col = list(app.table._cols).index(reg.column_title())
    rows = app._regulation_rows
    found_all = []
    for iid in app.table.tv.get_children(""):
        values = list(app.table.tv.item(iid, "values"))
        tags = app.table.tv.item(iid, "tags")
        if "total" in tags or "separator" in tags:
            continue
        found = rows.get(app.table.row_key(iid)) or []
        assert values[col] == reg.cell_text(found), values[0]
        if found:
            app.table.tv.selection_set(iid)
            app.update()
            text = app._regulation_text.get("1.0", "end-1c")
            for finding in found:
                assert reg.panel_title(finding) in text
            note = app._judgment_note
            assert note.master is app.table and note.winfo_ismapped()
            assert note.text.cget("text") == reg.notice()
        found_all.extend(found)
    return found_all


def _kpis(app):
    values = {}
    for card in app._kpi_frame.winfo_children():
        labels = [w for w in card.winfo_children() if isinstance(w, tk.Label)]
        if len(labels) >= 2:
            values[labels[0].cget("text")] = labels[1].cget("text")
    return values


@pytest.mark.parametrize("name", sorted(SAMPLES))
def test_the_window_shows_the_cli_results(name, explorer, monkeypatch, tmp_path):
    data = _sample(name)
    expected = {transport: _cli(data, transport, monkeypatch, tmp_path)
                for transport in TRANSPORTS}
    monkeypatch.undo()

    explorer._parse_done(data, f"/tmp/{name}.ddd")
    explorer.update()
    explorer.tree.selection_set(_daily_node(explorer))
    explorer._on_tree_select(SimpleNamespace())
    explorer.update()
    wait_for_daily_summary(explorer)
    assert explorer._transport_menu.get() == _("Not specified")

    for transport in TRANSPORTS:
        if transport is not None:
            _choose(explorer, transport)
        report = expected[transport]
        assert report["status"] == "analysed"
        shown = _on_screen(explorer)
        assert sorted(map(_key, shown)) == sorted(map(_key, report["findings"])), transport
        infringements, to_check = reg.card_titles()
        cards = _kpis(explorer)
        assert cards[infringements] == str(report["summary"]["infringements"])
        assert cards[to_check] == str(report["summary"]["indeterminate"])
        # The pure function (no window) gives the same list.
        assert sorted(map(_key, reg.results(data, transport))) == \
            sorted(map(_key, report["findings"]))


def test_the_samples_reach_both_statuses_and_every_cause():
    """The parity above is not vacuous: infringements, to be checked, W1–W9."""
    statuses, causes = set(), set()
    for name in SAMPLES:
        for transport in TRANSPORTS:
            for result in reg.results(_sample(name), transport):
                statuses.add(result["status"])
                causes.update(result["reasons"])
    assert statuses == {reg.INFRINGEMENT, reg.TO_BE_CHECKED}
    assert causes == set(reg.r561.REASONS)


def test_a_vehicle_unit_has_no_results_in_the_cli_either(monkeypatch, tmp_path):
    vu = Path(__file__).resolve().parents[1] / "mock_data" / "mock_g2_vu.ddd"
    if not vu.is_file():
        pytest.skip("mock_g2_vu.ddd is not generated")
    data = samples.vehicle_unit(engine.TachoParser(str(vu)).parse(), samples.FLEET_WEEK)
    report = _cli(data, None, monkeypatch, tmp_path)
    assert report["status"] == "not_applicable" and report["findings"] == []
    assert reg.results(data) == []
