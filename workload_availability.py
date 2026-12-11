"""Teaching availability: when each person can teach, and how well each
day × time slot is covered.

One row per person per session in `wl_availability`, a TRUE in each slot
column (`workload_config.AVAILABILITY_SLOTS`) they can teach. Coverage is
never stored: it's counted here from those rows, against a target number of
people per slot that the viewer sets.
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

import workload_config as cfg

SLOTS = cfg.AVAILABILITY_SLOTS
DAYS = list(cfg.AVAILABILITY_DAYS)          # "Mon", …
PERIODS = cfg.AVAILABILITY_PERIODS


def slot(day: str, period: str) -> str:
    return f"{day} {period}"


def ticked(value) -> bool:
    """A slot cell as the Sheet stores it: only TRUE counts; blank is no."""
    return str(value).strip().upper() == "TRUE"


def responses(availability: pd.DataFrame, session: str, staff=None) -> tuple[pd.DataFrame, list[str]]:
    """Each person's availability for `session`: one row per person — the
    last one in the table if they have several — with the slot columns as
    booleans. Optionally only the named staff. Also returns the names that
    had more than one row, so the page can point them out."""
    rows = availability[(availability["Session"] == session) & (availability["Staff"].str.strip() != "")]
    if staff is not None:
        rows = rows[rows["Staff"].isin(staff)]
    dupes = sorted(rows.loc[rows["Staff"].duplicated(), "Staff"].unique())
    rows = rows.drop_duplicates("Staff", keep="last").copy()
    for s in SLOTS:
        rows[s] = rows[s].map(ticked) if s in rows else False
    rows["Slots"] = rows[SLOTS].sum(axis=1).astype(int)
    return rows.sort_values("Staff").reset_index(drop=True), dupes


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
          email: str = "", notes: str = "") -> tuple[str | None, dict]:
    """One person's availability for a session as a row: (the ID of their
    existing row to update — the last one if there are several — or None for
    a new row, and the values). Every slot gets TRUE or FALSE, so a slot
    untouched on a resubmission is cleared rather than kept."""
    values = {"Staff": staff, "Email": email, "Session": session, "Notes": notes,
              **{s: "TRUE" if s in slots else "FALSE" for s in SLOTS}}
    mine = availability[(availability["Staff"] == staff) & (availability["Session"] == session)]
    return (mine["ID"].iloc[-1] if not mine.empty else None), values
