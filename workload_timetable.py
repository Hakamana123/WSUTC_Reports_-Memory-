"""The timetable: classes in a block's day × time slots, at a campus, and
who can teach them.

One row per class in `wl_classes`: session, block, day, time slot, campus,
program, subject and who teaches it (blank = needs a teacher). Several
classes can share a slot, each with its own teacher. An assigned class
counts as teaching — `CLASS_HOURS` DI hrs/wk for that block unless the row
says otherwise — so the workload follows the timetable.

For a slot, everyone on the staff list is one of:
  * available   — free in that slot, at that campus (availability), and not
                  already teaching in it;
  * teaching    — already teaching a class in that slot (at any campus);
  * other campus — free in that slot, but doesn't teach at that campus;
  * unavailable — said they can't teach in that slot;
  * unknown     — no availability entered for the session.
"""

from __future__ import annotations

import pandas as pd

import workload_availability as wavail
import workload_config as cfg
import workload_subjects as wsub

DAYS = list(cfg.AVAILABILITY_DAYS)          # "Mon", …
PERIODS = cfg.AVAILABILITY_PERIODS

AVAILABLE = "Available"
TEACHING = "Teaching in this slot"
OTHER_CAMPUS = "Available, other campus"
UNAVAILABLE = "Not available"
UNKNOWN = "No availability entered"
STATUSES = [AVAILABLE, TEACHING, OTHER_CAMPUS, UNAVAILABLE, UNKNOWN]


def year_blocks(yy: str) -> list[dict]:
    """The year's blocks in calendar order: Session ("27 SUM"), Block ("2"),
    Label ("SU2") and Name ("Summer block 2 (Jan)")."""
    return [{"Session": f"{yy} {s}", "Block": b, "Label": lb, "Name": cfg.BLOCK_NAMES[lb]}
            for s, b, lb in cfg.GRID_BLOCKS]


def hours(row) -> float:
    """A class's DI hrs/wk: its own figure, or one slot's worth."""
    try:
        v = float(str(row["DI hrs/wk"]).strip())
        return v if v >= 0 else cfg.CLASS_HOURS
    except ValueError:
        return cfg.CLASS_HOURS


def in_block(classes: pd.DataFrame, session: str, block: str, campus: str | None = None) -> pd.DataFrame:
    """The classes in one block, optionally at one campus."""
    out = classes[(classes["Session"] == session) & (classes["Block"] == str(block))]
    return out if campus is None else out[out["Campus"] == campus]


def in_slot(classes: pd.DataFrame, day: str, period: str) -> pd.DataFrame:
    return classes[(classes["Day"] == day) & (classes["Time"] == period)]


def assigned(classes: pd.DataFrame) -> pd.Series:
    return classes["Staff"].astype(str).str.strip() != ""


def as_allocations(classes: pd.DataFrame) -> pd.DataFrame:
    """Assigned classes as teaching lines (the Teaching tab's columns), so
    the workload counts them: one class, its block, its DI hrs/wk."""
    cols = ["ID", "Staff", "Session", "Block", "Discipline", "Subject", "Classes", "DI hrs/wk", "Notes"]
    c = classes[assigned(classes)]
    if c.empty:
        return pd.DataFrame(columns=cols)
    return pd.DataFrame({
        "ID": c["ID"], "Staff": c["Staff"], "Session": c["Session"], "Block": c["Block"],
        "Discipline": c["Discipline"], "Subject": c["Subject"], "Classes": "1",
        "DI hrs/wk": [f"{hours(r):g}" for _, r in c.iterrows()],
        "Notes": "Timetable: " + c["Day"] + " " + c["Time"] + " " + c["Campus"],
    })[cols]


def slot_people(block_classes: pd.DataFrame, resp: pd.DataFrame, staff: list[str],
                day: str, period: str, campus: str | None) -> pd.DataFrame:
    """Everyone in `staff` for one slot: Staff, Status (see the module
    docstring), and what they're teaching in it. `block_classes` = the
    block's classes at every campus; `resp` = the block's availability
    (workload_availability.responses)."""
    here = in_slot(block_classes, day, period)
    busy = {}
    for _, r in here[assigned(here)].iterrows():
        busy.setdefault(r["Staff"], []).append(f"{r['Subject'] or 'a class'} ({r['Campus'] or 'no campus'})")
    by_name = resp.set_index("Staff") if not resp.empty else None
    rows = []
    for name in staff:
        if name in busy:
            status = TEACHING
        elif by_name is None or name not in by_name.index:
            status = UNKNOWN
        elif not by_name.at[name, wavail.slot(day, period)]:
            status = UNAVAILABLE
        elif not wavail.at_campus(by_name.at[name, "Campuses"], campus):
            status = OTHER_CAMPUS
        else:
            status = AVAILABLE
        rows.append({"Staff": name, "Status": status, "Teaching": "; ".join(busy.get(name, []))})
    out = pd.DataFrame(rows, columns=["Staff", "Status", "Teaching"])
    order = {s: i for i, s in enumerate(STATUSES)}
    return out.assign(_o=out["Status"].map(order)).sort_values(["_o", "Staff"]).drop(columns="_o").reset_index(
        drop=True)


def of_subject(classes: pd.DataFrame, code: str) -> pd.DataFrame:
    """The classes whose Subject starts with `code`."""
    return classes[pd.Series([wsub.code_of(x) == code for x in classes["Subject"]], index=classes.index, dtype=bool)]


def free_for_subject(block_classes: pd.DataFrame, resp: pd.DataFrame, staff: list[str], quals: dict,
                     campus: str | None) -> dict[tuple[str, str], tuple[int, int]]:
    """{(day, period): (how many of `staff` are free then at `campus`, how
    many of those are on the subject's list (`quals`))} — to pick a slot for
    a new class."""
    out = {}
    for d in DAYS:
        for p in PERIODS:
            ppl = slot_people(block_classes, resp, staff, d, p, campus)
            free = ppl.loc[ppl["Status"] == AVAILABLE, "Staff"]
            out[(d, p)] = (len(free), int(free.isin(list(quals)).sum()))
    return out


def in_programs(classes: pd.DataFrame, programs, codes) -> pd.Series:
    """Which classes belong to the programs picked: their Program is one of
    them, or it's blank and the subject is one of theirs (`codes`)."""
    progs = set(programs)
    return pd.Series([d in progs or (not str(d).strip() and wsub.code_of(s) in codes)
                      for d, s in zip(classes["Discipline"], classes["Subject"])], index=classes.index, dtype=bool)


def slot_grid(block_classes: pd.DataFrame, resp: pd.DataFrame, staff: list[str],
              campus: str | None, shown: pd.DataFrame | None = None) -> pd.DataFrame:
    """One row per day × period of a block: how many classes there are (at
    `campus`, or every campus; of `shown`, if given, e.g. one program's), how
    many need a teacher, and how many people are available and free (busy in
    any class, shown or not)."""
    shown = block_classes if shown is None else shown
    shown = shown if campus is None else shown[shown["Campus"] == campus]
    rows = []
    for d in DAYS:
        for p in PERIODS:
            c = in_slot(shown, d, p)
            people = slot_people(block_classes, resp, staff, d, p, campus)
            rows.append({"Day": d, "Period": p, "Classes": len(c), "Unassigned": int((~assigned(c)).sum()),
                         "Free": int((people["Status"] == AVAILABLE).sum())})
    return pd.DataFrame(rows)


def clashes(classes: pd.DataFrame) -> list[str]:
    """People booked into two classes in the same block and slot:
    "Ana Lee — 27 AUT block 1, Mon 8-11am"."""
    c = classes[assigned(classes)]
    key = ["Staff", "Session", "Block", "Day", "Time"]
    hit = c[c.duplicated(key, keep=False)].drop_duplicates(key)
    return [f"{r['Staff']} — {r['Session']} block {r['Block']}, {r['Day']} {r['Time']}" for _, r in hit.iterrows()]
