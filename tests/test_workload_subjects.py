"""Tests for subjects and the teaching pool (workload_subjects)."""

from __future__ import annotations

import pandas as pd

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
