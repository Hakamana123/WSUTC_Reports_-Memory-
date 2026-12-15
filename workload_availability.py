"""Teaching availability: when each person can teach, and how well each
day × time slot is covered.

One row per person per session in `wl_availability` (Block "All"), a TRUE
in each slot column (`workload_config.AVAILABILITY_SLOTS`) they can teach,
and the campuses they teach at (blank = any). A row for a particular block
replaces the session's row for that block. Coverage is never stored: it's
counted here from those rows, against a target number of people per slot
that the viewer sets.
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

import workload_config as cfg

SLOTS = cfg.AVAILABILITY_SLOTS
DAYS = list(cfg.AVAILABILITY_DAYS)          # "Mon", …
PERIODS = cfg.AVAILABILITY_PERIODS
ALL = "All"


def block_of(value) -> str:
    """An availability row's block: blank (rows from before blocks) = All."""
    v = str(value).strip()
    return v if v and v.lower() not in ("nan", "none") else ALL


def campus_list(value) -> list[str]:
    """ "Parramatta; Liverpool" → ["Parramatta", "Liverpool"]; blank = [] (any campus)."""
    return [c.strip() for c in str(value).replace(",", ";").split(";")
            if c.strip() and c.strip().lower() not in ("nan", "none")]


def at_campus(value, campus: str | None) -> bool:
    """Whether someone whose Campuses cell is `value` teaches at `campus`
    (None = any campus will do)."""
    names = campus_list(value)
    return campus is None or not names or campus in names


def slot(day: str, period: str) -> str:
    return f"{day} {period}"


def ticked(value) -> bool:
    """A slot cell as the Sheet stores it: only TRUE counts; blank is no."""
    return str(value).strip().upper() == "TRUE"


def responses(availability: pd.DataFrame, session: str, staff=None,
              block: str | None = None) -> tuple[pd.DataFrame, list[str]]:
    """Each person's availability for `session` — or for one `block` of it,
    where a row for that block replaces their session row: one row per
    person — the last one in the table if they have several — with the slot
    columns as booleans. Optionally only the named staff. Also returns the
    names that had more than one row for the same block, so the page can
    point them out."""
    rows = availability[(availability["Session"] == session) & (availability["Staff"].str.strip() != "")].copy()
    rows["Block"] = rows["Block"].map(block_of) if "Block" in rows else ALL
    if staff is not None:
        rows = rows[rows["Staff"].isin(staff)]
    wanted = [ALL] if block in (None, ALL) else [ALL, str(block)]
    rows = rows[rows["Block"].isin(wanted)]
    dupes = sorted(rows.loc[rows[["Staff", "Block"]].duplicated(), "Staff"].unique())
    # a block's own row (sorted after All) wins over the session's
    rows = (rows.assign(_b=(rows["Block"] != ALL).astype(int), _i=range(len(rows)))
            .sort_values(["_b", "_i"]).drop_duplicates("Staff", keep="last").drop(columns=["_b", "_i"]))
    if "Campuses" not in rows:
        rows["Campuses"] = ""
    for s in SLOTS:
        rows[s] = rows[s].map(ticked) if s in rows else False
    rows["Slots"] = rows[SLOTS].sum(axis=1).astype(int)
    return rows.sort_values("Staff").reset_index(drop=True), dupes


def elsewhere(availability: pd.DataFrame, session: str, block: str | None = None) -> dict[str, list[str]]:
    """Where else each person has ticked availability, for people with none
    that applies to `session` (and `block`): {name: ["26 AUT", "26 SUM
    block 2", ...]}. So a timetable can say "availability only for 26 AUT"
    rather than "none entered" when it was put in under another session,
    block or year."""
    if availability.empty:
        return {}
    rows = availability[availability["Staff"].astype(str).str.strip() != ""]
    slots = [s for s in SLOTS if s in rows]
    any_tick = rows[slots].apply(lambda c: c.map(ticked)).any(axis=1) if slots else pd.Series(False, rows.index)
    rows = rows[any_tick]
    blocks = rows["Block"].map(block_of) if "Block" in rows else pd.Series(ALL, rows.index)
    here = (rows["Session"] == session) & blocks.isin([ALL] if block in (None, ALL) else [ALL, str(block)])
    covered = set(rows.loc[here, "Staff"])
    out: dict[str, list[str]] = {}
    for name, ses, blk in zip(rows["Staff"], rows["Session"], blocks):
        if name not in covered:
            when = str(ses) if blk == ALL else f"{ses} block {blk}"
            if when not in out.setdefault(name, []):
                out[name].append(when)
    return out


def with_profile_campuses(resp: pd.DataFrame, staff: pd.DataFrame) -> pd.DataFrame:
    """`responses` with each person's campuses for the session: the ones
    their availability names, else their profile's (the Staff tab's
    Campuses); blank still means any campus."""
    if resp.empty or "Campuses" not in staff:
        return resp
    profile = dict(zip(staff["Staff"], staff["Campuses"]))
    own = resp["Campuses"].fillna("").astype(str).str.strip()
    return resp.assign(Campuses=[c if c else str(profile.get(n, "") or "").strip()
                                 for n, c in zip(resp["Staff"], own)])


def coverage(resp: pd.DataFrame, target: int) -> pd.DataFrame:
    """One row per slot, in day then period order: how many are available,
    who, and how many short of `target`."""
    out = []
    for d in DAYS:
        for p in PERIODS:
            who = sorted(resp.loc[resp[slot(d, p)], "Staff"]) if not resp.empty else []
            out.append({"Day": cfg.AVAILABILITY_DAYS[d], "Period": p, "Slot": slot(d, p),
                        "Available": len(who), "Who": who, "Short": max(target - len(who), 0)})
    return pd.DataFrame(out)


@dataclass(frozen=True)
class Summary:
    respondents: int
    below_target: int
    slots: int
    thinnest: int
    thinnest_slots: list[str]
    best: int
    best_slots: list[str]


def summarise(cov: pd.DataFrame, n_respondents: int) -> Summary:
    lo, hi = int(cov["Available"].min()), int(cov["Available"].max())
    return Summary(
        respondents=n_respondents,
        below_target=int((cov["Short"] > 0).sum()),
        slots=len(cov),
        thinnest=lo,
        thinnest_slots=list(cov.loc[cov["Available"] == lo, "Slot"]),
        best=hi,
        best_slots=list(cov.loc[cov["Available"] == hi, "Slot"]),
    )


def by_day(resp: pd.DataFrame, cov: pd.DataFrame) -> pd.DataFrame:
    """Per day: people available at some point that day, and the weakest
    slot (fewest available in any one period)."""
    return pd.DataFrame([
        {"Day": cfg.AVAILABILITY_DAYS[d],
         "At some point": int(resp[[slot(d, p) for p in PERIODS]].any(axis=1).sum()) if not resp.empty else 0,
         "Weakest slot": int(cov.loc[cov["Day"] == cfg.AVAILABILITY_DAYS[d], "Available"].min())}
        for d in DAYS
    ])


def by_period(resp: pd.DataFrame, cov: pd.DataFrame) -> pd.DataFrame:
    """Per time period: people available in it on some day, and the weakest
    day for it."""
    return pd.DataFrame([
        {"Period": p,
         "At some point": int(resp[[slot(d, p) for d in DAYS]].any(axis=1).sum()) if not resp.empty else 0,
         "Weakest slot": int(cov.loc[cov["Period"] == p, "Available"].min())}
        for p in PERIODS
    ])


def entry(availability: pd.DataFrame, staff: str, session: str, slots: set[str],
          email: str = "", notes: str = "", block: str = ALL, campuses=()) -> tuple[str | None, dict]:
    """One person's availability for a session (or one block of it) as a
    row: (the ID of their existing row for that session and block to update
    — the last one if there are several — or None for a new row, and the
    values). Every slot gets TRUE or FALSE, so a slot untouched on a
    resubmission is cleared rather than kept."""
    block = block_of(block)
    values = {"Staff": staff, "Email": email, "Session": session, "Block": block,
              "Campuses": "; ".join(campuses), "Notes": notes,
              **{s: "TRUE" if s in slots else "FALSE" for s in SLOTS}}
    blocks = availability["Block"].map(block_of) if "Block" in availability else pd.Series(ALL, availability.index)
    mine = availability[(availability["Staff"] == staff) & (availability["Session"] == session) & (blocks == block)]
    return (mine["ID"].iloc[-1] if not mine.empty else None), values
