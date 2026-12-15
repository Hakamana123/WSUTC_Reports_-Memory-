"""The College's class list from timetabling — the workbook sent before each
session ("Subject List - Autumn Blocks - 2027") — read into Timetable classes.

One tab per program (7189, 7190, …), one row per *meeting*: a subject
offering (``GEDU1001_AB1_2027_CA_-_1``), its activity (``WK`` workshop,
``PR`` practical, …) and the meeting (``01-P1``, ``01-P2``, ``01-P3``: group
01's three meetings a week). Each group has one teacher, so the meetings of a
group share a group key (``Ref`` up to ``-P``) and are assigned together.

Every meeting becomes one class: its day, the time period its start falls in,
campus, program, subject, and DI hrs/wk = hours a meeting × its teaching
weeks ÷ the block's weeks — so a group meeting three times a week, 3 h each,
for 4 + 4 + 3 weeks counts 33 h over a 4-week block. Room, class size and an
off-period start go in Notes. ``Ref`` keeps the meeting's code, so the same
list uploaded again updates its classes rather than adding them twice.

Headers are found by name on each tab; tabs without them are skipped.
Nothing is saved here: `changes` says what loading would add and update.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import pandas as pd

import workload_config as cfg
import workload_subjects as wsub

# Campus names in the class list → the app's
CAMPUS_NAMES = {"bankstown city": "Bankstown", "pc - macquarie st": "Parramatta", "parramatta city": "Parramatta",
                "ca": "Campbelltown", "kw": "Kingswood", "lv": "Liverpool", "online": "Online"}
DAY_NAMES = {d.lower(): d for d in cfg.AVAILABILITY_DAYS} | {
    name.lower(): d for d, name in cfg.AVAILABILITY_DAYS.items()}
# what a class keeps from the list; Staff is the app's, never overwritten
COLUMNS = ["Session", "Block", "Day", "Time", "Campus", "Discipline", "Subject", "DI hrs/wk", "Notes"]

_HEADERS = {
    "code": ["subject code"], "session": ["session"], "program": ["program"],
    "name": ["subject description"], "group": ["activity group code"], "activity": ["activity code"],
    "cohort": ["cohort group"], "campus": ["campus"], "day": ["day of week"], "start": ["start time"],
    "weeks": ["teaching weeks"], "minutes": ["duration"], "room": ["location"], "staff": ["staff"],
    "size": ["size"],
}
_NEEDED = ["code", "session", "activity", "day", "start", "campus"]


@dataclass
class ClassList:
    meetings: pd.DataFrame                 # one row per meeting: Ref + COLUMNS + Staff given in the list
    skipped: list[str] = field(default_factory=list)          # rows that couldn't be read, and why
    programs: dict[str, str] = field(default_factory=dict)    # program code → name, as found
    unknown_programs: list[str] = field(default_factory=list)
    unknown_campuses: list[str] = field(default_factory=list)
    subjects: dict[str, str] = field(default_factory=dict)    # code → name in the list
    tabs: list[str] = field(default_factory=list)


def _period_starts() -> dict[str, int]:
    """{"8-11am": 480, "11:30am-2:30pm": 690, …}: when each time period starts, in minutes."""
    out = {}
    for p in cfg.AVAILABILITY_PERIODS:
        start, end = p.split("-")
        half = re.sub(r"[\d:]", "", end)
        start = start if re.search(r"[ap]m$", start) else start + half
        h, m = (start[:-2].split(":") + ["0"])[:2]
        out[p] = (int(h) % 12 + (12 if start.endswith("pm") else 0)) * 60 + int(m)
    return out


PERIOD_STARTS = _period_starts()


def minutes(value) -> int | None:
    """"08:00", "11:30:00", 0.5 (Excel's time of day) → minutes after midnight."""
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    if isinstance(value, (int, float)):
        return round(float(value) * 24 * 60) if 0 <= float(value) < 1 else None
    if hasattr(value, "hour"):
        return value.hour * 60 + value.minute
    m = re.match(r"\s*(\d{1,2})[:.](\d{2})", str(value))
    return int(m.group(1)) * 60 + int(m.group(2)) if m else None


def period_of(start: int) -> str:
    """The time period a class starting at `start` (minutes) belongs in: the
    last one that has begun by then (a 9:00 lab → 8-11am; 5:30pm → 3-6pm)."""
    begun = [p for p, s in PERIOD_STARTS.items() if s <= start]
    return begun[-1] if begun else next(iter(PERIOD_STARTS))


def _clock(mins: int) -> str:
    h, m = divmod(mins, 60)
    return f"{(h - 1) % 12 + 1}:{m:02d}{'am' if h < 12 else 'pm'}"


def campus_of(value: str) -> str | None:
    v = str(value).strip()
    if v.lower() in CAMPUS_NAMES:
        return CAMPUS_NAMES[v.lower()]
    return next((c for c in cfg.CAMPUSES if v.lower().startswith(c.lower())), None)


def block_of(label: str, year: str) -> tuple[str, str] | None:
    """"AB1", "27" → ("27 AUT", "1")."""
    return next(((f"{year} {s}", b) for s, b, lb in cfg.GRID_BLOCKS if lb == str(label).strip().upper()), None)


def group_of(ref: str) -> str:
    """A meeting's group: its Ref without the meeting number ("… WK 01-P2" → "… WK 01")."""
    return re.sub(r"-P\d+$", "", str(ref).strip())


def _text(v) -> str:
    return "" if v is None or (isinstance(v, float) and pd.isna(v)) else str(v).strip()


def _num(v) -> float | None:
    try:
        return float(_text(v))
    except ValueError:
        return None


def _fmt(x: float) -> str:
    return f"{x:.3f}".rstrip("0").rstrip(".")


def parse(file, labels: dict[str, str] | None = None, staff: set[str] | None = None) -> ClassList:
    """Read the class list (a path or file-like). `labels`: code → how the app
    names the subject ("GEDU1001 Introduction to University Life"), else the
    list's own name is used. `staff`: names in the app, so a teacher already
    named in the list is kept only if the app knows them."""
    sheets = pd.read_excel(file, sheet_name=None, header=None, dtype=object)
    out = ClassList(pd.DataFrame())
    rows = []
    for tab, raw in sheets.items():
        head_row = next((i for i in range(min(len(raw), 15))
                         if "subject code" in [_text(v).lower() for v in raw.iloc[i]]), None)
        if head_row is None:
            continue
        head = [_text(v).lower() for v in raw.iloc[head_row]]
        col = {k: next((head.index(n) for n in names if n in head), None) for k, names in _HEADERS.items()}
        if any(col[k] is None for k in _NEEDED):
            out.skipped.append(f"Tab {tab}: no " + ", ".join(_HEADERS[k][0] for k in _NEEDED if col[k] is None))
            continue
        out.tabs.append(str(tab))
        for i in range(head_row + 1, len(raw)):
            r = raw.iloc[i]
            get = (lambda k: r.iloc[col[k]] if col[k] is not None else None)
            offering = _text(get("code"))
            if not offering:
                continue
            where = f"Tab {tab} row {i + 1} ({offering})"
            code = wsub.code_of(offering.split("_")[0]) or offering.split("_")[0].upper()
            year = re.search(r"_(20\d\d)_", offering)
            blk = block_of(_text(get("session")), year.group(1)[2:] if year else "")
            if not year or not blk:
                out.skipped.append(f"{where}: can't tell the year and block ({_text(get('session'))})")
                continue
            day = DAY_NAMES.get(_text(get("day")).lower()[:3]) or DAY_NAMES.get(_text(get("day")).lower())
            start = minutes(get("start"))
            if not day or start is None:
                out.skipped.append(f"{where}: no weekday or start time ({_text(get('day'))} {_text(get('start'))})")
                continue
            campus = campus_of(get("campus"))
            if not campus:
                campus = _text(get("campus"))
                if campus and campus not in out.unknown_campuses:
                    out.unknown_campuses.append(campus)
            prog_code = _text(get("program")).split(".")[0] or str(tab)
            program = cfg.PROGRAM_CODES.get(prog_code, "")
            if program:
                out.programs[prog_code] = program
            elif prog_code not in out.unknown_programs:
                out.unknown_programs.append(prog_code)
            name = re.sub(r"\s*\(WSTC\)\s*$", "", _text(get("name")))
            out.subjects.setdefault(code, name)
            mins = _num(get("minutes")) or 180
            weeks = _num(get("weeks"))
            block_weeks = cfg.BLOCK_DATES.get(blk, ("", 4))[1] or 4
            hrs = mins / 60 * (weeks if weeks else block_weeks) / block_weeks
            period = period_of(start)
            notes = []
            if start != PERIOD_STARTS[period] or mins != 180:
                notes.append(f"{_clock(start)}–{_clock(start + int(mins))}")
            if _text(get("room")) not in ("", "-"):
                notes.append(_text(get("room")).split(" - ")[0])
            if _text(get("size")):
                notes.append(f"{_text(get('size')).split('.')[0]} students")
            if weeks and weeks != block_weeks:
                notes.append(f"{_fmt(weeks)} of {block_weeks} weeks")
            who = _text(get("staff"))
            who = who if who not in ("", "-") and (staff is None or who in staff) else ""
            if _text(get("staff")) not in ("", "-") and not who:
                notes.append(f"list says: {_text(get('staff'))}")
            rows.append({
                "Ref": f"{offering} {_text(get('group'))} {_text(get('activity'))}".replace("  ", " "),
                "Session": blk[0], "Block": blk[1], "Day": day, "Time": period, "Campus": campus,
                "Discipline": program, "Subject": (labels or {}).get(code) or f"{code} {name}".strip(),
                "DI hrs/wk": _fmt(hrs), "Notes": " · ".join(notes), "Staff": who,
            })
    out.meetings = pd.DataFrame(rows, columns=["Ref"] + COLUMNS + ["Staff"])
    dup = out.meetings["Ref"].duplicated(keep="first")
    if dup.any():
        out.skipped += [f"{r}: listed twice, kept once" for r in out.meetings.loc[dup, "Ref"]]
        out.meetings = out.meetings[~dup].reset_index(drop=True)
    return out


def changes(cl: ClassList, classes: pd.DataFrame) -> tuple[list[dict], dict[str, dict], pd.DataFrame]:
    """What loading the list into `classes` would do: (new class rows without
    IDs, updates {ID: changed columns}, classes from an earlier upload — same
    sessions and blocks — that the list no longer has). A class keeps its
    teacher; the list's teacher fills in only where the app has none."""
    have = classes[classes.get("Ref", pd.Series("", index=classes.index)).astype(str).str.strip() != ""]
    by_ref = {r: row for r, row in zip(have["Ref"], have.to_dict("records"))}
    new, upd = [], {}
    for m in cl.meetings.to_dict("records"):
        old = by_ref.get(m["Ref"])
        if old is None:
            new.append(m)
            continue
        diff = {c: m[c] for c in COLUMNS if str(old.get(c, "")) != str(m[c])}
        if m["Staff"] and not str(old.get("Staff", "")).strip():
            diff["Staff"] = m["Staff"]
        if diff:
            upd[old["ID"]] = diff
    blocks = set(zip(cl.meetings["Session"], cl.meetings["Block"]))
    gone = have[[(s, b) in blocks and r not in set(cl.meetings["Ref"])
                 for s, b, r in zip(have["Session"], have["Block"], have["Ref"])]]
    return new, upd, gone.reset_index(drop=True)


def summary(cl: ClassList) -> pd.DataFrame:
    """Groups and meetings per block, program and campus — for the preview."""
    m = cl.meetings.assign(Group=cl.meetings["Ref"].map(group_of))
    return (m.groupby(["Session", "Block"]).agg(Subjects=("Subject", "nunique"), Groups=("Group", "nunique"),
                                                Meetings=("Ref", "size"),
                                                Hours=("DI hrs/wk", lambda s: sum(map(float, s))))
            .reset_index()
            .assign(Hours=lambda d: [round(h * (cfg.BLOCK_DATES.get((s, b), ("", 4))[1] or 4))
                                     for s, b, h in zip(d["Session"], d["Block"], d["Hours"])]))
