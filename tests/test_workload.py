"""Tests for teaching-load rules (workload_rules) and the tables + change log
(workload_store), against an in-memory fake Backend."""

from __future__ import annotations

import pandas as pd
import pytest

import workload_config as cfg
import workload_rules as rules
import workload_store as wstore
from test_store import FakeBackend
from workload_store import ADJUSTMENTS, ALLOCATIONS, STAFF

S = "26 AUT"


def staff(*rows) -> pd.DataFrame:
    base = {"Role": "Teacher (Ongoing)", "FTE": "1", "Supervisor": "Pat", "Home discipline": "",
            "Active": "TRUE", "Notes": ""}
    return pd.DataFrame([{"ID": wstore.new_id(), **base, **r} for r in rows]).reindex(
        columns=STAFF.all_columns, fill_value="")


def alloc(*rows) -> pd.DataFrame:
    base = {"Session": S, "Block": "All", "Discipline": "Mathematics", "Subject": "",
            "Classes": "1", "Notes": ""}
    return pd.DataFrame([{"ID": wstore.new_id(), **base, **r} for r in rows]).reindex(
        columns=ALLOCATIONS.all_columns, fill_value="")


def adj(*rows) -> pd.DataFrame:
    base = {"Session": S, "Block": "All", "Weeks": "", "Acting role": "", "DI relief hrs/wk": "", "Notes": ""}
    return pd.DataFrame([{"ID": wstore.new_id(), **base, **r} for r in rows]).reindex(
        columns=ADJUSTMENTS.all_columns, fill_value="")


def cal(*rows, weeks="3", start=None) -> pd.DataFrame:
    """A calendar; default: the 12 blocks of 26, 3 weeks each (36 weeks)."""
    if not rows:
        rows = [{"Session": f"26 {s}", "Block": b} for s in cfg.SESSIONS for b in cfg.BLOCKS]
    base = {"Start date": start or "", "Teaching weeks": weeks, "Notes": ""}
    return pd.DataFrame([{"ID": wstore.new_id(), **base, **r} for r in rows]).reindex(
        columns=wstore.CALENDAR.all_columns, fill_value="")


EARLY = pd.Timestamp("2026-01-01")


def person(name, st_, al, ad=None, calendar=None, as_at=EARLY) -> dict:
    ad = adj().iloc[0:0] if ad is None else ad
    calendar = cal() if calendar is None else calendar
    rec = st_[st_["Staff"] == name].iloc[0].to_dict()
    return rules.person_year(rec, al, ad, rules.calendar_blocks(calendar, "26"), as_at)


def full_year(name, hrs, **kw) -> pd.DataFrame:
    """The same DI hrs/wk in every block of every session of 26."""
    return alloc(*[{"Staff": name, "Session": f"26 {s}", "DI hrs/wk": str(hrs), **kw} for s in cfg.SESSIONS])


# --------------------------------------------------------------------------
# roles and targets
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "role, fte, limit",
    [
        ("Teacher (Ongoing)", 1, 16), ("Teacher (Ongoing)", 0.5, 8),
        ("Subject Coordinator", 1, 10), ("Program Coordinator", 1, 6),
        ("Program Coordinator", 0.5, 3), ("Associate Director", 1, 0),
    ],
)
def test_role_hours_pro_rata(role, fte, limit):
    assert rules.role_limit(role, fte) == pytest.approx(limit)


def test_full_time_teacher_target_is_576():
    assert rules.annual_target("Teacher (Ongoing)", 1) == 576
    assert rules.annual_target("Teacher (Ongoing)", 0.5) == 288


def test_college_roles():
    assert set(cfg.STAFF_ROLES) == {
        "Associate Director", "Program Coordinator", "Subject Coordinator",
        "Teacher (Ongoing)", "Teacher (Casual)",
    }
    assert cfg.ACTING_ROLES[0] == cfg.NOT_ACTING


def test_casual_has_no_target():
    st_ = staff({"Staff": "Cas", "Role": "Teacher (Casual)"})
    p = person("Cas", st_, full_year("Cas", 30))
    assert p["Status"] == rules.STATUS_CASUAL and p["Target"] is None and p["Left"] is None
    assert p["Total"] == 30 * 36


# --------------------------------------------------------------------------
# the year: teaching, status, to date
# --------------------------------------------------------------------------


def test_sixteen_hours_all_year_is_on_track():
    st_ = staff({"Staff": "Ana"})
    p = person("Ana", st_, full_year("Ana", 16))
    assert p["Teaching"] == 576 and p["Total"] == 576 and p["Variance"] == 0
    assert p["Avg hrs/wk"] == 16
    assert p["Status"] == rules.STATUS_ON
    assert p["AUT"] == p["SPR"] == p["SUM"] == 192


def test_over_and_under_outside_five_percent():
    st_ = staff({"Staff": "Ana"})
    assert person("Ana", st_, full_year("Ana", 16.5))["Status"] == rules.STATUS_ON    # +3 %
    assert person("Ana", st_, full_year("Ana", 17))["Status"] == rules.STATUS_OVER    # +6 %
    assert person("Ana", st_, full_year("Ana", 15))["Status"] == rules.STATUS_UNDER   # −6 %


def test_block_line_counts_only_in_its_block_and_uses_calendar_weeks():
    st_ = staff({"Staff": "Ana"})
    c = cal({"Session": "26 AUT", "Block": "1", "Teaching weeks": "5"},
            {"Session": "26 AUT", "Block": "2", "Teaching weeks": "4"})
    al = alloc({"Staff": "Ana", "DI hrs/wk": "10"},                  # All → both blocks
               {"Staff": "Ana", "Block": "2", "DI hrs/wk": "2"})
    p = person("Ana", st_, al, calendar=c)
    assert p["Teaching"] == 10 * 9 + 2 * 4
    assert p["Avg hrs/wk"] == pytest.approx(98 / 36)   # always over the target's 36 weeks


def test_blocks_missing_from_the_calendar_count_zero_and_are_reported():
    st_ = staff({"Staff": "Ana"})
    c = cal({"Session": "26 AUT", "Block": "1"})
    al = alloc({"Staff": "Ana", "DI hrs/wk": "10"})
    assert person("Ana", st_, al, calendar=c)["Teaching"] == 30
    assert rules.calendar_gaps(al, adj().iloc[0:0], c, "26") == ["26 AUT B2", "26 AUT B3", "26 AUT B4"]


def test_multi_discipline_is_one_person_broken_down():
    st_ = staff({"Staff": "Ana"})
    al = alloc(
        {"Staff": "Ana", "Discipline": "Mathematics", "DI hrs/wk": "8"},
        {"Staff": "Ana", "Discipline": "Science", "DI hrs/wk": "6"},
        {"Staff": "Ana", "Discipline": "Arts", "Block": "2", "DI hrs/wk": "4"},
    )
    p = person("Ana", st_, al)
    assert p["by_discipline"] == {"Mathematics": 8 * 12, "Science": 6 * 12, "Arts": 4 * 3}
    assert p["Teaching"] == 96 + 72 + 12
    assert p["Disciplines"].startswith("Mathematics 96h")
    out = rules.summarise_year(st_, al, adj().iloc[0:0], cal(), "26", EARLY)
    assert list(out["Staff"]) == ["Ana"]


def test_other_years_and_people_are_ignored():
    st_ = staff({"Staff": "Ana"}, {"Staff": "Bo"})
    al = alloc({"Staff": "Ana", "DI hrs/wk": "10"},
               {"Staff": "Ana", "Session": "27 AUT", "DI hrs/wk": "10"},
               {"Staff": "Bo", "DI hrs/wk": "10"})
    assert person("Ana", st_, al)["Teaching"] == 120


def test_to_date_and_left():
    st_ = staff({"Staff": "Ana"})
    c = cal({"Session": "26 AUT", "Block": "1", "Start date": "2026-03-02"},
            {"Session": "26 AUT", "Block": "2", "Start date": "2026-03-30"})
    al = alloc({"Staff": "Ana", "DI hrs/wk": "16"})
    # two full weeks of block 1 done by Sunday 15 March
    p = person("Ana", st_, al, calendar=c, as_at=pd.Timestamp("2026-03-15"))
    assert p["To date"] == pytest.approx(32)
    assert p["Left"] == pytest.approx(576 - 32)
    # all of block 1, none of block 2, by 29 March
    assert person("Ana", st_, al, calendar=c, as_at=pd.Timestamp("2026-03-29"))["To date"] == pytest.approx(48)
    assert person("Ana", st_, al, calendar=c, as_at=pd.Timestamp("2027-01-01"))["To date"] == pytest.approx(96)


@pytest.mark.parametrize("to_date, expected, left, possible, now", [
    (100, 100, 476, 500, rules.PACE_ON), (92, 100, 484, 500, rules.PACE_ON),      # within 10 %
    (80, 100, 496, 500, rules.PACE_BEHIND), (120, 100, 456, 500, rules.PACE_AHEAD),
    (80, 100, 496, 400, rules.PACE_SHORT),                                       # 496 left, only 400 possible
    (0, None, None, None, rules.PACE_NONE),
])
def test_pace(to_date, expected, left, possible, now):
    assert rules.pace(to_date, expected, left, possible) == now


def test_now_at_the_as_at_date():
    """Default calendar: 12 blocks × 3 weeks = 36 weeks, all starting 2026-01-05
    here so 'as at' 2026-01-11 (1 week in) passes 1 week of every block."""
    st_ = staff({"Staff": "Ana"})
    c = cal(start="2026-01-05")
    p = person("Ana", st_, full_year("Ana", 16), calendar=c, as_at=pd.Timestamp("2026-01-11"))
    # 12 weeks passed of 36: expected 192 h, done 192 h; 24 weeks left × 16 = 384 possible, 384 left
    assert p["Expected to date"] == 192 and p["To date"] == 192 and p["Possible left"] == 384
    assert p["Now"] == rules.PACE_ON
    p = person("Ana", st_, full_year("Ana", 8), calendar=c, as_at=pd.Timestamp("2026-01-11"))
    assert p["Now"] == rules.PACE_SHORT                                     # 480 left, 384 possible


def test_casual_has_no_pace():
    st_ = staff({"Staff": "Cas", "Role": "Teacher (Casual)"})
    assert person("Cas", st_, full_year("Cas", 30))["Now"] == rules.PACE_NONE


def test_elapsed_weeks_is_clamped():
    start = pd.Timestamp("2026-03-02")
    assert rules.elapsed_weeks(start, 3, pd.Timestamp("2026-03-01")) == 0
    assert rules.elapsed_weeks(start, 3, pd.Timestamp("2026-03-08")) == 1
    assert rules.elapsed_weeks(start, 3, pd.Timestamp("2026-12-01")) == 3
    assert rules.elapsed_weeks(None, 3, pd.Timestamp("2026-12-01")) == 0


# --------------------------------------------------------------------------
# higher duties and other duties
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "role, acting, hda",
    [("Teacher (Ongoing)", "Subject Coordinator", 6),
     ("Subject Coordinator", "Program Coordinator", 4),
     ("Program Coordinator", "Associate Director", 6),
     ("Teacher (Ongoing)", "Program Coordinator", 10)],
)
def test_acting_turns_untaught_di_hours_into_hda(role, acting, hda):
    row = {"Type": cfg.HIGHER_DUTIES, "Acting role": acting, "DI relief hrs/wk": ""}
    assert rules.duty_hours_per_week(row, role, 1) == hda
    assert rules.duty_hours_per_week(row, role, 0.5) == hda / 2


def test_teacher_acting_as_subject_coordinator_all_year_stays_on_track():
    st_ = staff({"Staff": "Ana"})
    ad = adj(*[{"Staff": "Ana", "Session": f"26 {s}", "Type": cfg.HIGHER_DUTIES,
                "Acting role": "Subject Coordinator"} for s in cfg.SESSIONS])
    p = person("Ana", st_, full_year("Ana", 10), ad)
    assert p["Teaching"] == 360 and p["Duties"] == 216 and p["Total"] == 576
    assert p["Status"] == rules.STATUS_ON
    assert p["Acting"] == "Subject Coordinator"
    assert "Acting Subject Coordinator (26 AUT)" in p["Adjustments"]


def test_na_acting_role_uses_the_hours_entered_for_part_of_a_block():
    st_ = staff({"Staff": "Ana"})
    ad = adj({"Staff": "Ana", "Type": cfg.HIGHER_DUTIES, "Acting role": cfg.NOT_ACTING,
              "DI relief hrs/wk": "4", "Block": "1", "Weeks": "2"},
             {"Staff": "Ana", "Type": "Curriculum development relief", "DI relief hrs/wk": "2",
              "Block": "2", "Weeks": "10"})                          # capped at the block's 3
    p = person("Ana", st_, alloc({"Staff": "Ana", "DI hrs/wk": "0"}), ad)
    assert p["Duties"] == 4 * 2 + 2 * 3
    assert "2 wk" in p["Adjustments"] and p["Acting"] == ""


def test_part_block_duties_to_date_count_from_the_block_start():
    st_ = staff({"Staff": "Ana"})
    c = cal({"Session": "26 AUT", "Block": "1", "Start date": "2026-03-02"})
    ad = adj({"Staff": "Ana", "Type": "Other approved release", "DI relief hrs/wk": "5", "Weeks": "1"})
    p = person("Ana", st_, alloc({"Staff": "Ana", "DI hrs/wk": "0"}), ad, calendar=c,
               as_at=pd.Timestamp("2026-03-15"))
    assert p["Duties"] == 5 and p["To date"] == 5


# --------------------------------------------------------------------------
# year grid
# --------------------------------------------------------------------------


def grid(st_, al, ad=None, calendar=None):
    """(grid, over) on the default calendar: 3-week blocks, so a full-time
    Teacher's allowance is 48 h a block."""
    g, load = rules.year_grid(st_, al, adj().iloc[0:0] if ad is None else ad,
                              cal() if calendar is None else calendar, "26")
    return g, rules.over_limit(load)


def test_grid_columns_run_in_calendar_order():
    assert rules.grid_labels() == ["SU2", "AB1", "AB2", "AB3", "AB4", "SB1", "SB2", "SB3", "SB4", "SU1"]
    g, _ = grid(staff({"Staff": "Ana"}), alloc({"Staff": "Ana", "DI hrs/wk": "4"}))
    assert list(g.columns[:5]) == ["Staff", "Role", "Program", "SU2", "SU2 h"]


def test_grid_cell_lists_subjects_and_totals_the_block():
    st_ = staff({"Staff": "Ana"})
    al = alloc({"Staff": "Ana", "Subject": "MATH1001", "DI hrs/wk": "10"},          # every AUT block
               {"Staff": "Ana", "Subject": "MATH1002", "DI hrs/wk": "6", "Block": "2"},
               {"Staff": "Ana", "Subject": "MATH1001", "DI hrs/wk": "2", "Block": "2"})
    g, over = grid(st_, al)
    r = g.iloc[0]
    assert r["AB1"] == "MATH1001" and r["AB1 h"] == 30                     # 10 × 3 weeks
    assert r["AB2"] == "MATH1001, MATH1002" and r["AB2 h"] == 54
    assert r["SB1"] == "" and pd.isna(r["SB1 h"])
    assert over == {("Ana", "AB2")}                                         # 54 > 48


def test_grid_load_is_hours_over_the_blocks_allowance():
    st_ = staff({"Staff": "Ana"})
    _, load = rules.year_grid(st_, alloc({"Staff": "Ana", "DI hrs/wk": "8", "Block": "1"}), adj().iloc[0:0],
                              cal(), "26")
    assert load == {("Ana", "AB1"): 0.5}


@pytest.mark.parametrize("load, band", [(None, cfg.BAND_CASUAL), (1.01, cfg.BAND_OVER), (1.0, cfg.BAND_HEALTHY),
                                        (0.75, cfg.BAND_HEALTHY), (0.74, cfg.BAND_LIGHT), (0.0, cfg.BAND_LIGHT)])
def test_block_band(load, band):
    assert rules.block_band(load) == band


def test_grid_tags_teaching_outside_the_home_program():
    st_ = staff({"Staff": "Ana", "Home discipline": "Science"})
    al = alloc({"Staff": "Ana", "Subject": "SCI1001", "Discipline": "Science", "DI hrs/wk": "8", "Block": "1"},
               {"Staff": "Ana", "Subject": "BUS1001", "Discipline": "Business", "DI hrs/wk": "8", "Block": "1"})
    g, over = grid(st_, al)
    assert g.iloc[0]["AB1"] == "SCI1001, BUS1001 (Business)"
    assert g.iloc[0]["AB1 h"] == 48 and not over                            # 16/wk across programs = at limit


def test_grid_acting_cover_shows_in_the_cell_and_counts_its_hours():
    st_ = staff({"Staff": "Ana"})
    al = alloc({"Staff": "Ana", "Subject": "MATH1001", "DI hrs/wk": "10", "Block": "1"},
               {"Staff": "Ana", "Subject": "MATH1001", "DI hrs/wk": "16", "Block": "2"})
    ad = adj({"Staff": "Ana", "Type": cfg.HIGHER_DUTIES, "Acting role": "Subject Coordinator", "Block": "1"},
             {"Staff": "Ana", "Type": cfg.HIGHER_DUTIES, "Acting role": "Subject Coordinator", "Block": "2",
              "Weeks": "2"})
    g, over = grid(st_, al, ad)
    r = g.iloc[0]
    assert r["AB1"] == "MATH1001 · Acting SC 18h" and r["AB1 h"] == 48     # 30 + 6 × 3
    assert r["AB2"] == "MATH1001 · Acting SC 12h (2 wk)" and r["AB2 h"] == 60
    assert over == {("Ana", "AB2")}                                         # kept all teaching while acting


def test_grid_limit_scales_by_fte_and_casuals_have_no_load():
    st_ = staff({"Staff": "Half", "FTE": "0.5"}, {"Staff": "Cas", "Role": "Teacher (Casual)"})
    al = alloc({"Staff": "Half", "DI hrs/wk": "10", "Block": "1"},
               {"Staff": "Cas", "DI hrs/wk": "40", "Block": "1"})
    g, load = rules.year_grid(st_, al, adj().iloc[0:0], cal(), "26")
    assert rules.over_limit(load) == {("Half", "AB1")}                      # 30 > 8 × 3
    assert load[("Cas", "AB1")] is None
    assert g.set_index("Staff").loc["Cas", "AB1 h"] == 120


def test_grid_block_missing_from_the_calendar_counts_zero():
    st_ = staff({"Staff": "Ana"})
    c = cal({"Session": "26 AUT", "Block": "1"})
    g, load = rules.year_grid(st_, alloc({"Staff": "Ana", "Subject": "X", "DI hrs/wk": "4", "Block": "2"}),
                              adj().iloc[0:0], c, "26")
    assert g.iloc[0]["AB2"] == "X" and g.iloc[0]["AB2 h"] == 0 and load[("Ana", "AB2")] is None


def test_grid_summer_blocks_and_inactive_staff():
    st_ = staff({"Staff": "Ana"}, {"Staff": "Gone", "Active": "FALSE"})
    al = alloc({"Staff": "Ana", "Session": "26 SUM", "Subject": "JAN", "DI hrs/wk": "4", "Block": "2"},
               {"Staff": "Ana", "Session": "26 SUM", "Subject": "NOV", "DI hrs/wk": "4", "Block": "1"},
               {"Staff": "Ana", "Session": "27 SUM", "Subject": "NEXT", "DI hrs/wk": "4", "Block": "2"})
    g, _ = grid(st_, al)
    assert list(g["Staff"]) == ["Ana"]
    assert g.iloc[0]["SU2"] == "JAN" and g.iloc[0]["SU1"] == "NOV"


@pytest.mark.parametrize("day, label", [("2026-03-02", "AB1"), ("2026-03-22", "AB1"),
                                        ("2026-03-23", None), ("2026-01-12", "SU2")])
def test_current_block_follows_the_calendar(day, label):
    c = cal({"Session": "26 AUT", "Block": "1", "Start date": "2026-03-02"},
            {"Session": "26 SUM", "Block": "2", "Start date": "2026-01-12"})            # 3 weeks each
    assert rules.current_block(c, "26", pd.Timestamp(day)) == label


# --------------------------------------------------------------------------
# summary / helpers
# --------------------------------------------------------------------------


def test_summarise_skips_inactive_staff():
    st_ = staff({"Staff": "Ana"}, {"Staff": "Gone", "Active": "FALSE"})
    out = rules.summarise_year(st_, alloc({"Staff": "Ana", "DI hrs/wk": "4"}), adj().iloc[0:0],
                               cal(), "26", EARLY)
    assert list(out["Staff"]) == ["Ana"]


def test_orphans_lists_names_not_on_the_staff_list():
    assert rules.orphans(staff({"Staff": "Ana"}), alloc({"Staff": "Ana"}, {"Staff": "Zed"})) == ["Zed"]


@pytest.mark.parametrize(
    "date, expected",
    [("2026-03-10", "26 AUT"), ("2026-09-19", "26 SPR"), ("2026-12-05", "26 SUM"),
     ("2027-01-10", "27 SUM"), ("2027-02-03", "27 SUM")],
)
def test_default_session(date, expected):
    assert rules.default_session(pd.Timestamp(date)) == expected


def test_empty_calendar_year_uses_the_known_dates():
    empty = cal().iloc[0:0]
    blocks = rules.calendar_blocks(empty, "26")
    assert len(blocks) == 10 and sum(b["weeks"] for b in blocks) == 40
    assert rules.calendar_blocks(empty, "30") == []
    assert len(rules.calendar_blocks(cal({"Session": "26 AUT", "Block": "1"}), "26")) == 1   # the Calendar wins


def test_calendar_fill_adds_the_years_blocks_with_known_dates():
    new, fills = rules.calendar_fill(cal({"Session": "26 SPR", "Block": "1", "Teaching weeks": ""}), "26")
    got = {(r["Session"], r["Block"]): (r["Start date"], r["Teaching weeks"]) for r in new}
    # AUT 1-4, SPR 2-4, SUM 1-2 — summer has two blocks
    assert len(new) == 4 + 3 + 2
    assert got[("26 SPR", "2")] == ("2026-08-17", "4")
    assert got[("26 SUM", "1")] == ("2026-11-23", "4")
    assert got[("26 AUT", "1")] == ("2026-03-02", "4")
    assert got[("26 SUM", "2")] == ("2026-01-12", "4")
    assert list(fills.values()) == [{"Start date": "2026-07-20", "Teaching weeks": "4"}]


def test_known_2027_calendar_is_36_weeks_before_summer_block_1():
    new, _ = rules.calendar_fill(cal({"Session": "26 AUT", "Block": "1"}).iloc[0:0], "27")
    assert sum(int(r["Teaching weeks"] or 0) for r in new) == 36   # SUM B2 + AUT 1-4 + SPR 1-4


def test_2026_calendar_on_file_is_all_ten_blocks():
    new, _ = rules.calendar_fill(cal({"Session": "26 AUT", "Block": "1"}).iloc[0:0], "26")
    assert len(new) == 10 and all(r["Start date"] for r in new)
    assert sum(int(r["Teaching weeks"]) for r in new) == 40


def test_summer_all_block_only_needs_its_two_blocks():
    c = cal({"Session": "26 SUM", "Block": "1"}, {"Session": "26 SUM", "Block": "2"})
    al = alloc({"Staff": "Ana", "Session": "26 SUM", "DI hrs/wk": "10"})
    assert rules.calendar_gaps(al, adj().iloc[0:0], c, "26") == []


def test_session_sort_order():
    assert sorted(["26 SUM", "27 AUT", "26 AUT", "26 SPR"], key=rules.session_sort_key) == \
        ["26 AUT", "26 SPR", "26 SUM", "27 AUT"]


# --------------------------------------------------------------------------
# store + change log
# --------------------------------------------------------------------------


@pytest.fixture
def b():
    return FakeBackend(), FakeBackend()


def test_add_then_load_round_trips(b):
    tab, log = b
    df = alloc({"Staff": "Ana", "Subject": "MATH1001", "DI hrs/wk": "8"})
    wstore.save(tab, log, ALLOCATIONS, df, set(df["ID"]), set(), by="Josiah")
    loaded = wstore.load(tab, ALLOCATIONS)
    assert loaded.iloc[0]["DI hrs/wk"] == "8" and loaded.iloc[0]["last_saved_by"] == "Josiah"
    entry = wstore.load_log(log).iloc[0]
    assert entry["Change"] == "added" and entry["Row"] == f"Ana · {S} · MATH1001"


def test_edit_logs_each_changed_field(b):
    tab, log = b
    df = alloc({"Staff": "Ana", "DI hrs/wk": "8"})
    wstore.save(tab, log, ALLOCATIONS, df, set(df["ID"]), set(), by="Josiah")

    edited = wstore.load(tab, ALLOCATIONS)
    edited.loc[0, "DI hrs/wk"] = "10"
    edited.loc[0, "Discipline"] = "Science"
    wstore.save(tab, log, ALLOCATIONS, edited, set(edited["ID"]), set(), by="Chris")

    h = wstore.load_log(log)
    e = h[h["Change"] == "edited"].set_index("Field")
    assert set(e.index) == {"DI hrs/wk", "Discipline"}
    assert (e.loc["DI hrs/wk", "From"], e.loc["DI hrs/wk", "To"]) == ("8", "10")


def test_unchanged_save_writes_no_log(b):
    tab, log = b
    df = staff({"Staff": "Ana"})
    wstore.save(tab, log, STAFF, df, set(df["ID"]), set(), by="J")
    wstore.save(tab, log, STAFF, wstore.load(tab, STAFF), set(df["ID"]), set(), by="J")
    assert len(wstore.load_log(log)) == 1


def test_concurrent_saves_to_different_rows_both_survive(b):
    tab, log = b
    df = alloc({"Staff": "Ana"}, {"Staff": "Bo"})
    wstore.save(tab, log, ALLOCATIONS, df, set(df["ID"]), set(), by="J")
    stale = wstore.load(tab, ALLOCATIONS)
    a_id, b_id = stale["ID"]

    theirs = stale.copy(); theirs.loc[1, "Notes"] = "by Chris"
    wstore.save(tab, log, ALLOCATIONS, theirs, {b_id}, set(), by="Chris")
    ours = stale.copy(); ours.loc[0, "Notes"] = "by Josiah"
    after = wstore.save(tab, log, ALLOCATIONS, ours, {a_id}, set(), by="Josiah").set_index("ID")

    assert after.loc[a_id, "Notes"] == "by Josiah"
    assert after.loc[b_id, "Notes"] == "by Chris"


def test_remove_keeps_contents_in_the_log(b):
    tab, log = b
    df = alloc({"Staff": "Ana", "Subject": "MATH1001", "DI hrs/wk": "8"})
    wstore.save(tab, log, ALLOCATIONS, df, set(df["ID"]), set(), by="J")
    wstore.save(tab, log, ALLOCATIONS, df, set(), set(df["ID"]), by="Nat")
    assert wstore.load(tab, ALLOCATIONS).empty
    last = wstore.load_log(log).iloc[0]
    assert last["Change"] == "removed" and "DI hrs/wk=8" in last["From"]


def test_copy_session_gives_new_ids_and_target_session():
    al = alloc({"Staff": "Ana", "DI hrs/wk": "8"}, {"Staff": "Bo", "DI hrs/wk": "6"},
               {"Staff": "Ana", "Session": "26 SPR"})
    rows = wstore.copy_session(al, S, "27 AUT", staff={"Ana"})
    assert len(rows) == 1
    assert rows[0]["Session"] == "27 AUT" and rows[0]["DI hrs/wk"] == "8"
    assert rows[0]["ID"] not in set(al["ID"])


def test_copy_year_maps_each_session_to_the_same_one_next_year():
    al = alloc({"Staff": "Ana", "DI hrs/wk": "8"}, {"Staff": "Ana", "Session": "26 SPR"},
               {"Staff": "Ana", "Session": "25 SPR"})
    rows = wstore.copy_year(al, "26", "27")
    assert sorted(r["Session"] for r in rows) == ["27 AUT", "27 SPR"]


def test_period_loads_for_a_block_and_a_session():
    st_ = staff({"Staff": "Ana"}, {"Staff": "Cas", "Role": "Teacher (Casual)"}, {"Staff": "Idle"})
    al = alloc({"Staff": "Ana", "Subject": "MATH1001", "DI hrs/wk": "16", "Block": "1"},   # 48 h = AB1's limit
               {"Staff": "Ana", "Subject": "MATH1002", "DI hrs/wk": "8", "Block": "2"},
               {"Staff": "Cas", "Subject": "MATH1003", "DI hrs/wk": "4", "Block": "1"})
    one = rules.period_loads(st_, al, adj().iloc[0:0], cal(), "26", ["AB1"]).set_index("Staff")
    assert one.at["Ana", "Hours"] == 48 and one.at["Ana", "Allowance"] == 48 and one.at["Ana", "Load"] == 1
    assert one.at["Ana", "Band"] == cfg.BAND_HEALTHY and one.at["Ana", "What"] == "MATH1001"
    assert one.at["Cas", "Hours"] == 12 and pd.isna(one.at["Cas", "Allowance"])
    assert one.at["Cas", "Band"] == cfg.BAND_CASUAL
    assert one.at["Idle", "Hours"] == 0 and one.at["Idle", "Band"] == ""
    aut = rules.period_loads(st_, al, adj().iloc[0:0], cal(), "26", ["AB1", "AB2", "AB3", "AB4"]).set_index("Staff")
    assert aut.at["Ana", "Hours"] == 72 and aut.at["Ana", "Allowance"] == 16 * 12
    assert aut.at["Ana", "What"] == "AB1: MATH1001 | AB2: MATH1002"
    assert aut.at["Ana", "Band"] == cfg.BAND_LIGHT                                       # 72 / 192


def test_ids_never_look_like_numbers():
    import re
    for _ in range(3000):
        assert not re.fullmatch(r"[0-9e]+", wstore.new_id())


def test_repeated_ids_are_made_unique_on_load():
    assert wstore.unique_ids(["inf", "a1", "inf", "", "", "inf", "inf-2"]) == \
        ["inf", "a1", "inf-2", "", "", "inf-3", "inf-2-2"]


def test_a_sheet_with_a_repeated_id_loads_and_saves():
    b = FakeBackend()
    t = wstore.STAFF
    b.write_all(t.all_columns, [["inf" if c == "ID" else (n if c == "Staff" else "") for c in t.all_columns]
                                for n in ("Ana Lee", "Bo Li")])
    df = wstore.load(b, t)
    assert list(df["ID"]) == ["inf", "inf-2"]
    df.loc[1, "Role"] = "Teacher (Casual)"
    out = wstore.save(b, FakeBackend(), t, df, ["inf-2"], [], "me")
    assert list(out["ID"]) == ["inf", "inf-2"] and list(out["Role"]) == ["", "Teacher (Casual)"]


def test_workload_sheets_are_read_as_text(monkeypatch):
    import store
    from gspread.utils import numericise_all
    raw = [["ID", "Staff"], ["5e12345678", "Ana"], ["0123456789", "Bo"]]

    class Ws:
        def get_all_records(self, numericise_ignore=()):
            # as gspread's own get_all_records: "all" skips numericising
            return [dict(zip(raw[0], r if "all" in numericise_ignore else numericise_all(r))) for r in raw[1:]]

    b = store.GSheetBackend.__new__(store.GSheetBackend)
    monkeypatch.setattr(b, "_ws", lambda: Ws(), raising=False)
    b._as_text = True
    assert [r["ID"] for r in b.read_records()] == ["5e12345678", "0123456789"]
    b._as_text = False                       # the mapping app's own Sheet is read as before
    assert [r["ID"] for r in b.read_records()] == [float("inf"), 123456789]
