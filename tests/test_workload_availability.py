"""Tests for teaching availability (workload_availability) and its table."""

from __future__ import annotations

import pandas as pd

import workload_availability as av
import workload_config as cfg
import workload_store as wstore
from test_store import FakeBackend
from workload_store import AVAILABILITY

S = "27 AUT"


def rows(*people) -> pd.DataFrame:
    """(name, [slots ticked], session=S) → the table as the Sheet stores it."""
    out = []
    for p in people:
        name, ticks, session = (*p, S) if len(p) == 2 else p
        out.append({"ID": wstore.new_id(), "Staff": name, "Session": session,
                    **{s: "TRUE" if s in ticks else "FALSE" for s in cfg.AVAILABILITY_SLOTS}})
    return pd.DataFrame(out).reindex(columns=AVAILABILITY.all_columns, fill_value="")


MON_AM, MON_EVE, TUE_AM = "Mon 8-11am", "Mon 6-9pm", "Tue 8-11am"


def test_slots_are_every_day_times_every_period():
    assert len(cfg.AVAILABILITY_SLOTS) == 5 * 4
    assert cfg.AVAILABILITY_SLOTS[:2] == ["Mon 8-11am", "Mon 11:30am-2:30pm"]
    assert all(s in AVAILABILITY.columns for s in cfg.AVAILABILITY_SLOTS)


def test_only_true_counts_as_available():
    assert av.ticked("TRUE") and av.ticked("true ")
    assert not any(av.ticked(v) for v in ("", "FALSE", "nan", "1?"))


def test_responses_one_per_person_last_row_wins():
    df = rows(("Ana", [MON_AM]), ("Ben", [TUE_AM]), ("Ana", [MON_EVE, TUE_AM]), ("Cy", [MON_AM], "26 SPR"))
    resp, dupes = av.responses(df, S)
    assert list(resp["Staff"]) == ["Ana", "Ben"]          # Cy is another session
    assert dupes == ["Ana"]
    ana = resp.set_index("Staff").loc["Ana"]
    assert not ana[MON_AM] and ana[MON_EVE] and ana[TUE_AM]
    assert ana["Slots"] == 2


def test_responses_filtered_to_named_staff():
    resp, _ = av.responses(rows(("Ana", [MON_AM]), ("Ben", [MON_AM])), S, staff={"Ben"})
    assert list(resp["Staff"]) == ["Ben"]


def test_coverage_counts_who_and_shortfall():
    resp, _ = av.responses(rows(("Ana", [MON_AM]), ("Ben", [MON_AM, TUE_AM]), ("Cy", [MON_AM])), S)
    cov = av.coverage(resp, target=3).set_index("Slot")
    assert cov.loc[MON_AM, "Available"] == 3 and cov.loc[MON_AM, "Short"] == 0
    assert cov.loc[MON_AM, "Who"] == ["Ana", "Ben", "Cy"]
    assert cov.loc[TUE_AM, "Available"] == 1 and cov.loc[TUE_AM, "Short"] == 2
    assert cov.loc[MON_EVE, "Short"] == 3
    assert list(cov.index) == cfg.AVAILABILITY_SLOTS
    assert cov.loc[MON_AM, "Day"] == "Monday"


def test_summary_tiles():
    resp, _ = av.responses(rows(("Ana", [MON_AM]), ("Ben", [MON_AM, TUE_AM])), S)
    s = av.summarise(av.coverage(resp, 2), len(resp))
    assert s.respondents == 2
    assert s.below_target == 19                 # only Mon 8-11am has 2
    assert (s.thinnest, s.best, s.best_slots) == (0, 2, [MON_AM])
    assert len(s.thinnest_slots) == 18


def test_coverage_with_nobody_yet():
    resp, _ = av.responses(rows(), S)
    cov = av.coverage(resp, 3)
    assert (cov["Available"] == 0).all() and (cov["Short"] == 3).all()
    assert av.by_day(resp, cov)["At some point"].sum() == 0


def test_by_day_and_by_period():
    resp, _ = av.responses(rows(("Ana", [MON_AM, MON_EVE]), ("Ben", [MON_EVE]), ("Cy", [TUE_AM])), S)
    cov = av.coverage(resp, 3)
    day = av.by_day(resp, cov).set_index("Day")
    assert day.loc["Monday", "At some point"] == 2        # Ana counted once
    assert day.loc["Monday", "Weakest slot"] == 0         # nobody at midday
    assert day.loc["Tuesday", "At some point"] == 1
    per = av.by_period(resp, cov).set_index("Period")
    assert per.loc["8-11am", "At some point"] == 2        # Ana Mon, Cy Tue
    assert per.loc["6-9pm", "At some point"] == 2


def test_entry_new_then_update_clears_unticked():
    df = rows(("Ana", [MON_AM, TUE_AM]))
    rid, values = av.entry(df, "Ben", S, {MON_EVE}, email="ben@x.edu")
    assert rid is None and values[MON_EVE] == "TRUE" and values[MON_AM] == "FALSE"
    assert values["Email"] == "ben@x.edu"
    rid, values = av.entry(df, "Ana", S, {MON_EVE})
    assert rid == df["ID"].iloc[0]
    assert values[MON_AM] == "FALSE" and values[MON_EVE] == "TRUE"
    rid, _ = av.entry(df, "Ana", "26 SPR", set())
    assert rid is None                                     # another session is a new row


def test_availability_saves_and_logs():
    b, log = FakeBackend(), FakeBackend()
    df = rows(("Ana", [MON_AM]))
    wstore.save(b, log, AVAILABILITY, df, set(df["ID"]), set(), by="Pat")
    df = wstore.load(b, AVAILABILITY)
    assert df.loc[0, MON_AM] == "TRUE"
    df.loc[0, TUE_AM] = "TRUE"
    wstore.save(b, log, AVAILABILITY, df, {df.loc[0, "ID"]}, set(), by="Pat")
    entries = wstore.load_log(log)
    assert entries.loc[0, "Field"] == TUE_AM and entries.loc[0, "Row"] == f"Ana · {S}"


def test_block_row_replaces_session_row_for_that_block_only():
    df = rows(("Ana", [MON_AM]), ("Ben", [MON_AM]))
    block3 = rows(("Ana", [TUE_AM]))
    block3["Block"] = "3"
    df = pd.concat([df, block3], ignore_index=True)
    whole, dupes = av.responses(df, S)
    assert whole.set_index("Staff").loc["Ana", MON_AM] and not dupes      # session view ignores block rows
    b3, _ = av.responses(df, S, block="3")
    ana = b3.set_index("Staff").loc["Ana"]
    assert ana[TUE_AM] and not ana[MON_AM]
    assert list(b3["Staff"]) == ["Ana", "Ben"]                             # Ben falls back to his session row
    b1, _ = av.responses(df, S, block="1")
    assert b1.set_index("Staff").loc["Ana", MON_AM]


def test_entry_matches_on_block_and_records_campuses():
    df = rows(("Ana", [MON_AM]))
    rid, values = av.entry(df, "Ana", S, {TUE_AM}, block="2", campuses=["Campus A", "Online"])
    assert rid is None and values["Block"] == "2" and values["Campuses"] == "Campus A; Online"
    rid, values = av.entry(df, "Ana", S, set())
    assert rid == df["ID"].iloc[0] and values["Block"] == "All"


def test_campuses_blank_means_any():
    assert av.campus_list("Campus A; Online") == ["Campus A", "Online"]
    assert av.at_campus("", "Campus B") and av.at_campus("Campus B", "Campus B")
    assert not av.at_campus("Campus A", "Campus B")
    assert av.at_campus("Campus A", None)
