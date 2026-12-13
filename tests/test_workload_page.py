"""Smoke tests: the whole Workload Management page runs without an error on
a Sheet with nothing in it yet, and on one with only staff and teaching
(every tab renders on each run, so this covers them all)."""

from __future__ import annotations

from pathlib import Path

import pytest

AppTest = pytest.importorskip("streamlit.testing.v1").AppTest
HARNESS = str(Path(__file__).with_name("workload_page_harness.py"))


@pytest.mark.parametrize("data", ["empty", "staff"])
@pytest.mark.parametrize("showing", [None, "S:AUT", "S:SUM", "Y"])     # None: the block it opens on
@pytest.mark.parametrize("year", [None, "27"])
def test_page_runs(monkeypatch, data, showing, year):
    monkeypatch.setenv("WL_HARNESS_DATA", data)
    at = AppTest.from_file(HARNESS, default_timeout=60)
    at.run()
    if year:
        next(s for s in at.selectbox if s.label == "Year").set_value(year).run()
    if showing:
        next(s for s in at.selectbox if s.label == "Showing").set_value(showing).run()
    assert not at.exception, [e.message for e in at.exception]
    assert not [s for s in at.sidebar.selectbox if s.label in ("Year", "Showing")]      # filters live at the top
