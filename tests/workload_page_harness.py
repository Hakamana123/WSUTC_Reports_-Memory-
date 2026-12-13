"""Runs the Workload Management page on in-memory tables (no Google Sheet,
no password), for tests/test_workload_page.py. WL_HARNESS_DATA = "empty"
(nothing saved yet) or "staff" (staff and teaching only, as on a Sheet from
before the Timetable)."""

import importlib
import os
import runpy
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO), str(REPO / "tests")]

import streamlit as st  # noqa: E402

st.session_state["_authed"] = True
importlib.reload = lambda m: m          # keep the backend patch below

import workload_store as wstore  # noqa: E402
from test_store import FakeBackend  # noqa: E402


def _tables():
    out = {t: FakeBackend() for t in wstore.TABLES}
    out[wstore.LOG_NAME] = FakeBackend()
    if os.environ.get("WL_HARNESS_DATA") == "staff":
        out["wl_staff"].write_all(wstore.STAFF.all_columns, [
            [wstore.new_id(), "Ana Lee", "1", "Teacher (Ongoing)", "1", "Pat", "Business", "TRUE", "", "", ""],
            [wstore.new_id(), "Cas Ng", "2", "Teacher (Casual)", "1", "Pat", "Arts", "TRUE", "", "", ""]])
        out["wl_allocations"].write_all(wstore.ALLOCATIONS.all_columns, [
            [wstore.new_id(), "Ana Lee", "27 AUT", "1", "Business", "BUSM1047", "1", "16", "", "", ""],
            [wstore.new_id(), "Cas Ng", "26 SUM", "All", "Arts", "Stats", "1", "8", "", "", ""]])
    return out


if "_harness_tables" not in st.session_state:
    st.session_state["_harness_tables"] = _tables()
wstore.backends_from_secrets = lambda secrets: st.session_state["_harness_tables"]
runpy.run_path(str(REPO / "pages" / "2_Workload_Management.py"), run_name="__main__")
