"""Runs the Workload Management page on in-memory tables (no Google Sheet,
no password), for tests/test_workload_page.py. WL_HARNESS_DATA = "empty"
(nothing saved yet), "staff" (staff and teaching only, as on a Sheet from
before the Timetable) or "subjects" (that, plus the published electives and
a sessional pool)."""

import importlib
import os
import runpy
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO), str(REPO / "tests")]

import pandas as pd  # noqa: E402
import streamlit as st  # noqa: E402

st.session_state["_authed"] = True
importlib.reload = lambda m: m          # keep the backend patch below

import workload_store as wstore  # noqa: E402
from test_store import FakeBackend  # noqa: E402


def _tables():
    out = {t: FakeBackend() for t in wstore.TABLES}
    out[wstore.LOG_NAME] = FakeBackend()
    if os.environ.get("WL_HARNESS_DATA") in ("staff", "subjects"):
        out["wl_staff"].write_all(wstore.STAFF.all_columns, [
            [{"ID": wstore.new_id(), **d}.get(c, "") for c in wstore.STAFF.all_columns] for d in (
                {"Staff": "Ana Lee", "Employee No": "1", "Role": "Teacher (Ongoing)", "FTE": "1", "Supervisor": "Pat",
                 "Home discipline": "Business", "Active": "TRUE"},
                {"Staff": "Cas Ng", "Employee No": "2", "Role": "Teacher (Casual)", "FTE": "1", "Supervisor": "Pat",
                 "Home discipline": "Arts", "Campuses": "Parramatta", "Skills": "Sport; Marketing", "Active": "TRUE"},
                {"Staff": "Bo Li", "Employee No": "3", "Role": "Teacher (Casual)", "FTE": "1", "Supervisor": "Pat",
                 "Home discipline": "Business", "Active": "TRUE"})])
        out["wl_allocations"].write_all(wstore.ALLOCATIONS.all_columns, [
            [wstore.new_id(), "Ana Lee", "27 AUT", "1", "Business", "BUSM1047", "1", "16", "", "", ""],
            [wstore.new_id(), "Cas Ng", "26 SUM", "All", "Arts", "Stats", "1", "8", "", "", ""]])
    if os.environ.get("WL_HARNESS_DATA") == "subjects":
        import workload_subjects as wsub
        def rows(table, dicts):
            return [[d.get(c, "") for c in table.all_columns] for d in ({"ID": wstore.new_id(), **d} for d in dicts)]

        out["wl_subjects"].write_all(wstore.SUBJECTS.all_columns, rows(
            wstore.SUBJECTS, wsub.seed_rows(pd.DataFrame(columns=wstore.SUBJECTS.columns))))
        out["wl_subject_staff"].write_all(wstore.POOL.all_columns, rows(
            wstore.POOL, [{"Staff": "Cas Ng", "Code": "BUSM1047", "Status": "Approved"}]))
    return out


if "_harness_tables" not in st.session_state:
    st.session_state["_harness_tables"] = _tables()
wstore.backends_from_secrets = lambda secrets: st.session_state["_harness_tables"]
st.cache_resource.clear()      # the page caches its Sheet connection; each test brings its own tables
runpy.run_path(str(REPO / "pages" / "2_Workload_Management.py"), run_name="__main__")
