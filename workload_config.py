"""Contestable values for Workload Management.

Everything is in hours of Direct Instruction (DI) per week during a teaching
session — the unit the WSU The College Enterprise Agreement 2022 uses.
Core Duties run 1:1 with DI in both schedules, so DI hours are the load a
supervisor actually allocates; the rest of the 35-hour week follows from it.

Sources (The College EA 2022):
  * Schedule B 2.7  — weekly time allocation for a Teacher: 16 DI hrs
                      (+16 Core Duties, 3 Other Duties)
  * Schedule B 2.9  — DI hours may vary session to session, averaging out
                      over the academic year
  * 22.13 / 22.14   — the schedules set the *maximum* DI hours
  * 22.16           — workloads take the Employee's fraction (FTE) into account
  * 21              — higher duties
  * 24.1            — the workload clause doesn't apply to casuals

If a limit changes (new agreement, local practice), change it here only.
"""

from __future__ import annotations

# --- Roles -------------------------------------------------------------------
# The College's staff types. role -> DI hrs/wk for a full-time person (scaled
# by FTE); None = no workload limit (casuals are paid by the hour; 24.1).
#
# Teacher (Ongoing) is the Sch B 2.7 Teacher figure. Subject Coordinator ≈ the
# EA's First Year Experience Coordinator and Program Coordinator ≈ its L&T
# Coordinator, at the EA table's 10 / 6 (confirmed by Josiah, 2026-09-23;
# replaces the 12 / 8 used before). Associate Director teaches no DI.
ROLES: dict[str, float | None] = {
    "Associate Director": 0,
    "Program Coordinator": 6,        # EA equivalent: L&T Coordinator
    "Subject Coordinator": 10,       # EA equivalent: FYE Coordinator
    "Teacher (Ongoing)": 16,         # Sch B 2.7
    "Teacher (Casual)": None,        # 24.1 — no workload clause
}
STAFF_ROLES: list[str] = list(ROLES)
DEFAULT_ROLE = "Teacher (Ongoing)"

# Higher duties = acting in a more senior role. The DI hours the acting role
# doesn't teach become higher-duties hours: Teacher → Subject Coordinator
# 16 → 10 (6 h HDA), Subject → Program Coordinator 10 → 6 (4 h), Program
# Coordinator → Associate Director 6 → 0 (6 h). N/A = no acting role (e.g.
# curriculum development): enter the hours/week instead.
NOT_ACTING = "N/A"
ACTING_ROLES: list[str] = [NOT_ACTING, "Subject Coordinator", "Program Coordinator", "Associate Director"]

# --- The year ----------------------------------------------------------------
# A full-time Teacher's year: 16 DI hrs/wk × 36 teaching weeks = 576 h. The
# annual target for anyone is their role's hrs/wk × FTE × this. Block dates
# and lengths come from the Calendar tab.
#
# Fixed (confirmed by Josiah, 2026-09-23): a calendar year has 10 four-week
# blocks — Summer B2 (Jan), Autumn 1–4, Spring 1–4, Summer B1 (Nov) — i.e.
# 40 teaching weeks, but nobody teaches every block, so the target stays
# 576 h. Teaching all 10 blocks at 16 h shows as over.
ANNUAL_WEEKS: float = 36

# Projected year total within this fraction of the target = on track.
ON_TRACK_TOLERANCE: float = 0.05

# --- Sessions ----------------------------------------------------------------
# Same naming as WSTUCReports: "26 AUT", "26 SPR", "26 SUM".
SESSIONS: list[str] = ["AUT", "SPR", "SUM"]
BLOCKS: list[str] = ["1", "2", "3", "4"]
ALL_BLOCKS = "All"
BLOCK_OPTIONS: list[str] = [ALL_BLOCKS] + BLOCKS

# Blocks each session has. Summer is labelled by calendar year: "26 SUM"
# block 1 runs Nov–Dec 2026, "27 SUM" block 2 Jan–Feb 2027.
SESSION_BLOCKS: dict[str, list[str]] = {"AUT": ["1", "2", "3", "4"], "SPR": ["1", "2", "3", "4"],
                                        "SUM": ["1", "2"]}

# Known block dates: (session, block) -> (start Monday, teaching weeks). The
# Calendar tab's button fills these in; the Calendar itself is what counts.
BLOCK_DATES: dict[tuple[str, str], tuple[str, int]] = {
    ("26 SUM", "2"): ("2026-01-12", 4),
    ("26 AUT", "1"): ("2026-03-02", 4),
    ("26 AUT", "2"): ("2026-03-30", 4),
    ("26 AUT", "3"): ("2026-05-04", 4),
    ("26 AUT", "4"): ("2026-06-01", 4),
    ("26 SPR", "1"): ("2026-07-20", 4),
    ("26 SPR", "2"): ("2026-08-17", 4),
    ("26 SPR", "3"): ("2026-09-21", 4),
    ("26 SPR", "4"): ("2026-10-19", 4),
    ("26 SUM", "1"): ("2026-11-23", 4),
    ("27 SUM", "2"): ("2027-01-11", 4),
    ("27 AUT", "1"): ("2027-03-01", 4),
    ("27 AUT", "2"): ("2027-03-29", 4),
    ("27 AUT", "3"): ("2027-05-03", 4),
    ("27 AUT", "4"): ("2027-05-31", 4),
    ("27 SPR", "1"): ("2027-07-19", 4),
    ("27 SPR", "2"): ("2027-08-16", 4),
    ("27 SPR", "3"): ("2027-09-20", 4),
    ("27 SPR", "4"): ("2027-10-18", 4),
}

# --- Disciplines -------------------------------------------------------------
# The College's organisation units, as in the L&T load tracking spreadsheet.
# Anything already in the Sheet is offered as well.
DISCIPLINES: list[str] = [
    "Arts",
    "Associate Degree in Engineering",
    "Building Design and Construction",
    "Business",
    "Creative Industries and Communications",
    "Culture, Society and Justice",
    "Education Studies",
    "Enabling Programs",
    "Engineering Studies",
    "Health Science",
    "Information and Communication Technology",
    "Science",
    "Social Sciences",
    "Sport",
    "UPP Applied Policing",
    "UPP Nursing/Health",
]
# The College's program codes, as the class list from timetabling names its
# tabs (Program column): 7188–7199 diplomas, then the UPP programs.
PROGRAM_CODES: dict[str, str] = {
    "7188": "Culture, Society and Justice", "7189": "Health Science", "7190": "Business",
    "7191": "Information and Communication Technology", "7192": "Building Design and Construction",
    "7193": "Engineering Studies", "7194": "Creative Industries and Communications", "7195": "Arts",
    "7196": "Science", "7197": "Education Studies", "7198": "Social Sciences", "7199": "Sport",
    "9031": "UPP Nursing/Health", "9034": "UPP Applied Policing",
}
# Programs that aren't diplomas: electives open to all diplomas aren't theirs.
NOT_DIPLOMAS = {"Enabling Programs", "UPP Applied Policing", "UPP Nursing/Health"}

# --- Year plan ---------------------------------------------------------------
# One row per person per year: a target that overrides role × FTE × 36 (part-
# year contracts, leave), hours allocated outside the Teaching lines (e.g. the
# load tracking spreadsheet's total), and how any underload will be made up.
PLAN_OPTIONS: list[str] = ["Yes", "No", "N/A"]
LIKELIHOOD_OPTIONS: list[str] = ["Met before summer", "Confirmed", "Possible", "Not likely"]

# --- Load adjustments --------------------------------------------------------
HIGHER_DUTIES = "Higher duties (acting)"
ADJUSTMENT_TYPES: list[str] = [
    HIGHER_DUTIES,                                  # 21
    "Curriculum development relief",                # Sch B 2.11(d) — 1 h DI per 2 h of work
    "Travel time between campuses",                 # 28.10 — reduces contact hours
    "Other approved release",
]
ADJUSTMENT_HELP = (
    "Higher duties: pick the acting role — the DI hours it doesn't teach count as "
    "higher-duties hours (e.g. Teacher acting as Subject Coordinator: 16 → 10, so 6 h/wk). "
    "Anything else, or acting role N/A: enter the hours/week it takes. "
    "Curriculum development: 1 h DI relief per 2 h of work (Sch B 2.11(d)). "
    "Travel time counts as a reduction in contact hours (28.10). "
    "Weeks: leave blank for the whole block, or enter how many weeks of the block it covers "
    "(counted from the block's start)."
)

# --- Year grid ---------------------------------------------------------------
# The dashboard grid's columns, in calendar order: Summer B2 (Jan) first,
# Summer B1 (Nov) last. (session, block, column label)
GRID_BLOCKS: list[tuple[str, str, str]] = (
    [("SUM", "2", "SU2")]
    + [("AUT", b, f"AB{b}") for b in BLOCKS]
    + [("SPR", b, f"SB{b}") for b in BLOCKS]
    + [("SUM", "1", "SU1")]
)

# Short names for the grid's cells.
ROLE_SHORT: dict[str, str] = {
    "Associate Director": "AD",
    "Program Coordinator": "PC",
    "Subject Coordinator": "SC",
}
ADJUSTMENT_SHORT: dict[str, str] = {
    HIGHER_DUTIES: "HDA",
    "Curriculum development relief": "Curric dev",
    "Travel time between campuses": "Travel",
    "Other approved release": "Release",
}

# How full a block is, as hours ÷ the role's allowance for it (limit × FTE ×
# the block's weeks): over 1 = over; from this share up = healthy; below =
# light. Empty blocks are normal (nobody teaches every block), so they get no
# band. Same colours on the dot chart, the grid and the Excel export.
BLOCK_HEALTHY_FROM: float = 0.75
BAND_OVER, BAND_HEALTHY, BAND_LIGHT, BAND_CASUAL = "Over", "Healthy", "Light", "Casual"
BAND_COLOURS: dict[str, str] = {
    BAND_OVER: "#990033",          # WSU crimson
    BAND_HEALTHY: "#54a24b",
    BAND_LIGHT: "#eeca3b",
    BAND_CASUAL: "#9e9e9e",
}

# --- Teaching availability ---------------------------------------------------
# When each person can teach, per session: a tick per day × time period, as in
# the scheduling team's availability survey. Each slot is one column in the
# Sheet, named "<day> <period>" (e.g. "Mon 8-11am"); changing a period here
# adds a new column and leaves the old one's ticks behind.
AVAILABILITY_DAYS: dict[str, str] = {
    "Mon": "Monday", "Tue": "Tuesday", "Wed": "Wednesday", "Thu": "Thursday", "Fri": "Friday",
}
AVAILABILITY_PERIODS: list[str] = ["8-11am", "11:30am-2:30pm", "3-6pm", "6-9pm"]
AVAILABILITY_SLOTS: list[str] = [f"{d} {p}" for d in AVAILABILITY_DAYS for p in AVAILABILITY_PERIODS]

# Availability is entered per session (Block "All"); a row for a particular
# block replaces it for that block (e.g. away in Autumn block 3).
AVAILABILITY_BLOCKS: list[str] = ["All", "1", "2", "3", "4"]

# --- Timetable ---------------------------------------------------------------
# Where The College's classes run (anything else already in the Sheet is
# offered as well). Availability can name the campuses someone teaches at;
# blank = any.
# Online is a campus of its own (Business and UPP Applied Policing run classes there).
CAMPUSES: list[str] = ["Parramatta", "Kingswood", "Bankstown", "Campbelltown", "Liverpool", "Online"]

# A class is one slot a week, so one class = this many DI hrs/wk unless its
# row says otherwise. Several classes can share a slot, each with its own
# teacher; one person in two classes in the same slot is a clash.
CLASS_HOURS: float = 3

# The blocks of a year, as people say them, keyed by the grid label.
BLOCK_NAMES: dict[str, str] = {
    "SU2": "Summer block 2 (Jan)",
    "AB1": "Autumn block 1", "AB2": "Autumn block 2", "AB3": "Autumn block 3", "AB4": "Autumn block 4",
    "SB1": "Spring block 1", "SB2": "Spring block 2", "SB3": "Spring block 3", "SB4": "Spring block 4",
    "SU1": "Summer block 1 (Nov)",
}

# Coverage: a slot with fewer people available than this is short. The
# Availability tab lets the viewer change it; this is where it starts.
AVAILABILITY_TARGET: int = 3

# "Now": where someone stands at the As at date. Hours to date within this
# share of the hours expected by then (target × the share of the year's
# teaching weeks passed) = on pace. Wider than ON_TRACK_TOLERANCE, as a
# planned gap between blocks moves hours to date more than the year total.
PACE_TOLERANCE: float = 0.10
