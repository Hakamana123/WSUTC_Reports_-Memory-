"""Smoke tests: the whole Workload Management page runs without an error on
a Sheet with nothing in it yet, and on one with only staff and teaching
(every tab renders on each run, so this covers them all)."""

from __future__ import annotations

from pathlib import Path

import pytest

AppTest = pytest.importorskip("streamlit.testing.v1").AppTest
HARNESS = str(Path(__file__).with_name("workload_page_harness.py"))


@pytest.mark.parametrize("data", ["empty", "staff"])
@pytest.mark.parametrize("view", ["Block", "Session", "Year"])
@pytest.mark.parametrize("year", [None, "27"])
def test_page_runs(monkeypatch, data, view, year):
    monkeypatch.setenv("WL_HARNESS_DATA", data)
    at = AppTest.from_file(HARNESS, default_timeout=60)
    at.session_state["dash_view"] = view
    at.run()
    if year:
        next(s for s in at.selectbox if s.label == "Year").set_value(year).run()
    assert not at.exception, [e.message for e in at.exception]
