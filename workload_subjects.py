"""Subjects, and who can teach them (the teaching pool).

`wl_subjects`: one row per subject — code, name, the programs it belongs to
("All diplomas" for an elective open to every diploma), core or elective.
`wl_subject_staff`: one row per person per subject they can teach, Approved
or Interested. "Taught before" isn't stored: it's worked out here from the
Timetable and the Other teaching lines, whose Subject starts with the code.

The public seed (`SEED`) is what The College publishes: its Elective
Subjects Guide. Core subjects aren't published, so they're added by hand or
from an upload.
"""

from __future__ import annotations

import re

import pandas as pd

import workload_config as cfg

APPROVED, INTERESTED, TAUGHT = "Approved", "Interested", "Taught before"
STATUSES = [APPROVED, INTERESTED]                 # stored
RANK = {APPROVED: 0, INTERESTED: 1, TAUGHT: 2}    # best first
ALL_PROGRAMS = "All diplomas"
TYPES = ["Core", "Elective", "Preparatory"]

# The College's Elective Subjects Guide (westernsydney.edu.au, The College →
# Elective Subjects Guide), as published in Dec 2026: (code, name, block,
# programs, notes). Electives are open to every diploma except where noted.
SEED: list[tuple[str, str, str, str, str]] = [
    ("BEHV2017", "Mental Health in the Community", "3", ALL_PROGRAMS,
     "Recommended for Social Sciences → Bachelor of Policing"),
    ("BIOS1040", "Natural Science", "3", ALL_PROGRAMS, "Has a practical component"),
    ("BLDG1019", "Construction Site Administration", "3", ALL_PROGRAMS, ""),
    ("CULT1028", "Introduction to Criminology and Justice", "3", ALL_PROGRAMS, ""),
    ("DESN1023", "Visual Media Design", "3", ALL_PROGRAMS, ""),
    ("ECON1015", "Understanding the Economic Context of Enterprises", "3", ALL_PROGRAMS,
     "Recommended for Creative Industries → Screen Media"),
    ("EDUC1013", "Sociology for Educators", "3", ALL_PROGRAMS, ""),
    ("HUMN1072", "The Human Experience: Fundamentals of Arts and Humanities", "3", ALL_PROGRAMS, ""),
    ("MATH1039", "Engineering Mathematics and Statistics", "3", ALL_PROGRAMS, ""),
    ("MATH1042", "Mathematics for the Digital World", "3", ALL_PROGRAMS, ""),
    ("NATS1029", "Human Anatomy and Physiology 1", "3", ALL_PROGRAMS,
     "Recommended for Health Science and Science (Medical Science)"),
    ("PUBH1015", "People, Health and Society", "3", ALL_PROGRAMS, ""),
    ("BUSM1047", "The World of Sport Business", "3", "Business",
     "Business students only; recommended for Sport Management"),
    ("BIOS1041", "Fundamentals of Biotechnology", "4", ALL_PROGRAMS, "Has a practical component"),
    ("BLDG1020", "Domestic Construction", "4", ALL_PROGRAMS, ""),
    ("COMP1015", "Programming Fundamentals and Algorithmic Design", "4", ALL_PROGRAMS, ""),
    ("PROC1009", "Materials Science in Engineering", "4", ALL_PROGRAMS, ""),
    ("EDUC2015", "Education for Sustainability", "4", ALL_PROGRAMS, ""),
    ("FINC1004", "Financial Concepts and the Language of Business", "4", ALL_PROGRAMS,
     "Recommended for Creative Industries → Screen Media"),
    ("HLTH1021", "Effective Communication in Health", "4", ALL_PROGRAMS, ""),
    ("HUMN1068", "Intersectionality: Identity, Diversity and Difference", "4", ALL_PROGRAMS, ""),
    ("HUMN1073", "Understanding Contemporary Australia", "4", ALL_PROGRAMS, ""),
    ("INFO1005", "Website Design", "4", ALL_PROGRAMS, ""),
    ("NATS1030", "Human Anatomy and Physiology 2", "4", ALL_PROGRAMS,
     "Recommended for Health Science and Science (Medical Science)"),
    ("SPRT1010", "Sport for Social Development", "4", "Business",
     "Business students only; recommended for Sport Management"),
]

_CODE = re.compile(r"^\s*([A-Za-z]{4})\s?(\d{4})\b")


def norm_code(value) -> str:
    """ "behv 2017" → "BEHV2017"; anything else is just trimmed and upper-cased."""
    m = _CODE.match(str(value))
    return f"{m.group(1).upper()}{m.group(2)}" if m else str(value).strip().upper()


def code_of(text) -> str:
    """The subject code a Subject cell starts with ("BEHV2017 Mental …",
    "BEHV 2017") or "" if it doesn't start with one."""
    m = _CODE.match(str(text))
    return f"{m.group(1).upper()}{m.group(2)}" if m else ""


def label(code: str, name: str) -> str:
    return f"{code} {name}".strip()


def labels(subjects: pd.DataFrame) -> dict[str, str]:
    """{code: "CODE Name"} for the active subjects, in code order."""
    s = subjects[subjects["Active"].str.upper() != "FALSE"]
    return {c: label(c, n) for c, n in sorted(zip(s["Code"].map(norm_code), s["Subject"])) if c}


def programs_of(value) -> list[str]:
    """The programs in a Programs cell. They're separated by ; — a comma
    separates too, except inside a program's own name ("Culture, Society
    and Justice")."""
    known = {p.lower() for p in cfg.DISCIPLINES} | {ALL_PROGRAMS.lower()}
    out = []
    for part in str(value).split(";"):
        part = part.strip()
        if "," in part and part.lower() not in known:
            out += [p.strip() for p in part.split(",") if p.strip()]
        elif part:
            out.append(part)
    return out


def in_program(value, program: str) -> bool:
    """Whether a subject whose Programs cell is `value` belongs to `program`
    (an "All diplomas" subject belongs to every one)."""
    progs = programs_of(value)
    return program in progs or ALL_PROGRAMS in progs


def skills_of(value) -> list[str]:
    """Skill tags from a Skills cell ("Marketing; Statistics", commas work
    too), each once whatever its case."""
    out, seen = [], set()
    for t in str(value).replace(",", ";").split(";"):
        t = t.strip()
        if t and t.lower() not in seen:
            seen.add(t.lower())
            out.append(t)
    return out


def _tag_match(a: str, b: str) -> bool:
    a, b = a.lower(), b.lower()
    return a == b or (min(len(a), len(b)) >= 4 and (a in b or b in a))


def suggestions(staff: pd.DataFrame, subject: dict, already=(), casual_only: bool = True) -> pd.DataFrame:
    """People who could be added to a subject's pool: active staff not in
    `already` whose Skills match the subject's (one tag inside another counts,
    e.g. Marketing ~ Digital marketing), or whose home program is one the
    subject is in. Best match first. Columns: Staff, Role, Skills that match,
    Home program, Campuses, Score (2 per matching skill, 1 for the program)."""
    tags = skills_of(subject.get("Skills", ""))
    progs = [p for p in programs_of(subject.get("Programs", "")) if p != ALL_PROGRAMS]
    rows = []
    for _, r in staff.iterrows():
        name = r["Staff"]
        if (not name or name in already or str(r.get("Active", "")).upper() == "FALSE"
                or (casual_only and "casual" not in str(r["Role"]).lower())):
            continue
        hits = [s for s in skills_of(r.get("Skills", "")) if any(_tag_match(s, t) for t in tags)]
        home = r.get("Home discipline", "") in progs
        if hits or home:
            rows.append({"Staff": name, "Role": r["Role"], "Skills that match": "; ".join(hits),
                         "Home program": r.get("Home discipline", ""), "Campuses": r.get("Campuses", ""),
                         "Score": 2 * len(hits) + int(home)})
    out = pd.DataFrame(rows, columns=["Staff", "Role", "Skills that match", "Home program", "Campuses", "Score"])
    return out.sort_values(["Score", "Staff"], ascending=[False, True]).reset_index(drop=True)


def program_codes(subjects: pd.DataFrame, programs) -> set[str]:
    """The codes of the subjects in any of `programs`: their own, shared with
    other programs, and those open to all diplomas."""
    return {norm_code(c) for c, p in zip(subjects["Code"], subjects["Programs"])
            if any(in_program(p, x) for x in programs)}


def with_program(value, program: str) -> str:
    """The Programs cell with `program` added (unchanged if it's already in,
    or open to all diplomas)."""
    progs = programs_of(value)
    return "; ".join(progs if in_program(value, program) else progs + [program])


def without_program(value, program: str) -> str:
    """The Programs cell with `program` taken out. An "All diplomas" subject
    is left as it is: it can't leave one program on its own."""
    return "; ".join(p for p in programs_of(value) if p != program)


def parse_list(text: str) -> tuple[list[tuple[str, str]], list[str]]:
    """Subjects pasted one per line — "BUSM1045 Marketing Principles",
    "BUSM 1045 - Marketing", or two columns copied from Excel — as
    ([(code, name)], lines without a code). A code seen twice keeps the first."""
    found, bad, seen = [], [], set()
    for line in str(text).splitlines():
        if not line.strip():
            continue
        code = code_of(line)
        if not code:
            bad.append(line.strip())
            continue
        name = _CODE.sub("", line, count=1).strip(" \t-–—:,;|")
        if code not in seen:
            seen.add(code)
            found.append((code, name))
    return found, bad


def program_changes(subjects: pd.DataFrame, program: str, add: list[tuple[str, str]] = (),
                    remove=()) -> tuple[dict[str, dict], list[dict], dict[str, list[str]]]:
    """What to change so `program` gains the subjects in `add` ([(code,
    name)]) and loses those in `remove` (codes), leaving every other
    program's subjects alone: (updates {id: values}, new rows, notes).
    A code already in the list just gets the program added to its Programs;
    a new one becomes a Core subject in this program. notes: "already" (in
    the program already), "all" (open to all diplomas, so not taken off)."""
    rows = {}
    for _, r in subjects.iterrows():
        rows.setdefault(norm_code(r["Code"]), r)
    updates, new, notes = {}, [], {"already": [], "all": []}
    for code, name in add:
        code = norm_code(code)
        r = rows.get(code)
        if r is None:
            if code not in {n["Code"] for n in new}:
                new.append({"Code": code, "Subject": name, "Programs": program, "Type": "Core",
                            "Active": "TRUE", "Notes": ""})
        elif in_program(r["Programs"], program):
            notes["already"].append(code)
        else:
            updates[r["ID"]] = {"Programs": with_program(r["Programs"], program),
                                **({"Subject": name} if name and not str(r["Subject"]).strip() else {})}
    for code in remove:
        r = rows.get(norm_code(code))
        if r is None:
            continue
        if ALL_PROGRAMS in programs_of(r["Programs"]):
            notes["all"].append(norm_code(code))
        elif program in programs_of(r["Programs"]):
            updates[r["ID"]] = {"Programs": without_program(r["Programs"], program)}
    return updates, new, notes


def seed_rows(subjects: pd.DataFrame) -> list[dict]:
    """The public subjects not yet in the list, as rows (without IDs)."""
    have = set(subjects["Code"].map(norm_code))
    return [{"Code": c, "Subject": n, "Programs": p, "Type": "Elective", "Active": "TRUE",
             "Notes": "; ".join(x for x in (f"Block {b} elective", note) if x)}
            for c, n, b, p, note in SEED if c not in have]


def taught(classes: pd.DataFrame, allocations: pd.DataFrame) -> dict[str, set[str]]:
    """{code: names} of everyone who has a class or teaching line for that
    subject, in any year."""
    out: dict[str, set[str]] = {}
    for df in (classes, allocations):
        for name, subj in zip(df["Staff"], df["Subject"]):
            code = code_of(subj)
            if code and str(name).strip():
                out.setdefault(code, set()).add(name)
    return out


def statuses(pool: pd.DataFrame, classes: pd.DataFrame, allocations: pd.DataFrame,
             code: str) -> dict[str, str]:
    """{name: best status} for one subject: Approved / Interested from the
    pool, else Taught before."""
    code = norm_code(code)
    out = {n: TAUGHT for n in taught(classes, allocations).get(code, set())}
    rows = pool[pool["Code"].map(norm_code) == code]
    for name, status in zip(rows["Staff"], rows["Status"]):
        if name and (name not in out or RANK.get(status, 9) < RANK[out[name]]):
            out[name] = status if status in RANK else INTERESTED
    return out


def person_codes(pool: pd.DataFrame, name: str) -> dict[str, list[str]]:
    """{status: [codes]} a person is in the pool for."""
    rows = pool[pool["Staff"] == name]
    return {s: sorted({norm_code(c) for c in rows.loc[rows["Status"] == s, "Code"]}) for s in STATUSES}


def subject_people(pool: pd.DataFrame, code: str) -> dict[str, list[str]]:
    """{status: [names]} in the pool for one subject."""
    rows = pool[pool["Code"].map(norm_code) == norm_code(code)]
    return {s: sorted(set(rows.loc[rows["Status"] == s, "Staff"])) for s in STATUSES}


def diff(pool: pd.DataFrame, want: dict[tuple[str, str], str],
         scope) -> tuple[dict[str, dict], list[dict], set[str]]:
    """What to change so the pool rows that `scope(row)` selects say `want`
    ({(name, code): status}): (updates {id: values}, new rows, ids to
    remove). Used for one person's or one subject's rows; others are left."""
    updates, removes, seen = {}, set(), set()
    for _, r in pool[pool.apply(scope, axis=1)].iterrows() if not pool.empty else []:
        key = (r["Staff"], norm_code(r["Code"]))
        if key not in want or key in seen:
            removes.add(r["ID"])
        else:
            seen.add(key)
            if r["Status"] != want[key] or r["Code"] != key[1]:
                updates[r["ID"]] = {"Status": want[key], "Code": key[1]}
    adds = [{"Staff": n, "Code": c, "Status": s, "Notes": ""} for (n, c), s in want.items() if (n, c) not in seen]
    return updates, adds, removes


def want_from(approved, interested, *, name: str | None = None, code: str | None = None) -> dict:
    """The {(name, code): status} one person's (`name`, lists of codes) or one
    subject's (`code`, lists of names) multiselects mean. Approved wins
    when something is in both."""
    key = (lambda x: (name, norm_code(x))) if name is not None else (lambda x: (x, norm_code(code)))
    out = {key(x): INTERESTED for x in interested}
    out.update({key(x): APPROVED for x in approved})
    return out
