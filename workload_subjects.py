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

# The College's subjects by program (7188–7199 diplomas, 9031 UPP
# Nursing/Health, 9034 UPP Applied Policing), as given by the College in Dec
# 2026; Sport (7199) from the 27 AUT class list.
# The prep subjects GEDU0016 and GEDU0017, shared by the diplomas, are left
# out: they aren't part of the workload.
DIPLOMAS = ["Culture, Society and Justice", "Health Science", "Business", "Information and Communication Technology",
            "Building Design and Construction", "Engineering Studies", "Creative Industries and Communications",
            "Arts", "Science", "Education Studies", "Social Sciences", "Sport"]
_CORE: dict[str, list[tuple[str, str]]] = {
    "Culture, Society and Justice": [
        ("GEDU1002", "Core Foundations and Key Ideas"), ("CULT1028", "Introduction to Criminology and Justice"),
        ("HUMN1068", "Intersectionality: Identity, Diversity and Difference"),
        ("HUMN1070", "Indigenous Australia: People, Places and Philosophies"),
        ("HUMN1069", "Human Rights and Community Action")],
    "Health Science": [
        ("GEDU1002", "Core Foundations and Key Ideas"), ("PUBH1015", "People, Health and Society"),
        ("HLTH1021", "Effective Communication in Health"), ("HLTH1022", "Evidence in Health Practice"),
        ("HLTH1023", "Diversity in Health")],
    "Business": [
        ("BUSM1045", "Creative Enterprises and Information Technologies"),
        ("ECON1015", "Understanding the Economic Context of Enterprises"),
        ("FINC1004", "Financial Concepts and the Language of Business"), ("MKTG1013", "Marketing Enterprises"),
        ("BUSM1046", "Managing and Leading Enterprises")],
    "Information and Communication Technology": [
        ("BUSM1045", "Creative Enterprises and Information Technologies"),
        ("COMP1015", "Programming Fundamentals and Algorithmic Design"),
        ("MATH1042", "Mathematics for the Digital World"), ("INFS1017", "Database Design and Management"),
        ("COMP1016", "Foundations of Networking and Cyber Security")],
    "Building Design and Construction": [
        ("ENVL1008", "Sustainable and Ethical Industry Practices"), ("BLDG1019", "Construction Site Administration"),
        ("BLDG1020", "Domestic Construction"), ("BLDG1021", "Commercial Construction"),
        ("BLDG1022", "Construction Site Safety")],
    "Engineering Studies": [
        ("ENVL1008", "Sustainable and Ethical Industry Practices"),
        ("MATH1039", "Engineering Mathematics and Statistics"), ("ENGR1053", "Applied Physics for Engineers"),
        ("MATH1040", "Engineering Mathematics and Computing"), ("PROC1009", "Materials Science in Engineering")],
    "Creative Industries and Communications": [
        ("BUSM1045", "Creative Enterprises and Information Technologies"), ("DESN1023", "Visual Media Design"),
        ("INFO1005", "Website Design"), ("CART1009", "Exploring the Creative Industries"),
        ("COMM1046", "Data Dynamics: Influence, Ethics, and Power")],
    "Arts": [
        ("GEDU1002", "Core Foundations and Key Ideas"),
        ("HUMN1072", "The Human Experience: Fundamentals of Arts and Humanities"),
        ("HUMN1073", "Understanding Contemporary Australia"),
        ("LANG1033", "Cultural Crossroads: Understanding the World Through Texts"),
        ("CULT1029", "The Individual in a Global Context")],
    "Science": [
        ("ENVL1008", "Sustainable and Ethical Industry Practices"), ("BIOS1040", "Natural Science"),
        ("BIOS1041", "Fundamentals of Biotechnology"), ("CHEM1013", "Essential Chemistry"),
        ("NATS1032", "Introduction to Applied Science and Technology")],
    "Education Studies": [
        ("EDUC1010", "Educational Psychology"), ("EDUC2015", "Education for Sustainability"),
        ("EDUC1012", "Literacy and Numeracy for Educators"), ("EDUC1013", "Sociology for Educators"),
        ("TEAC2067", "Being a Teacher")],
    "Social Sciences": [
        ("GEDU1002", "Core Foundations and Key Ideas"), ("CULT1028", "Introduction to Criminology and Justice"),
        ("HUMN1068", "Intersectionality: Identity, Diversity and Difference"),
        ("HUMN1070", "Indigenous Australia: People, Places and Philosophies"),
        ("HUMN1069", "Human Rights and Community Action")],
    # Diploma in Sport (7199), new for 2027: its Autumn subjects, from the 27 AUT class list
    "Sport": [
        ("HLTH1031", "Exercise Science Practice"), ("HLTH1032", "Exercise and Health Assessments"),
        ("HLTH1033", "Foundation of Exercise Prescription")],
    "UPP Nursing/Health": [
        ("LANG0051", "Communication Skills for Health Science 1"), ("NATS0002", "Academic Skills for Health Science"),
        ("BEHV0008", "Psychological Foundations of Health"), ("HLTH0002", "Health Care Environments"),
        ("NATS0009", "Health Communication"), ("NATS0016", "Science for Health Professionals"),
        ("MATH0017", "Mathematics for Health Science"), ("LANG0053", "Communication Skills for Health Science 2")],
    "UPP Applied Policing": [
        ("GEDU0018", "University Essentials (Prep)"),
        ("LANG0054", "Professional Communication Skills for Policing and Justice (Prep)")],
}
_CORE_NOTES = {
    "GEDU1001": "First subject in every diploma",
    "COMP1015": "ICT: from 26 SPR, swaps position with MATH1042",
    "MATH1042": "ICT: from 26 SPR, swaps position with COMP1015",
    "ENGR1053": "Engineering Studies: from 26 SPR, swaps position with PROC1009",
    "PROC1009": "Engineering Studies: from 26 SPR, swaps position with ENGR1053",
    **{c: "Education Studies: from 26 SPR, order is EDUC1010, 1013, 2015, 1012"
       for c in ("EDUC1010", "EDUC1013", "EDUC2015", "EDUC1012")},
}


def catalogue() -> list[dict]:
    """The College's subject list as Subjects rows (without IDs): each
    program's core subjects (one row per subject, its programs together),
    GEDU1001 in every diploma, then the electives that aren't core anywhere.
    A core subject that's also in the Elective Subjects Guide says so in Notes."""
    rows: dict[str, dict] = {"GEDU1001": {"Code": "GEDU1001", "Subject": "Introduction to University Life",
                                          "Programs": list(DIPLOMAS)}}
    for prog, subjects in _CORE.items():
        for code, name in subjects:
            rows.setdefault(code, {"Code": code, "Subject": name, "Programs": []})["Programs"].append(prog)
    electives = {c: (n, b, p, note) for c, n, b, p, note in SEED}
    out = []
    for code, r in rows.items():
        notes = [_CORE_NOTES.get(code, "")]
        if code in electives:
            notes.append(f"Also a Block {electives[code][1]} elective")
        out.append({**r, "Programs": "; ".join(r["Programs"]), "Type": "Core", "Active": "TRUE",
                    "Notes": "; ".join(x for x in notes if x)})
    out += [{"Code": c, "Subject": n, "Programs": p, "Type": "Elective", "Active": "TRUE",
             "Notes": "; ".join(x for x in (f"Block {b} elective", note) if x)}
            for c, (n, b, p, note) in electives.items() if c not in rows]
    return out


def catalogue_changes(subjects: pd.DataFrame) -> tuple[list[dict], dict[str, dict], list[str]]:
    """What loading the catalogue into `subjects` would do: (new rows, updates
    {ID: changed columns}, codes in the list that aren't in the catalogue).

    An existing subject gets the catalogue's name, type and programs; any other
    program a coordinator added stays (All diplomas doesn't, for a core
    subject); its notes are kept unless blank."""
    by_code = {norm_code(c): r for c, r in zip(subjects["Code"], subjects.to_dict("records"))}
    new, updates = [], {}
    cat = catalogue()
    for row in cat:
        old = by_code.get(row["Code"])
        if old is None:
            new.append(row)
            continue
        progs = programs_of(row["Programs"])
        progs += [p for p in programs_of(old["Programs"]) if p not in progs and p != ALL_PROGRAMS]
        want = {"Subject": row["Subject"], "Type": row["Type"], "Programs": "; ".join(progs)}
        if not str(old.get("Notes", "")).strip() and row["Notes"]:
            want["Notes"] = row["Notes"]
        diff = {c: v for c, v in want.items() if str(old.get(c, "")).strip() != v}
        if diff:
            updates[old["ID"]] = diff
    codes = {r["Code"] for r in cat}
    extra = sorted(c for c in by_code if c and c not in codes)
    return new, updates, extra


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
    (an "All diplomas" subject belongs to every diploma, not to UPP or other
    programs in cfg.NOT_DIPLOMAS)."""
    progs = programs_of(value)
    return program in progs or (ALL_PROGRAMS in progs and program not in cfg.NOT_DIPLOMAS)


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
