"""Smoke tests: the whole Workload Management page runs without an error on
a Sheet with nothing in it yet, and on one with only staff and teaching
(every tab renders on each run, so this covers them all)."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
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


@pytest.mark.parametrize("data", ["empty", "staff", "subjects"])
def test_page_runs_with_a_program_and_subject_picked(monkeypatch, data):
    monkeypatch.setenv("WL_HARNESS_DATA", data)
    at = AppTest.from_file(HARNESS, default_timeout=60)
    at.run()
    next(m for m in at.multiselect if m.label == "Program").set_value(["Business"]).run()
    subject = next(s for s in at.selectbox if s.label == "Subject")
    if subject.options:
        subject.set_value(next(o for o in subject.options if "BUSM1047" in o).partition(" ")[0]).run()
    for showing in ("S:AUT", "Y"):
        next(s for s in at.selectbox if s.label == "Showing").set_value(showing).run()
        assert not at.exception, (showing, [e.message for e in at.exception])


def test_a_program_coordinator_adds_shares_and_takes_off_subjects(monkeypatch):
    monkeypatch.setenv("WL_HARNESS_DATA", "subjects")
    at = AppTest.from_file(HARNESS, default_timeout=60)
    at.run()
    next(m for m in at.multiselect if m.label == "Program").set_value(["Arts"]).run()

    def subjects():
        df = at.session_state["wl_data"]["wl_subjects"]
        return dict(zip(df["Code"], df["Programs"]))

    # SPRT1010 is a Business elective: Arts shares it; BUSM1045 is new
    next(m for m in at.multiselect if m.label == "From the subject list").set_value(["SPRT1010"])
    next(t for t in at.text_area if t.label.startswith("Or type or paste")).input("BUSM1045 Marketing Principles")
    next(b for b in at.button if b.label == "Add to Arts").click().run()
    assert not at.exception, [e.message for e in at.exception]
    assert subjects()["SPRT1010"] == "Business; Arts"
    assert subjects()["BUSM1045"] == "Arts"
    assert sum(c == "SPRT1010" for c in at.session_state["wl_data"]["wl_subjects"]["Code"]) == 1

    next(m for m in at.multiselect if m.label == "Subjects").set_value(["SPRT1010"])
    next(b for b in at.button if b.label == "Take off Arts").click().run()
    assert not at.exception, [e.message for e in at.exception]
    assert subjects()["SPRT1010"] == "Business"


def test_suggested_sessionals_can_be_added_to_a_subjects_pool(monkeypatch):
    monkeypatch.setenv("WL_HARNESS_DATA", "subjects")
    at = AppTest.from_file(HARNESS, default_timeout=60)
    at.run()
    subject = next(s for s in at.selectbox if s.label == "Subject")
    subject.set_value("SPRT1010").run()                     # a Business elective
    next(t for t in at.text_input if t.label == "Skills for SPRT1010").input("Sport; Community")
    next(b for b in at.button if b.label == "Save skills").click().run()
    assert not at.exception, [e.message for e in at.exception]
    df = at.session_state["wl_data"]["wl_subjects"]
    assert df.loc[df["Code"] == "SPRT1010", "Skills"].iloc[0] == "Sport; Community"
    # Cas Ng (skills Sport) and Bo Li (home program Business) are suggested; neither is in the pool
    import workload_subjects as wsub
    sug = wsub.suggestions(at.session_state["wl_data"]["wl_staff"], df[df["Code"] == "SPRT1010"].iloc[0].to_dict())
    assert list(sug["Staff"]) == ["Cas Ng", "Bo Li"]
    assert any(b.label.startswith("Add as Approved") for b in at.button)


def test_picking_a_program_narrows_the_subject_lists(monkeypatch):
    monkeypatch.setenv("WL_HARNESS_DATA", "subjects")
    at = AppTest.from_file(HARNESS, default_timeout=60)
    at.run()
    every = next(s for s in at.selectbox if s.label == "Subject").options
    next(m for m in at.multiselect if m.label == "Program").set_value(["Arts"]).run()
    arts = next(s for s in at.selectbox if s.label == "Subject").options
    assert not at.exception, [e.message for e in at.exception]
    assert any(o.startswith("SPRT1010") for o in every)            # a Business-only elective
    assert not any(o.startswith("SPRT1010") for o in arts)
    assert any(o.startswith("BEHV2017") for o in arts) and len(arts) == len(every) - 2   # all-diploma ones stay


def test_timetable_by_subject_adds_a_class_and_assigns_a_teacher(monkeypatch):
    monkeypatch.setenv("WL_HARNESS_DATA", "subjects")
    at = AppTest.from_file(HARNESS, default_timeout=60)
    at.run()
    next(s for s in at.selectbox if s.label == "Subject").set_value("BUSM1047").run()   # Cas Ng is approved
    next(s for s in at.selectbox if s.key == "tt_s_camp_BUSM1047").set_value("Parramatta").run()
    next(m for m in at.multiselect if m.label == "Days and times").set_value(["Mon|8-11am"]).run()
    next(b for b in at.button if b.label == "Add class").click().run()
    assert not at.exception, [e.message for e in at.exception]
    cls = at.session_state["wl_data"]["wl_classes"]
    assert len(cls) == 1 and cls.iloc[0]["Subject"].startswith("BUSM1047") and cls.iloc[0]["Campus"] == "Parramatta"
    assert cls.iloc[0]["Staff"] == "" and cls.iloc[0]["Discipline"] == "Business"

    teacher = next(s for s in at.selectbox if s.label == "Teacher")
    assert teacher.options[0].startswith("Cas Ng · approved")       # qualified people first
    teacher.set_value("Cas Ng").run()
    next(b for b in at.button if b.label == "Assign").click().run()
    assert not at.exception, [e.message for e in at.exception]
    assert at.session_state["wl_data"]["wl_classes"].iloc[0]["Staff"] == "Cas Ng"


def test_timetable_adds_classes_at_several_times_with_parallel_groups(monkeypatch):
    monkeypatch.setenv("WL_HARNESS_DATA", "subjects")
    at = AppTest.from_file(HARNESS, default_timeout=60)
    at.run()
    next(s for s in at.selectbox if s.label == "Subject").set_value("BUSM1047").run()
    next(s for s in at.selectbox if s.key == "tt_s_camp_BUSM1047").set_value("Parramatta").run()
    next(m for m in at.multiselect if m.label == "Days and times").set_value(["Mon|8-11am", "Wed|3-6pm"]).run()
    next(n for n in at.number_input if n.label == "Classes at each time").set_value(2).run()
    teacher = next(s for s in at.selectbox if s.label == "Teacher (optional)")
    assert "free" in teacher.format_func("Cas Ng")                 # "· free n of 2"
    teacher.set_value("Cas Ng").run()
    add = next(b for b in at.button if b.label.startswith("Add"))
    assert add.label == "Add 4 classes"
    add.click().run()
    assert not at.exception, [e.message for e in at.exception]
    cls = at.session_state["wl_data"]["wl_classes"]
    assert len(cls) == 4 and set(zip(cls["Day"], cls["Time"])) == {("Mon", "8-11am"), ("Wed", "3-6pm")}
    # the teacher takes one class at each time; the parallel ones still need a teacher
    assert sorted(cls["Staff"]) == ["", "", "Cas Ng", "Cas Ng"]
    # the parallel classes are told apart, and the form is cleared for the next add
    cls_opts = next(s for s in at.selectbox if s.label == "Class").options
    assert any("class 2" in o for o in cls_opts)
    assert next(m for m in at.multiselect if m.label == "Days and times").value == []


def test_loading_the_colleges_subject_list(monkeypatch):
    monkeypatch.setenv("WL_HARNESS_DATA", "staff")
    at = AppTest.from_file(HARNESS, default_timeout=60)
    at.run()
    next(b for b in at.button if b.label == "Load the subject list").click().run()
    assert not at.exception, [e.message for e in at.exception]
    assert len(at.session_state["wl_data"]["wl_subjects"]) == 63
    next(m for m in at.multiselect if m.label == "Program").set_value(["UPP Applied Policing"]).run()
    opts = next(s for s in at.selectbox if s.label == "Subject").options
    assert sorted(o[:8] for o in opts) == ["GEDU0018", "LANG0054"]          # UPP isn't a diploma: no electives
    next(m for m in at.multiselect if m.label == "Program").set_value(["Science"]).run()
    opts = next(s for s in at.selectbox if s.label == "Subject").options
    assert len(opts) == 6 + 3 and any(o.startswith("BEHV2017") for o in opts)   # core + GEDU1001 + electives


def test_the_excel_download_is_offered(monkeypatch):
    monkeypatch.setenv("WL_HARNESS_DATA", "subjects")
    at = AppTest.from_file(HARNESS, default_timeout=60)
    at.run()
    assert not at.exception
    assert any(getattr(e, "label", "") == "Download as Excel" for e in at.sidebar.get("download_button"))


def test_timetable_offers_people_by_their_availability(monkeypatch):
    import workload_store as wstore
    monkeypatch.setenv("WL_HARNESS_DATA", "subjects")
    at = AppTest.from_file(HARNESS, default_timeout=60)
    at.run()
    next(s for s in at.selectbox if s.label == "Year").set_value("27").run()
    next(s for s in at.selectbox if s.label == "Showing").set_value("S:SUM").run()
    # Bo Li (not on BUSM1047's list) is free Monday 8-11am all of 27 SUM; Ana Lee only entered 27 AUT
    av = [{"Staff": "Bo Li", "Session": "27 SUM", "Block": "All", "Mon 8-11am": "TRUE"},
          {"Staff": "Ana Lee", "Session": "27 AUT", "Block": "All", "Mon 8-11am": "TRUE"}]
    at.session_state["wl_data"]["wl_availability"] = pd.DataFrame(
        [{c: {"ID": wstore.new_id(), **d}.get(c, "") for c in wstore.AVAILABILITY.all_columns} for d in av])
    next(s for s in at.selectbox if s.label == "Subject").set_value("BUSM1047").run()
    next(s for s in at.selectbox if s.key == "tt_s_camp_BUSM1047").set_value("Parramatta").run()
    times = next(m for m in at.multiselect if m.label == "Days and times")
    assert times.format_func("Mon|8-11am").endswith("· 1 free (0 on the subject list)")
    assert times.format_func("Tue|8-11am").endswith("· 0 free")
    times.set_value(["Mon|8-11am"]).run()
    assert not at.exception, [e.message for e in at.exception]
    teacher = next(s for s in at.selectbox if s.label == "Teacher (optional)")
    assert teacher.options[1] == "Bo Li"                               # free, so first, with nothing after the name
    assert "availability only for 27 AUT" in teacher.format_func("Ana Lee")


def test_a_class_list_group_is_assigned_as_one(monkeypatch):
    import workload_store as wstore
    monkeypatch.setenv("WL_HARNESS_DATA", "subjects")
    at = AppTest.from_file(HARNESS, default_timeout=60)
    at.run()
    next(s for s in at.selectbox if s.label == "Year").set_value("27").run()
    next(s for s in at.selectbox if s.label == "Showing").set_value("S:AUT").run()
    # group WK 01 from the College's class list, in each Autumn block: Mon, Tue, Thu 8-11am at Parramatta
    rows = [{"ID": wstore.new_id(), "Session": "27 AUT", "Block": b, "Day": d, "Time": "8-11am",
             "Campus": "Parramatta", "Discipline": "Business", "Subject": "BUSM1047 The World of Sport Business",
             "DI hrs/wk": h, "Ref": f"BUSM1047_AB{b}_2027_PC_-_1 WK 01-P{n}"}
            for b in ("1", "2", "3", "4") for n, d, h in ((1, "Mon", "3"), (2, "Tue", "3"), (3, "Thu", "2.25"))]
    at.session_state["wl_data"]["wl_classes"] = pd.DataFrame(
        [{c: r.get(c, "") for c in wstore.CLASSES.all_columns} for r in rows])
    next(s for s in at.selectbox if s.label == "Subject").set_value("BUSM1047").run()
    assert not at.exception, [e.message for e in at.exception]
    pick = next(s for s in at.selectbox if s.label == "Class")
    assert len(pick.options) == 1                                    # one group, not three classes
    assert pick.options[0].startswith("Mon, Tue, Thu 8-11am · Parramatta · WK 01 · needs a teacher")
    next(s for s in at.selectbox if s.label == "Teacher").set_value("Cas Ng").run()
    next(b for b in at.button if b.label == "Assign").click().run()
    assert not at.exception, [e.message for e in at.exception]
    cls = at.session_state["wl_data"]["wl_classes"]
    taught = cls[cls["Staff"] == "Cas Ng"]
    assert len(taught) == 3 and taught["Block"].nunique() == 1        # the whole group, in that block only
