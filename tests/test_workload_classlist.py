"""The College's class list (one tab per program, a row per class meeting)
read into Timetable classes."""

from __future__ import annotations

from io import BytesIO

import pandas as pd
from openpyxl import Workbook

import workload_classlist as wcl

HEAD = ["subject code", "Session", "Program", "subject description", "faculty", "activity group code",
        "activity code", "Cohort Group", "campus", "day of week", "start time", "weeks", "teaching weeks",
        "duration", "location", "staff", "size"]


def _row(offering, session, program, name, group, act, campus, day, start, weeks, minutes, staff="-"):
    return [offering, session, program, name, "TC", group, act, "N 1", campus, day, start, "", weeks, minutes,
            "CA-11.1.03 - Collaborative Learning Space", staff, 24]


def _book(tabs: dict[str, list[list]]) -> BytesIO:
    wb = Workbook()
    wb.remove(wb.active)
    for name, rows in tabs.items():
        ws = wb.create_sheet(name)
        if rows is None:                          # a tab of notes, no class list headers
            ws.append(["Notes for coordinators"])
            continue
        ws.append(HEAD)
        for r in rows:
            ws.append(r)
    out = BytesIO()
    wb.save(out)
    out.seek(0)
    return out


GEDU = "GEDU1001_AB1_2027_CA_-_1"
LIST = {
    "7189": [_row(GEDU, "AB1", 7189, "Introduction to University Life (WSTC)", "WK", "01-P1", "CA", "Mon", "08:00", 4, 180),
             _row(GEDU, "AB1", 7189, "Introduction to University Life (WSTC)", "WK", "01-P2", "CA", "Tue", "08:00", 4, 180),
             _row(GEDU, "AB1", 7189, "Introduction to University Life (WSTC)", "WK", "01-P3", "CA", "Thu", "08:00", 3, 180),
             _row("HLTH1031_AB2_2027_CA_-_1", "AB2", 7199, "Exercise Science Practice (WSTC)", "PR", "01-P1",
                  "Campbelltown", "Wed", "09:00:00", 4, 120)],
    "7190": [_row("BUSM1045_AB2_2027_ON_-_2", "AB2", 7190, "Creative Enterprises", "WK", "01-P1", "Online", "Mon",
                  "18:00", 3, 60),
             _row("BUSM1045_AB2_2027_BK_-_1", "AB2", 7190, "Creative Enterprises", "WK", "01-P1", "Bankstown City",
                  "Fri", "11:30", 4, 180)],
    "Notes": None,                                # a tab without the headers is skipped
    "9999": [_row("XYZW1000_AB1_2027_KW_-_1", "AB1", 9999, "Mystery", "WK", "01-P1", "Moon base", "Mon", "08:00",
                  4, 180),
             _row("XYZW1000_AB1_2027_KW_-_1", "AB1", 9999, "Mystery", "WK", "01-P2", "Moon base", "Sat", "08:00",
                  4, 180)],
}


def test_reading_the_class_list():
    cl = wcl.parse(_book(LIST), labels={"GEDU1001": "GEDU1001 Introduction to University Life"})
    m = cl.meetings.set_index("Ref")
    assert len(m) == 7 and cl.tabs == ["7189", "7190", "9999"]
    a, c = m.loc[f"{GEDU} WK 01-P1"], m.loc[f"{GEDU} WK 01-P3"]
    assert (a["Session"], a["Block"], a["Day"], a["Time"], a["Campus"]) == ("27 AUT", "1", "Mon", "8-11am", "Campbelltown")
    assert a["Discipline"] == "Health Science" and a["Subject"] == "GEDU1001 Introduction to University Life"
    # one group: 3 + 3 + 2.25 h a week over a 4-week block = 33 h
    grp = m[[wcl.group_of(r) == f"{GEDU} WK 01" for r in m.index]]
    assert len(grp) == 3 and sum(float(h) * 4 for h in grp["DI hrs/wk"]) == 33 and c["DI hrs/wk"] == "2.25"
    assert "24 students" in a["Notes"] and "CA-11.1.03" in a["Notes"] and "3 of 4 weeks" in c["Notes"]
    lab = m.loc["HLTH1031_AB2_2027_CA_-_1 PR 01-P1"]
    assert lab["Time"] == "8-11am" and "9:00am–11:00am" in lab["Notes"] and lab["Discipline"] == "Sport"
    assert lab["Subject"] == "HLTH1031 Exercise Science Practice"          # no "(WSTC)"
    on = m.loc["BUSM1045_AB2_2027_ON_-_2 WK 01-P1"]
    assert on["Campus"] == "Online" and on["DI hrs/wk"] == "0.75"          # 1 h for 3 of 4 weeks
    assert m.loc["BUSM1045_AB2_2027_BK_-_1 WK 01-P1"]["Campus"] == "Bankstown"
    assert cl.unknown_programs == ["9999"] and cl.unknown_campuses == ["Moon base"]
    assert any("Sat" in x for x in cl.skipped)                             # no weekend slots


def test_time_periods():
    assert [wcl.period_of(wcl.minutes(t)) for t in ("08:00", "09:00", "11:00", "11:30:00", "12:00", "14:00",
                                                    "15:00", "17:30", "18:00", 0.75)] == [
        "8-11am", "8-11am", "8-11am", "11:30am-2:30pm", "11:30am-2:30pm", "11:30am-2:30pm", "3-6pm", "3-6pm",
        "6-9pm", "6-9pm"]


def test_loading_again_updates_and_keeps_teachers():
    cl = wcl.parse(_book(LIST))
    new, upd, gone = wcl.changes(cl, pd.DataFrame(columns=["ID", "Ref", "Staff"] + wcl.COLUMNS))
    assert len(new) == 7 and not upd and gone.empty
    classes = pd.DataFrame([{"ID": f"c{i}", **m, "Staff": "Ana Lee" if i < 3 else ""} for i, m in enumerate(new)])
    classes = pd.concat([classes, pd.DataFrame([{"ID": "mine", "Ref": "", "Session": "27 AUT", "Block": "1",
                                                 "Subject": "Added by hand"}])], ignore_index=True)
    # the College moves Thursday's meeting to Friday and drops the online class
    later = {**LIST, "7189": [r[:] for r in LIST["7189"]], "7190": LIST["7190"][1:]}
    later["7189"][2][9] = "Fri"
    new2, upd2, gone2 = wcl.changes(wcl.parse(_book(later)), classes)
    assert new2 == [] and upd2 == {"c2": {"Day": "Fri"}}                    # Ana Lee keeps it
    assert list(gone2["Ref"]) == ["BUSM1045_AB2_2027_ON_-_2 WK 01-P1"]     # hand-added classes are never "gone"


def test_a_teacher_in_the_list_is_kept_if_the_app_knows_them():
    rows = {"7189": [_row(GEDU, "AB1", 7189, "Intro", "WK", "01-P1", "CA", "Mon", "08:00", 4, 180, staff="Ana Lee"),
                     _row(GEDU, "AB1", 7189, "Intro", "WK", "02-P1", "CA", "Mon", "11:30", 4, 180, staff="Zed")]}
    m = wcl.parse(_book(rows), staff={"Ana Lee"}).meetings.set_index("Ref")
    assert m.loc[f"{GEDU} WK 01-P1", "Staff"] == "Ana Lee"
    assert m.loc[f"{GEDU} WK 02-P1", "Staff"] == "" and "list says: Zed" in m.loc[f"{GEDU} WK 02-P1", "Notes"]
