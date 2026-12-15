"""Tests for the timetable (workload_timetable)."""

from __future__ import annotations

import pandas as pd

import workload_availability as av
import workload_config as cfg
import workload_rules as rules
import workload_store as wstore
import workload_timetable as tt
from workload_store import AVAILABILITY, CLASSES

S = "27 AUT"
MON_AM = "Mon 8-11am"


def classes(*rows) -> pd.DataFrame:
    base = {"Session": S, "Block": "1", "Day": "Mon", "Time": "8-11am", "Campus": "Campus A",
            "Discipline": "Business", "Subject": "Stats", "DI hrs/wk": "", "Notes": "", "Staff": ""}
    return pd.DataFrame([{"ID": wstore.new_id(), **base, **r} for r in rows]).reindex(
        columns=CLASSES.all_columns, fill_value="")


def avail(*people) -> pd.DataFrame:
    """(name, [slots], campuses)"""
    out = [{"ID": wstore.new_id(), "Staff": n, "Session": S, "Block": "All", "Campuses": camp,
            **{s: "TRUE" if s in ticks else "FALSE" for s in cfg.AVAILABILITY_SLOTS}} for n, ticks, camp in people]
    return pd.DataFrame(out).reindex(columns=AVAILABILITY.all_columns, fill_value="")


def test_year_blocks_in_calendar_order():
    b = tt.year_blocks("27")
    assert [x["Label"] for x in b] == rules.grid_labels()
    assert b[0] == {"Session": "27 SUM", "Block": "2", "Label": "SU2", "Name": "Summer block 2 (Jan)"}
    assert b[-1]["Session"] == "27 SUM" and b[-1]["Block"] == "1"


def test_class_hours_default_to_one_slot():
    c = classes({"Staff": "Ana"}, {"Staff": "Ben", "DI hrs/wk": "2"}, {"Subject": "Unassigned"})
    a = tt.as_allocations(c)
    assert list(a["Staff"]) == ["Ana", "Ben"]                 # unassigned classes don't count
    assert list(a["DI hrs/wk"]) == [f"{cfg.CLASS_HOURS:g}", "2"]
    assert set(a["Classes"]) == {"1"}


def test_slot_people_statuses():
    c = classes({"Staff": "Ana", "Campus": "Campus B"})       # Ana teaches Mon 8-11 at B
    resp, _ = av.responses(avail(("Ana", [MON_AM], ""), ("Ben", [MON_AM], "Campus A"),
                                 ("Cy", [MON_AM], "Campus B"), ("Di", [], "")), S, block="1")
    people = tt.slot_people(c, resp, ["Ana", "Ben", "Cy", "Di", "Ed"], "Mon", "8-11am", "Campus A")
    status = dict(zip(people["Staff"], people["Status"]))
    assert status == {"Ana": tt.TEACHING, "Ben": tt.AVAILABLE, "Cy": tt.OTHER_CAMPUS,
                      "Di": tt.UNAVAILABLE, "Ed": tt.UNKNOWN}
    assert list(people["Staff"])[0] == "Ben"                   # available people first
    assert "Stats (Campus B)" in people.set_index("Staff").at["Ana", "Teaching"]


def test_slot_grid_counts_classes_unassigned_and_free():
    c = classes({"Staff": "Ana"}, {"Subject": "Biology"}, {"Day": "Tue", "Campus": "Campus B"})
    resp, _ = av.responses(avail(("Ana", [MON_AM], ""), ("Ben", [MON_AM], "")), S, block="1")
    g = tt.slot_grid(c, resp, ["Ana", "Ben"], "Campus A").set_index(["Day", "Period"])
    assert g.loc[("Mon", "8-11am")].tolist() == [2, 1, 1]      # 2 classes, 1 needs a teacher, Ben free
    assert g.loc[("Tue", "8-11am"), "Classes"] == 0            # the Tuesday class is at Campus B
    assert tt.slot_grid(c, resp, ["Ana", "Ben"], None).set_index(["Day", "Period"]).loc[
        ("Tue", "8-11am"), "Classes"] == 1


def test_clashes():
    c = classes({"Staff": "Ana"}, {"Staff": "Ana", "Campus": "Campus B"}, {"Staff": "Ana", "Time": "3-6pm"})
    assert tt.clashes(c) == [f"Ana — {S} block 1, Mon 8-11am"]


def test_timetabled_classes_count_in_the_year():
    staff = pd.DataFrame([{"ID": "s1", "Staff": "Ana", "Role": "Teacher (Ongoing)", "FTE": "1", "Supervisor": "",
                           "Home discipline": "Business", "Active": "TRUE", "Notes": ""}]).reindex(
        columns=wstore.STAFF.all_columns, fill_value="")
    alloc = tt.as_allocations(classes({"Staff": "Ana"}))
    cal = pd.DataFrame(columns=wstore.CALENDAR.all_columns)
    grid, load = rules.year_grid(staff, alloc, pd.DataFrame(columns=wstore.ADJUSTMENTS.all_columns), cal, "27")
    assert grid.loc[0, "AB1 h"] == cfg.CLASS_HOURS * cfg.BLOCK_DATES[("27 AUT", "1")][1]


def test_a_programs_classes_and_the_grid_for_them():
    c = classes({"Discipline": "Business", "Subject": "BUSM1045 Marketing"},
                {"Discipline": "Arts", "Subject": "ARTS1001", "Day": "Tue"},
                {"Discipline": "", "Subject": "BEHV2017 Mental Health", "Day": "Wed"},
                {"Discipline": "Arts", "Subject": "BEHV2017 Mental Health", "Day": "Thu", "Staff": "Ana"})
    mask = tt.in_programs(c, ["Business"], {"BUSM1045", "BEHV2017"})
    assert list(mask) == [True, False, True, False]        # an Arts class of a shared subject stays Arts'
    resp, _ = av.responses(avail(("Ana", [MON_AM], "")), S, block="1")
    g = tt.slot_grid(c, resp, ["Ana"], None, shown=c[mask]).set_index(["Day", "Period"])
    assert g.loc[("Tue", "8-11am"), "Classes"] == 0 and g.loc[("Mon", "8-11am"), "Classes"] == 1


def test_where_else_someone_entered_availability():
    import workload_availability as wavail
    av = pd.DataFrame([
        {"Staff": "Bo", "Session": "27 SUM", "Block": "2", "Mon 8-11am": "TRUE"},
        {"Staff": "Bo", "Session": "27 AUT", "Block": "All", "Mon 8-11am": "TRUE"},
        {"Staff": "Cy", "Session": "27 SUM", "Block": "All", "Mon 8-11am": "TRUE"},
        {"Staff": "Di", "Session": "27 AUT", "Block": "All", "Mon 8-11am": "FALSE"}])   # nothing ticked
    assert wavail.elsewhere(av, "27 SUM", "1") == {"Bo": ["27 SUM block 2", "27 AUT"]}
    assert wavail.elsewhere(av, "27 SUM", "2") == {}
