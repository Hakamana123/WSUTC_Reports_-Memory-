"""Tests for the bulk staff / teaching upload (workload_upload)."""

from __future__ import annotations

import re
from io import BytesIO

import pandas as pd
from openpyxl import load_workbook

import workload_config as cfg
import workload_upload as wup
from test_workload import alloc, staff

PROGRAMS = cfg.DISCIPLINES
SESSIONS = ["26 AUT", "26 SPR", "26 SUM"]


def rows(problems: list[str]) -> list[str]:
    """"Staff row 3", … — where each problem is."""
    return [re.match(r"\w+ row \d+", p).group(0) for p in problems]


def filled(staff_rows=(), teaching_rows=()) -> BytesIO:
    """The template with rows written into its Staff and Teaching sheets
    (the example rows left in, as a user might)."""
    wb = load_workbook(BytesIO(wup.template_xlsx(PROGRAMS, SESSIONS)))
    for name, rows in ((wup.STAFF_SHEET, staff_rows), (wup.TEACHING_SHEET, teaching_rows)):
        ws = wb[name]
        for r in rows:
            ws.append(list(r))
    out = BytesIO()
    wb.save(out)
    out.seek(0)
    return out


def test_template_has_staff_and_teaching_sheets_with_dropdowns():
    wb = load_workbook(BytesIO(wup.template_xlsx(PROGRAMS, SESSIONS)))
    assert wb.sheetnames[:2] == [wup.STAFF_SHEET, wup.TEACHING_SHEET]
    assert wb["Lists"].sheet_state == "hidden"
    assert [c.value for c in wb[wup.STAFF_SHEET][1]] == list(wup.STAFF_COLS)
    assert [c.value for c in wb[wup.TEACHING_SHEET][1]] == list(wup.TEACHING_COLS)
    assert len(wb[wup.STAFF_SHEET].data_validations.dataValidation) == 3       # role, program, active


def test_example_rows_are_ignored_and_values_cleaned():
    up = wup.parse_upload(filled(
        [("Koh, Josiah", 12345678, "teacher (ongoing)", 0.5, "Theresa", "education studies", "no", "")],
        [("Koh, Josiah", "26 aut", 2, "Business", "BUSM1001", 1, 8, "")],
    ), PROGRAMS)
    assert not up.problems and not up.notes
    s, t = up.staff[0], up.teaching[0]
    assert (s["Staff"], s["Employee No"], s["Role"], s["FTE"], s["Home discipline"], s["Active"]) == \
        ("Koh, Josiah", "12345678", "Teacher (Ongoing)", "0.5", "Education Studies", "FALSE")
    assert (t["Session"], t["Block"], t["Discipline"], t["DI hrs/wk"]) == ("26 AUT", "2", "Business", "8")


def test_bad_rows_are_skipped_with_a_reason():
    up = wup.parse_upload(filled(
        [("Ana", "", "Professor", 1), ("Ben", "", "", 1.5), ("", "", cfg.DEFAULT_ROLE, 1),
         ("Cara", "", "", "", "", "Underwater Basketry")],
        [("Ana", "Autumn", "1", "", "X", "", 4), ("Ana", "26 SUM", "3", "", "X", "", 4),
         ("Ana", "26 AUT", "1", "", "X", "", "lots")],
    ), PROGRAMS)
    assert rows(up.problems) == ["Staff row 3", "Staff row 4", "Staff row 5",
                                                     "Teaching row 3", "Teaching row 4", "Teaching row 5"]
    assert [s["Staff"] for s in up.staff] == ["Cara"]                       # unknown program: kept, noted
    assert "Underwater Basketry" in up.notes[0]


def test_changes_match_existing_staff_and_only_fill_in_whats_given():
    st_ = staff({"Staff": "Koh, Josiah", "Employee No": "111", "FTE": "1", "Supervisor": "Theresa"},
                {"Staff": "Abboud, Antoinette", "Employee No": ""})
    up = wup.parse_upload(filled([
        ("Josiah Koh", 111, "", 0.8, "", ""),                 # by employee no; FTE changes, rest kept
        ("Abboud, Ms Antoinette", 222, "", "", "Chris", ""),  # by name; employee no and supervisor filled in
        ("Lee, Ben", 333, "Teacher (Casual)", "", "", ""),     # new
    ]), PROGRAMS)
    ch = wup.upload_changes(up, st_, alloc().iloc[0:0])
    ids = dict(zip(st_["Staff"], st_["ID"]))
    assert ch.staff_updates == {ids["Koh, Josiah"]: {"FTE": "0.8"},
                                ids["Abboud, Antoinette"]: {"Employee No": "222", "Supervisor": "Chris"}}
    assert len(ch.new_staff) == 1
    new = ch.new_staff[0]
    assert (new["Staff"], new["Role"], new["FTE"], new["Active"]) == ("Lee, Ben", "Teacher (Casual)", "1", "TRUE")


def test_teaching_links_to_staff_and_updates_instead_of_duplicating():
    st_ = staff({"Staff": "Koh, Josiah"})
    al = alloc({"Staff": "Koh, Josiah", "Session": "26 AUT", "Block": "All", "Subject": "EDUC1010", "DI hrs/wk": "12"})
    up = wup.parse_upload(filled(
        [("New, Person", "", "", "", "", "")],
        [("Josiah Koh", "26 AUT", "All", "", "educ1010", "", 10, ""),     # same line: hours updated
         ("Koh, Josiah", "26 AUT", "2", "Business", "BUSM1001", "", 8, ""),
         ("Koh, Josiah", "26 AUT", "2", "Business", "BUSM1001", "", 8, ""),   # repeated in the file
         ("New, Person", "26 SPR", "All", "", "ARTS1001", "", 6, ""),       # someone added by this file
         ("Nobody, At All", "26 SPR", "All", "", "X", "", 6, "")],
    ), PROGRAMS)
    ch = wup.upload_changes(up, st_, al)
    assert ch.teaching_updates == {al["ID"].iloc[0]: {"DI hrs/wk": "10"}}
    assert [(t["Staff"], t["Subject"]) for t in ch.new_teaching] == [("Koh, Josiah", "BUSM1001"),
                                                                     ("New, Person", "ARTS1001")]
    assert rows(ch.problems) == ["Teaching row 5", "Teaching row 7"]
    assert ch.count == 1 + 1 + 2


def test_staff_only_file_is_fine():
    up = wup.parse_upload(filled([("Ana", "", "", "", "", "")]), PROGRAMS)
    assert len(up.staff) == 1 and up.teaching == [] and not up.problems


def test_headers_are_found_by_name():
    df = pd.DataFrame([["Supervisor", "Full name", "Home discipline"], ["Pat", "Ana", "Science"]])
    out = BytesIO()
    with pd.ExcelWriter(out) as xl:
        df.to_excel(xl, sheet_name="staff", header=False, index=False)
    out.seek(0)
    up = wup.parse_upload(out, PROGRAMS)
    assert up.staff[0]["Supervisor"] == "Pat" and up.staff[0]["Home discipline"] == "Science"


def directory_list(rows) -> BytesIO:
    """A list laid out like a directory export: a "Staff by program" sheet with
    Program, Name, Role, Directory job title, Source, Notes, and another sheet."""
    out = BytesIO()
    with pd.ExcelWriter(out) as xw:
        pd.DataFrame(rows, columns=["Program", "Name", "Role", "Directory job title", "Source", "Notes"]).to_excel(
            xw, sheet_name="Staff by program", index=False)
        pd.DataFrame([["Someone Else", "Leadership"]], columns=["Name", "Notes"]).to_excel(
            xw, sheet_name="Other staff and checks", index=False)
    out.seek(0)
    return out


def test_person_keys_match_names_written_either_way():
    from workload_import import person_keys
    assert person_keys("Al Aabed, Mr Abdullah") & person_keys("Abdullah Al Aabed")
    assert person_keys("Welsh-Burke, Nicola") & person_keys("Nicola Welsh-Burke")
    assert person_keys("Banayoti, Mr Karim") & person_keys("Dr Karim Banayoti")
    assert not person_keys("Banayoti, Mr Karim") & person_keys("Kim Banayoti")


def test_a_directory_list_is_read_and_matched_without_duplicates():
    st_ = staff({"Staff": "Al Aabed, Mr Abdullah", "Role": "Teacher (Ongoing)", "Home discipline": "Business",
                 "Notes": "On leave AB2"},
                {"Staff": "Welsh-Burke, Nicola", "Role": "Teacher (Ongoing)"},
                {"Staff": "Al Kazaaly, Sabah", "Role": "Teacher (Casual)"})
    up = wup.parse_upload(directory_list([
        ("Business", "Abdullah Al Aabed", "Sessional teacher", "Casual Teacher, Business", "Directory only",
         "Missing from 2026 list"),
        ("Academic Success", "Nicola Welsh-Burke", "Teacher", "Teacher", "2026 list", ""),
        ("Science", "Sabah Al Khazaaly", "Sessional teacher", "Casual Teacher, Science", "Directory only", ""),
        ("Arts", "Elisha Barrett", "Program Coordinator", "Program Coordinator, Arts", "2026 list", ""),
        ("Arts", "Elisha Barrett", "Program Coordinator", "Program Coordinator, Arts", "2026 list", ""),
    ]), PROGRAMS)
    assert not up.problems
    assert [s["Role"] for s in up.staff][:2] == ["Teacher (Casual)", "Teacher (Ongoing)"]
    ch = wup.upload_changes(up, st_, alloc().iloc[0:0])
    ids = dict(zip(st_["Staff"], st_["ID"]))
    # both matched although the file writes them first name first; the name on file stays
    assert ch.staff_updates[ids["Al Aabed, Mr Abdullah"]] == {
        "Role": "Teacher (Casual)", "Notes": "On leave AB2; Missing from 2026 list"}
    assert ch.staff_updates[ids["Welsh-Burke, Nicola"]] == {"Home discipline": "Academic Success"}
    assert ch.matched[ids["Al Aabed, Mr Abdullah"]] == "Abdullah Al Aabed"
    # a different spelling is added, but flagged; the repeated row is skipped
    assert [n["Staff"] for n in ch.new_staff] == ["Sabah Al Khazaaly", "Elisha Barrett"]
    assert "Al Kazaaly, Sabah" in ch.check[0]
    assert rows(ch.problems) == ["Staff row 6"]


def test_a_name_that_could_be_two_people_is_skipped():
    st_ = staff({"Staff": "Al Aabed, Abdullah"}, {"Staff": "Aabed, Abdullah"})
    up = wup.parse_upload(directory_list([("Business", "Abdullah Al Aabed", "Teacher", "", "", "")]), PROGRAMS)
    ch = wup.upload_changes(up, st_, alloc().iloc[0:0])
    assert not ch.new_staff and not ch.staff_updates and "could be any of" in ch.problems[0]
