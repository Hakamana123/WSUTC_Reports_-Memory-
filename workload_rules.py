"""A staff member's workload over a year, against their annual target.

Pure functions over DataFrames of stored strings — no Streamlit, no Sheet.

How a person's year is worked out:
  * target   = their role's DI hrs/wk × FTE × 36 weeks (576 h for a
               full-time Teacher);
  * teaching = for every block in the Calendar, the DI hrs/wk of their
               teaching lines in that block × the block's teaching weeks
               (a line for block "All" counts in each block);
  * duties   = higher duties and other duties, in hours:
                 - acting in a more senior role: the DI hours that role
                   doesn't teach, per week (Teacher → Subject Coordinator
                   16 → 10 = 6 h/wk), × FTE;
                 - anything else (or acting role N/A): the hrs/wk entered;
               × the weeks it covers (the whole block, or the "Weeks" given,
               counted from the block's start);
  * total    = teaching + duties — the projected year, compared with the
               target: within ±5 % is on track, otherwise off track (over or
               under).
  * to date  = the same sums, counting only the weeks of each block that
               have passed by the "as at" date; left = target − to date.

Teaching in several disciplines is simply several lines; everything adds up
to one row per person.
"""

from __future__ import annotations

import pandas as pd

import workload_config as cfg

STATUS_ON = "🟢 On track"
STATUS_OVER = "🔴 Off track — over"
STATUS_UNDER = "🟡 Off track — under"
STATUS_CASUAL = "⚪ Casual"
STATUSES = [STATUS_ON, STATUS_OVER, STATUS_UNDER, STATUS_CASUAL]

# "Now", at the As at date (see pace)
PACE_ON = "🟢 On pace"
PACE_BEHIND = "🟡 Behind — can catch up"
PACE_SHORT = "🟠 Can't reach target"
PACE_AHEAD = "🔴 Ahead — heading over"
PACE_NONE = "⚪ No target"
PACES = [PACE_ON, PACE_BEHIND, PACE_SHORT, PACE_AHEAD, PACE_NONE]
PACE_COLOURS = {PACE_ON: cfg.BAND_COLOURS[cfg.BAND_HEALTHY], PACE_BEHIND: cfg.BAND_COLOURS[cfg.BAND_LIGHT],
                PACE_SHORT: "#f58518", PACE_AHEAD: cfg.BAND_COLOURS[cfg.BAND_OVER],
                PACE_NONE: cfg.BAND_COLOURS[cfg.BAND_CASUAL]}

DUTIES = "HDA / other duties"


def num(value) -> float:
    """A stored cell as a number; blank / junk counts as 0."""
    try:
        v = float(str(value).strip())
    except ValueError:
        return 0.0
    return 0.0 if pd.isna(v) else v


def fte(value) -> float:
    v = num(value)
    return v if 0 < v <= 1 else 1.0


def weekly_di(role: str) -> float | None:
    """Full-time DI hrs/wk for the role. None = no limit (casual)."""
    return cfg.ROLES.get(role, cfg.ROLES[cfg.DEFAULT_ROLE])


def role_limit(role: str, fte_: float) -> float | None:
    """Full-time DI hrs/wk for the role, scaled by FTE. None = no limit (casual)."""
    di = weekly_di(role)
    return None if di is None else di * fte_


def annual_target(role: str, fte_: float) -> float | None:
    limit = role_limit(role, fte_)
    return None if limit is None else limit * cfg.ANNUAL_WEEKS


def in_block(line_block: str, block: str) -> bool:
    b = str(line_block).strip()
    return b in ("", cfg.ALL_BLOCKS) or b == block


def session_of(year: int, session: str) -> str:
    return f"{year % 100:02d} {session}"


def year_sessions(yy: str) -> list[str]:
    return [f"{yy} {s}" for s in cfg.SESSIONS]


def in_year(session, yy: str) -> bool:
    return str(session).startswith(f"{yy} ")


def default_session(today: pd.Timestamp | None = None) -> str:
    """Summer Dec–Feb, Autumn Mar–Jun, Spring Jul–Nov. Summer is labelled by
    calendar year (Dec 2026 → 26 SUM, Jan 2027 → 27 SUM)."""
    t = today or pd.Timestamp.today()
    if t.month >= 12 or t.month <= 2:
        return session_of(t.year, "SUM")
    return session_of(t.year, "AUT" if t.month <= 6 else "SPR")


def calendar_fill(calendar: pd.DataFrame, yy: str) -> tuple[list[dict], dict[str, dict]]:
    """What the Calendar button does for year `yy`: (new rows for the year's
    blocks not yet in the Calendar, {ID: values} for existing rows whose start
    date or weeks are blank and are in cfg.BLOCK_DATES). Not saved."""
    have = {(s, str(b).strip()): i for i, s, b in zip(calendar["ID"], calendar["Session"], calendar["Block"])}
    new, updates = [], {}
    for s in year_sessions(yy):
        for b in cfg.SESSION_BLOCKS[s.partition(" ")[2]]:
            start, weeks = cfg.BLOCK_DATES.get((s, b), ("", ""))
            if (s, b) not in have:
                new.append({"Session": s, "Block": b, "Start date": start, "Teaching weeks": str(weeks)})
    for _, r in calendar[calendar["Session"].map(lambda s: in_year(s, yy)).astype(bool)].iterrows():
        known = cfg.BLOCK_DATES.get((r["Session"], str(r["Block"]).strip()))
        if not known:
            continue
        vals = {}
        if not str(r["Start date"]).strip():
            vals["Start date"] = known[0]
        if not str(r["Teaching weeks"]).strip():
            vals["Teaching weeks"] = str(known[1])
        if vals:
            updates[r["ID"]] = vals
    return new, updates


def session_sort_key(s: str) -> tuple[int, int]:
    yy, _, name = str(s).partition(" ")
    order = cfg.SESSIONS.index(name) if name in cfg.SESSIONS else 9
    return (int(yy) if yy.isdigit() else 0, order)


# --------------------------------------------------------------------------
# calendar
# --------------------------------------------------------------------------


def calendar_blocks(calendar: pd.DataFrame, yy: str) -> list[dict]:
    """The year's blocks in order: {Session, Block, start (Timestamp | None), weeks}.
    A year with nothing in the Calendar uses the known dates in cfg.BLOCK_DATES."""
    rows = []
    for _, r in calendar[calendar["Session"].map(lambda s: in_year(s, yy)).astype(bool)].iterrows():
        start = pd.to_datetime(r["Start date"], errors="coerce")
        rows.append({"Session": r["Session"], "Block": str(r["Block"]).strip(),
                     "start": None if pd.isna(start) else start, "weeks": num(r["Teaching weeks"])})
    if not rows:
        rows = [{"Session": s, "Block": b, "start": pd.Timestamp(start), "weeks": float(weeks)}
                for (s, b), (start, weeks) in cfg.BLOCK_DATES.items() if in_year(s, yy)]
    return sorted(rows, key=lambda r: (session_sort_key(r["Session"]), r["Block"]))


def elapsed_weeks(start: pd.Timestamp | None, weeks: float, as_at: pd.Timestamp) -> float:
    """Teaching weeks of a block that have passed by `as_at` (inclusive)."""
    if start is None or weeks <= 0:
        return 0.0
    days = (pd.Timestamp(as_at).normalize() - start.normalize()).days + 1
    return min(max(days / 7, 0.0), weeks)


def calendar_gaps(allocations: pd.DataFrame, adjustments: pd.DataFrame,
                  calendar: pd.DataFrame, yy: str) -> list[str]:
    """Session · block pairs with teaching or duties this year but no weeks in
    the Calendar — their hours count as zero until the Calendar is filled in."""
    have = {(r["Session"], r["Block"]) for r in calendar_blocks(calendar, yy) if r["weeks"] > 0}
    used = set()
    for t in (allocations, adjustments):
        for s, b in zip(t["Session"], t["Block"]):
            if in_year(s, yy):
                every = cfg.SESSION_BLOCKS.get(str(s).partition(" ")[2], cfg.BLOCKS)
                for blk in (every if str(b).strip() in ("", cfg.ALL_BLOCKS) else [str(b).strip()]):
                    used.add((s, blk))
    return [f"{s} B{b}" for s, b in sorted(used - have, key=lambda sb: (session_sort_key(sb[0]), sb[1]))]


# --------------------------------------------------------------------------
# one person's year
# --------------------------------------------------------------------------


def _acting(adj_row) -> str | None:
    """The role acted in, if this is a higher-duties row with a real one."""
    acting = str(adj_row["Acting role"]).strip()
    if adj_row["Type"] == cfg.HIGHER_DUTIES and acting in cfg.ROLES and acting != cfg.NOT_ACTING:
        return acting
    return None


def duty_hours_per_week(adj_row, role: str, fte_: float) -> float:
    """Hours/week an adjustment takes out of teaching."""
    acting = _acting(adj_row)
    if acting:
        own, act = weekly_di(role), weekly_di(acting)
        if own is not None and act is not None:
            return max(0.0, own - act) * fte_
    return num(adj_row["DI relief hrs/wk"])


def describe_adjustment(a) -> str:
    acting = _acting(a)
    what = f"Acting {acting}" if acting else f"{a['Type']} {num(a['DI relief hrs/wk']):g}h/wk"
    where = a["Session"] + (f" B{a['Block']}" if str(a["Block"]).strip() not in ("", cfg.ALL_BLOCKS) else "")
    weeks = f", {num(a['Weeks']):g} wk" if num(a["Weeks"]) > 0 else ""
    return f"{what} ({where}{weeks})"


def status(total: float, target: float | None) -> str:
    if target is None:
        return STATUS_CASUAL
    band = target * cfg.ON_TRACK_TOLERANCE
    if total > target + band + 1e-9:
        return STATUS_OVER
    if total < target - band - 1e-9:
        return STATUS_UNDER
    return STATUS_ON


def pace(to_date: float, expected: float | None, left: float | None, possible: float | None) -> str:
    """Where someone stands now. `expected` = hours they'd have by now if the
    target were spread evenly over the year's teaching weeks; `possible` =
    the most they can still do (role limit × FTE × the weeks still to come).
    Can't reach the target beats behind; casuals have no target."""
    if expected is None or left is None:
        return PACE_NONE
    if possible is not None and left > possible + 1e-9:
        return PACE_SHORT
    band = expected * cfg.PACE_TOLERANCE
    if to_date > expected + band + 1e-9:
        return PACE_AHEAD
    if to_date < expected - band - 1e-9:
        return PACE_BEHIND
    return PACE_ON


def _rows_of(table, name: str, sessions=None) -> list[dict]:
    """One person's rows of `table` (a DataFrame, or the person's rows already
    as a list of dicts — see by_staff), optionally only for `sessions`."""
    if isinstance(table, pd.DataFrame):
        table = table[table["Staff"] == name].to_dict("records")
    return [r for r in table if sessions is None or r["Session"] in sessions]


def by_staff(table: pd.DataFrame) -> dict[str, list[dict]]:
    """{name: their rows as dicts}: split once, so the per-person sums below
    don't filter the whole table again for every person."""
    out: dict[str, list[dict]] = {}
    for r in table.to_dict("records"):
        out.setdefault(r["Staff"], []).append(r)
    return out


def person_year(
    staff: dict,
    allocations: pd.DataFrame,
    adjustments: pd.DataFrame,
    blocks: list[dict],
    as_at: pd.Timestamp,
    plan: dict | None = None,
) -> dict:
    """Everything the dashboard shows for one person over the year whose
    Calendar blocks are `blocks`. The tables may be whole; they're filtered here.
    `plan` is their Year plan row for that year, if any."""
    name = staff["Staff"]
    role = staff.get("Role", "")
    f = fte(staff.get("FTE"))
    plan = plan or {}
    sessions = {b["Session"] for b in blocks}

    alloc = _rows_of(allocations, name, sessions)
    adj = _rows_of(adjustments, name, sessions)

    teaching = teaching_done = duties = duties_done = 0.0
    by_discipline: dict[str, float] = {}
    by_session: dict[str, float] = {s: 0.0 for s in cfg.SESSIONS}
    for blk in blocks:
        s, b, w = blk["Session"], blk["Block"], blk["weeks"]
        done = elapsed_weeks(blk["start"], w, as_at)
        sname = s.partition(" ")[2]
        for r in alloc:
            if r["Session"] != s or not in_block(r["Block"], b):
                continue
            h = num(r["DI hrs/wk"])
            teaching += h * w
            teaching_done += h * done
            d = r["Discipline"] or "(none)"
            by_discipline[d] = by_discipline.get(d, 0.0) + h * w
            by_session[sname] += h * w
        for a in adj:
            if a["Session"] != s or not in_block(a["Block"], b):
                continue
            aw = min(num(a["Weeks"]), w) if num(a["Weeks"]) > 0 else w
            h = duty_hours_per_week(a, role, f)
            duties += h * aw
            duties_done += h * min(done, aw)
            by_session[sname] += h * aw

    # hours allocated outside the teaching lines (e.g. imported from the load
    # tracking spreadsheet) have no dates, so "to date" takes the share of
    # the year's teaching weeks that has passed
    other = num(plan.get("Other allocated (h)"))
    year_weeks = sum(b["weeks"] for b in blocks)
    year_done = sum(elapsed_weeks(b["start"], b["weeks"], as_at) for b in blocks)
    other_done = other * (year_done / year_weeks) if year_weeks else 0.0

    total = teaching + duties + other
    to_date = teaching_done + duties_done + other_done
    target = plan_target(plan, role, f)
    limit = role_limit(role, f)
    expected = target * year_done / year_weeks if target is not None and year_weeks else None
    possible = None if limit is None else limit * (year_weeks - year_done)
    return {
        "Staff": name,
        "Role": role,
        "FTE": f,
        "Supervisor": staff.get("Supervisor", ""),
        "Status": status(total, target),
        "Target": target,
        "Teaching": teaching,
        "Duties": duties,
        "Other": other,
        "Total": total,
        "Variance": None if target is None else total - target,
        "To date": to_date,
        "Left": None if target is None else target - to_date,
        "Expected to date": expected,
        "Possible left": possible,
        "Now": pace(to_date, expected, None if target is None else target - to_date, possible),
        "Avg hrs/wk": total / cfg.ANNUAL_WEEKS,
        **{s: by_session[s] for s in cfg.SESSIONS},
        "by_discipline": by_discipline,
        "Disciplines": " · ".join(
            f"{d} {h:g}h" for d, h in sorted(by_discipline.items(), key=lambda kv: -kv[1])
        ),
        "Acting": ", ".join(sorted({a for a in (_acting(r) for r in adj) if a})),
        "Adjustments": "; ".join(describe_adjustment(a) for a in adj),
        "Plan": plan.get("Plan", ""),
        "Summer hrs needed": num(plan.get("Summer hrs needed")) or None,
        "Likelihood": plan.get("Likelihood", ""),
        "Plan subject": plan.get("Subject", ""),
        "Plan notes": plan.get("Notes", ""),
    }


def plan_target(plan: dict, role: str, fte_: float) -> float | None:
    """The Year plan's target if one is entered (0 counts — e.g. on leave all
    year), otherwise role × FTE × 36."""
    if str(plan.get("Target (h)", "")).strip():
        return num(plan["Target (h)"])
    return annual_target(role, fte_)


def year_label(yy: str) -> str:
    """"26" → "2026", the Year plan's Year column."""
    return f"20{yy}"


def plans_by_staff(plans: pd.DataFrame, yy: str) -> dict[str, dict]:
    """{name: Year plan row} for the year; the last row wins if someone has two."""
    rows = plans[plans["Year"].astype(str).str.strip() == year_label(yy)]
    return {r["Staff"]: r for r in rows.to_dict("records")}


def summarise_year(
    staff: pd.DataFrame,
    allocations: pd.DataFrame,
    adjustments: pd.DataFrame,
    calendar: pd.DataFrame,
    yy: str,
    as_at: pd.Timestamp,
    plans: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """One row per active staff member for the year."""
    blocks = calendar_blocks(calendar, yy)
    by_name = {} if plans is None else plans_by_staff(plans, yy)
    active = staff[staff["Active"].str.upper() != "FALSE"]
    al, ad = by_staff(allocations), by_staff(adjustments)
    rows = [person_year(s, al.get(s["Staff"], []), ad.get(s["Staff"], []), blocks, as_at, by_name.get(s["Staff"]))
            for s in active.to_dict("records")]
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------
# year grid: one row per person, one column per block
# --------------------------------------------------------------------------


def grid_labels() -> list[str]:
    return [label for _, _, label in cfg.GRID_BLOCKS]


def current_block(calendar: pd.DataFrame, yy: str, as_at: pd.Timestamp) -> str | None:
    """The grid label of the block `as_at` falls in, or None (a break, or no dates)."""
    labels = {(f"{yy} {s}", b): label for s, b, label in cfg.GRID_BLOCKS}
    day = pd.Timestamp(as_at).normalize()
    for blk in calendar_blocks(calendar, yy):
        if blk["start"] is None or blk["weeks"] <= 0:
            continue
        if blk["start"] <= day < blk["start"] + pd.Timedelta(days=7 * blk["weeks"]):
            return labels.get((blk["Session"], blk["Block"]))
    return None


def _duty_label(a, hours: float) -> str:
    acting = _acting(a)
    what = f"Acting {cfg.ROLE_SHORT.get(acting, acting)}" if acting else cfg.ADJUSTMENT_SHORT.get(a["Type"], a["Type"])
    hrs = f" {hours:g}h" if hours else ""
    weeks = f" ({num(a['Weeks']):g} wk)" if num(a["Weeks"]) > 0 else ""
    return what + hrs + weeks


def person_blocks(staff: dict, allocations: pd.DataFrame, adjustments: pd.DataFrame,
                  calendar: pd.DataFrame, yy: str) -> dict[str, dict]:
    """{grid label: {"what", "hours", "load"}} for one person's blocks in year `yy`.

    what  = subject codes (tagged with the program when it isn't their home
            discipline), then duties with their hours ("Acting SC 24h");
    hours = the block's total: DI hrs/wk × the block's teaching weeks, plus
            each duty's hrs/wk × the weeks it covers (as in person_year);
    load  = hours ÷ the role's allowance for the block (limit × FTE × its
            weeks): 1 = exactly at the limit, above 1 = over. None for
            casuals (no limit) or a block with no weeks in the Calendar.
    Blocks with nothing in them are left out."""
    name, role, home = staff["Staff"], staff.get("Role", ""), str(staff.get("Home discipline", "")).strip()
    f = fte(staff.get("FTE"))
    limit = role_limit(role, f)
    weeks = {(c["Session"], c["Block"]): c["weeks"] for c in calendar_blocks(calendar, yy)}
    alloc = _rows_of(allocations, name)
    adj = _rows_of(adjustments, name)
    out = {}
    for s, b, label in cfg.GRID_BLOCKS:
        session = f"{yy} {s}"
        w = weeks.get((session, b), 0.0)
        subjects, duties, hours = [], [], 0.0
        for r in alloc:
            if r["Session"] != session or not in_block(r["Block"], b):
                continue
            hours += num(r["DI hrs/wk"]) * w
            disc = str(r["Discipline"]).strip()
            subj = str(r["Subject"]).strip() or disc or "(no subject)"
            if disc and home and disc != home and subj != disc:
                subj += f" ({disc})"
            if subj not in subjects:
                subjects.append(subj)
        for a in adj:
            if a["Session"] != session or not in_block(a["Block"], b):
                continue
            aw = min(num(a["Weeks"]), w) if num(a["Weeks"]) > 0 else w
            h = duty_hours_per_week(a, role, f) * aw
            hours += h
            duties.append(_duty_label(a, h))
        if subjects or duties:
            allowance = None if limit is None else limit * w
            out[label] = {"what": " · ".join([", ".join(subjects)] * bool(subjects) + duties), "hours": hours,
                          "load": hours / allowance if allowance else None}
    return out


def period_loads(staff: pd.DataFrame, allocations: pd.DataFrame, adjustments: pd.DataFrame,
                 calendar: pd.DataFrame, yy: str, labels: list[str]) -> pd.DataFrame:
    """One row per active staff member for a stretch of the year — one block,
    or a session's blocks (grid `labels`): Staff, Role, Hours (teaching +
    duties, as in person_blocks), Allowance (the role's limit × FTE × those
    blocks' weeks; None for casuals), Load (Hours ÷ Allowance, None without
    an allowance), Band (block_band; "" when they have nothing in it) and
    What (subjects and duties, per block when there are several)."""
    weeks = {(c["Session"], c["Block"]): c["weeks"] for c in calendar_blocks(calendar, yy)}
    by_label = {lb: (s, b) for s, b, lb in cfg.GRID_BLOCKS}
    w = sum(weeks.get((f"{yy} {by_label[lb][0]}", by_label[lb][1]), 0.0) for lb in labels)
    rows = []
    al, ad = by_staff(allocations), by_staff(adjustments)
    for st_ in staff[staff["Active"].str.upper() != "FALSE"].to_dict("records"):
        blocks = person_blocks(st_, al.get(st_["Staff"], []), ad.get(st_["Staff"], []), calendar, yy)
        mine = {lb: blocks[lb] for lb in labels if lb in blocks}
        hours = sum(c["hours"] for c in mine.values())
        limit = role_limit(st_.get("Role", ""), fte(st_.get("FTE")))
        allowance = None if limit is None or w <= 0 else limit * w
        load = hours / allowance if allowance else None
        what = (next(iter(mine.values()))["what"] if len(labels) == 1 and mine
                else " | ".join(f"{lb}: {c['what']}" for lb, c in mine.items()))
        rows.append({"Staff": st_["Staff"], "Role": st_.get("Role", ""), "Hours": hours, "Allowance": allowance,
                     "Load": load, "Band": block_band(load) if mine else "", "What": what})
    return pd.DataFrame(rows, columns=["Staff", "Role", "Hours", "Allowance", "Load", "Band", "What"])


def block_band(load: float | None) -> str:
    """Over / Healthy / Light for a block's load; Casual for no load (no limit,
    or no weeks in the Calendar)."""
    if load is None:
        return cfg.BAND_CASUAL
    if load > 1 + 1e-9:
        return cfg.BAND_OVER
    return cfg.BAND_HEALTHY if load >= cfg.BLOCK_HEALTHY_FROM - 1e-9 else cfg.BAND_LIGHT


def over_limit(load: dict[tuple[str, str], float | None]) -> set[tuple[str, str]]:
    """The (name, label) blocks whose load is above the role's allowance."""
    return {k for k, v in load.items() if v is not None and v > 1 + 1e-9}


def year_grid(staff: pd.DataFrame, allocations: pd.DataFrame, adjustments: pd.DataFrame,
              calendar: pd.DataFrame, yy: str) -> tuple[pd.DataFrame, dict[tuple[str, str], float | None]]:
    """(grid, load) for every active staff member in year `yy`.

    grid: Staff, Role, Program (home discipline), then per block in calendar
    order "<label>" (what they do) and "<label> h" (the block's total hours;
    blank if nothing).
    load: {(name, label): hours ÷ allowance, or None} for every block with
    something in it — see person_blocks."""
    active = staff[staff["Active"].str.upper() != "FALSE"]
    rows, load = [], {}
    al, ad = by_staff(allocations), by_staff(adjustments)
    for s in active.to_dict("records"):
        blocks = person_blocks(s, al.get(s["Staff"], []), ad.get(s["Staff"], []), calendar, yy)
        row = {"Staff": s["Staff"], "Role": s.get("Role", ""), "Program": s.get("Home discipline", "")}
        for label in grid_labels():
            cell = blocks.get(label)
            row[label] = cell["what"] if cell else ""
            row[f"{label} h"] = cell["hours"] if cell else None
            if cell:
                load[(s["Staff"], label)] = cell["load"]
        rows.append(row)
    cols = ["Staff", "Role", "Program"] + [c for label in grid_labels() for c in (label, f"{label} h")]
    return pd.DataFrame(rows, columns=cols), load


def orphans(staff: pd.DataFrame, table: pd.DataFrame) -> list[str]:
    """Names on allocation / adjustment rows that aren't on the staff list."""
    known = set(staff["Staff"])
    return sorted({n for n in table["Staff"] if n and n not in known})
