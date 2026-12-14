"""Tests for subjects and the teaching pool (workload_subjects)."""

from __future__ import annotations

import pandas as pd

import workload_config as cfg
import workload_store as wstore
import workload_subjects as ws
from workload_store import POOL, SUBJECTS


def table(t, *rows) -> pd.DataFrame:
    return pd.DataFrame([{"ID": wstore.new_id(), **r} for r in rows]).reindex(columns=t.all_columns, fill_value="")


def test_codes():
    assert ws.norm_code("behv 2017") == "BEHV2017"
    assert ws.code_of("BEHV 2017 Mental Health") == "BEHV2017"
    assert ws.code_of("BEHV2017") == "BEHV2017"
    assert ws.code_of("Statistics") == ""


def test_seed_skips_codes_already_listed_and_is_well_formed():
    assert len({c for c, *_ in ws.SEED}) == len(ws.SEED)
    have = table(SUBJECTS, {"Code": "behv 2017", "Subject": "Mental Health", "Active": "TRUE"})
    rows = ws.seed_rows(have)
    assert len(rows) == len(ws.SEED) - 1 and "BEHV2017" not in {r["Code"] for r in rows}
    busm = next(r for r in rows if r["Code"] == "BUSM1047")
    assert busm["Programs"] == "Business" and busm["Notes"].startswith("Block 3 elective")


def test_in_program():
    assert ws.in_program("All diplomas", "Science")
    assert ws.in_program("Business; Arts", "Arts")
    assert not ws.in_program("Business", "Arts")


def test_labels_skip_inactive():
    s = table(SUBJECTS, {"Code": "B1000", "Subject": "x", "Active": "TRUE"},
              {"Code": "NATS1029", "Subject": "A&P 1", "Active": "TRUE"},
              {"Code": "NATS1030", "Subject": "A&P 2", "Active": "FALSE"})
    assert ws.labels(s) == {"B1000": "B1000 x", "NATS1029": "NATS1029 A&P 1"}


def test_statuses_best_wins_and_taught_before_is_derived():
    pool = table(POOL, {"Staff": "Ana", "Code": "NATS1029", "Status": "Interested"},
                 {"Staff": "Ana", "Code": "nats 1029", "Status": "Approved"},
                 {"Staff": "Ben", "Code": "NATS1029", "Status": "Interested"})
    classes = table(wstore.CLASSES, {"Staff": "Cy", "Subject": "NATS1029 Human A&P 1"},
                    {"Staff": "Ben", "Subject": "NATS 1029"})
    alloc = table(wstore.ALLOCATIONS, {"Staff": "Di", "Subject": "NATS1029"}, {"Staff": "Ed", "Subject": "Stats"})
    assert ws.statuses(pool, classes, alloc, "NATS1029") == {
        "Ana": ws.APPROVED, "Ben": ws.INTERESTED, "Cy": ws.TAUGHT, "Di": ws.TAUGHT}


def test_diff_for_one_person_leaves_others():
    pool = table(POOL, {"Staff": "Ana", "Code": "A1111", "Status": "Approved"},
                 {"Staff": "Ana", "Code": "B2222", "Status": "Approved"},
                 {"Staff": "Ana", "Code": "B2222", "Status": "Interested"},   # duplicate
                 {"Staff": "Ben", "Code": "A1111", "Status": "Approved"})
    ids = list(pool["ID"])
    want = ws.want_from(["B2222"], ["C3333", "B2222"], name="Ana")
    assert want == {("Ana", "B2222"): "Approved", ("Ana", "C3333"): "Interested"}
    updates, adds, removes = ws.diff(pool, want, lambda r: r["Staff"] == "Ana")
    assert removes == {ids[0], ids[2]} and not updates
    assert adds == [{"Staff": "Ana", "Code": "C3333", "Status": "Interested", "Notes": ""}]


def test_diff_for_one_subject():
    pool = table(POOL, {"Staff": "Ana", "Code": "A1111", "Status": "Interested"},
                 {"Staff": "Ben", "Code": "A1111", "Status": "Approved"},
                 {"Staff": "Ana", "Code": "B2222", "Status": "Approved"})
    ids = list(pool["ID"])
    want = ws.want_from(["Ana"], [], code="a1111")
    updates, adds, removes = ws.diff(pool, want, lambda r: ws.norm_code(r["Code"]) == "A1111")
    assert updates == {ids[0]: {"Status": "Approved", "Code": "A1111"}}
    assert removes == {ids[1]} and adds == []
    assert ws.subject_people(pool, "A1111") == {"Approved": ["Ben"], "Interested": ["Ana"]}
    assert ws.person_codes(pool, "Ana") == {"Approved": ["B2222"], "Interested": ["A1111"]}


def test_diff_on_empty_pool():
    updates, adds, removes = ws.diff(pd.DataFrame(columns=POOL.all_columns),
                                     ws.want_from(["A1111"], [], name="Ana"), lambda r: True)
    assert not updates and not removes and adds[0]["Status"] == "Approved"


def test_with_and_without_program():
    assert ws.with_program("Business", "Arts") == "Business; Arts"
    assert ws.with_program("Business; Arts", "Arts") == "Business; Arts"
    assert ws.with_program("", "Arts") == "Arts"
    assert ws.with_program("All diplomas", "Arts") == "All diplomas"
    assert ws.without_program("Business; Arts", "Arts") == "Business"
    assert ws.without_program("All diplomas", "Arts") == "All diplomas"


def test_parse_list_takes_codes_and_names_from_pasted_lines():
    found, bad = ws.parse_list(
        "BUSM1045 Marketing Principles\nacct 1001 - Accounting Information\n"
        "BUSM1045 again\n\nECON1006\tEconomics\nnot a subject")
    assert found == [("BUSM1045", "Marketing Principles"), ("ACCT1001", "Accounting Information"),
                     ("ECON1006", "Economics")]
    assert bad == ["not a subject"]


def test_program_changes_shares_a_subject_instead_of_copying_it():
    subjects = pd.DataFrame([
        {"ID": "s1", "Code": "BUSM1045", "Subject": "Marketing", "Programs": "Business", "Type": "Core",
         "Active": "TRUE", "Notes": ""},
        {"ID": "s2", "Code": "BEHV2017", "Subject": "Mental Health", "Programs": "All diplomas",
         "Type": "Elective", "Active": "TRUE", "Notes": ""},
        {"ID": "s3", "Code": "HUMN1001", "Subject": "", "Programs": "Arts; Health Science", "Type": "Core",
         "Active": "TRUE", "Notes": ""},
    ])
    updates, new, notes = ws.program_changes(
        subjects, "Arts", add=[("busm 1045", "Marketing"), ("ARTS1001", "Writing"), ("BEHV2017", "")])
    assert updates == {"s1": {"Programs": "Business; Arts"}}
    assert [(n["Code"], n["Subject"], n["Programs"]) for n in new] == [("ARTS1001", "Writing", "Arts")]
    assert notes["already"] == ["BEHV2017"]

    updates, new, notes = ws.program_changes(subjects, "Arts", remove=["HUMN1001", "BEHV2017", "NOPE0000"])
    assert updates == {"s3": {"Programs": "Health Science"}} and new == []
    assert notes["all"] == ["BEHV2017"]

    updates, _, _ = ws.program_changes(subjects, "Health Science", add=[("HUMN1001", "Humanities")])
    assert updates == {}           # already there; the name isn't changed by a share
    updates, _, _ = ws.program_changes(subjects, "Business", add=[("HUMN1001", "Humanities")])
    assert updates == {"s3": {"Programs": "Arts; Health Science; Business", "Subject": "Humanities"}}


def test_a_program_name_with_a_comma_stays_whole():
    assert ws.programs_of("Culture, Society and Justice; Arts") == ["Culture, Society and Justice", "Arts"]
    assert ws.programs_of("Business, Arts") == ["Business", "Arts"]
    assert ws.with_program("Business", "Culture, Society and Justice") == "Business; Culture, Society and Justice"
    assert ws.in_program("Business; Culture, Society and Justice", "Culture, Society and Justice")


def test_skills_of_reads_tags_once():
    assert ws.skills_of("Marketing; statistics, marketing ;") == ["Marketing", "statistics"]
    assert ws.skills_of("") == []


def test_suggestions_match_skills_and_home_program():
    staff = pd.DataFrame([
        {"Staff": "Cas Ng", "Role": "Teacher (Casual)", "Home discipline": "Arts", "Campuses": "Parramatta",
         "Skills": "Digital marketing; Statistics", "Active": "TRUE"},
        {"Staff": "Bo Li", "Role": "Teacher (Casual)", "Home discipline": "Business", "Campuses": "",
         "Skills": "", "Active": "TRUE"},
        {"Staff": "Al Wu", "Role": "Teacher (Casual)", "Home discipline": "Business", "Campuses": "",
         "Skills": "Marketing", "Active": "TRUE"},
        {"Staff": "Ana Lee", "Role": "Teacher (Ongoing)", "Home discipline": "Business", "Campuses": "",
         "Skills": "Marketing", "Active": "TRUE"},
        {"Staff": "Gone", "Role": "Teacher (Casual)", "Home discipline": "Business", "Campuses": "",
         "Skills": "Marketing", "Active": "FALSE"},
        {"Staff": "Ed Po", "Role": "Teacher (Casual)", "Home discipline": "Science", "Campuses": "",
         "Skills": "Chemistry", "Active": "TRUE"},
    ])
    subject = {"Code": "BUSM1045", "Programs": "Business; Arts", "Skills": "Marketing"}
    s = ws.suggestions(staff, subject, already={"Al Wu"})
    assert list(s["Staff"]) == ["Cas Ng", "Bo Li"]           # skill match (2) beats home program (1)
    assert s.iloc[0]["Skills that match"] == "Digital marketing"
    assert "Ana Lee" in set(ws.suggestions(staff, subject, casual_only=False)["Staff"])
    assert ws.suggestions(staff.iloc[0:0], subject).empty


def test_profile_campuses_fill_blank_availability():
    import workload_availability as av
    resp = pd.DataFrame({"Staff": ["Ana", "Ben", "Cy"], "Campuses": ["Liverpool", "", ""]})
    staff = pd.DataFrame({"Staff": ["Ana", "Ben", "Cy"], "Campuses": ["Parramatta", "Kingswood; Bankstown", ""]})
    assert list(av.with_profile_campuses(resp, staff)["Campuses"]) == ["Liverpool", "Kingswood; Bankstown", ""]


def test_program_codes_are_its_own_shared_and_all_diploma_subjects():
    subjects = pd.DataFrame({"Code": ["busm1045", "ARTS1001", "BEHV2017", "SCIE1000"],
                             "Programs": ["Business; Arts", "Arts", "All diplomas", "Science"]})
    assert ws.program_codes(subjects, ["Arts"]) == {"BUSM1045", "ARTS1001", "BEHV2017"}
    assert ws.program_codes(subjects, ["Business", "Science"]) == {"BUSM1045", "BEHV2017", "SCIE1000"}


def test_the_colleges_subject_list():
    cat = {r["Code"]: r for r in ws.catalogue()}
    assert len(cat) == 60 and "GEDU0016" not in cat and "GEDU0017" not in cat    # prep left out
    assert ws.programs_of(cat["GEDU1001"]["Programs"]) == ws.DIPLOMAS            # commas in names survive
    assert ws.programs_of(cat["BUSM1045"]["Programs"]) == [
        "Business", "Information and Communication Technology", "Creative Industries and Communications"]
    assert cat["GEDU0018"]["Programs"] == cat["LANG0054"]["Programs"] == "UPP Applied Policing"
    assert sum(r["Programs"] == "UPP Nursing/Health" for r in cat.values()) == 8
    # core somewhere → its programs, noted as an elective too; not core anywhere → the elective guide's
    assert cat["BIOS1040"]["Programs"] == "Science" and "Block 3 elective" in cat["BIOS1040"]["Notes"]
    assert cat["BEHV2017"]["Programs"] == ws.ALL_PROGRAMS and cat["BEHV2017"]["Type"] == "Elective"
    assert cat["SPRT1010"]["Programs"] == "Business"
    for r in cat.values():
        for p in ws.programs_of(r["Programs"]):
            assert p == ws.ALL_PROGRAMS or p in cfg.DISCIPLINES, p


def test_loading_the_list_over_existing_subjects():
    subjects = pd.DataFrame([
        {"ID": "a", "Code": "BIOS1040", "Subject": "Natural Science", "Programs": "All diplomas", "Type": "Elective",
         "Active": "TRUE", "Notes": "Block 3 elective"},                    # from the old elective seed
        {"ID": "b", "Code": "busm1045", "Subject": "Creative Enterprises", "Programs": "Business; Sport",
         "Type": "Core", "Active": "TRUE", "Notes": ""},                    # a coordinator added Sport
        {"ID": "c", "Code": "XYZW1000", "Subject": "Something else", "Programs": "Arts", "Type": "Core",
         "Active": "TRUE", "Notes": ""}])
    new, upd, extra = ws.catalogue_changes(subjects)
    assert len(new) == 58 and extra == ["XYZW1000"]
    assert upd["a"] == {"Type": "Core", "Programs": "Science"}            # notes kept
    assert upd["b"]["Programs"] == ("Business; Information and Communication Technology; "
                                    "Creative Industries and Communications; Sport")
    assert upd["b"]["Subject"] == "Creative Enterprises and Information Technologies"
    loaded = pd.concat([subjects, pd.DataFrame(new).assign(ID=[f"n{i}" for i in range(len(new))])])
    for i, ch in upd.items():
        for c, v in ch.items():
            loaded.loc[loaded["ID"] == i, c] = v
    assert ws.catalogue_changes(loaded)[:2] == ([], {})                    # loading twice changes nothing


def test_all_diploma_electives_are_not_upp_subjects():
    assert ws.in_program("All diplomas", "Science")
    assert not ws.in_program("All diplomas", "UPP Applied Policing")
    assert ws.in_program("UPP Applied Policing", "UPP Applied Policing")
