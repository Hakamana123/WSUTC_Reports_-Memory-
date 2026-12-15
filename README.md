# IA Mapping

A small Streamlit tool for reviewing WSU assessment tasks on the **Inspire**
and **Assure** axes. It takes the assessment-mapping export, adds the round-2
layer — four-level bands, a derived quadrant, a sequence-aware redesign action
— and lets a small review team override, confirm, and export.

Based on *Assessment-Mapping Tool: Proposed Relabelling on Inspire × Assure
Axes* (Koh & Roffey, Sept 2026).

## Status

| Part | State |
|---|---|
| `config.py` — contestable values | done |
| `derivation.py` — pure banding / quadrant / position / action logic | done |
| `loader.py` — read + clean the export | done |
| `store.py` — Google Sheet as shared store | done, live-verified |
| `pages/1_IA_Mapping.py` — Streamlit review table | done, live-verified |
| `workload_config.py` / `workload_rules.py` — roles, annual targets, year maths | done |
| `workload_store.py` — staff / teaching / duties / calendar tabs + change log | done |
| `workload_export.py` — the year grid as an Excel workbook | done |
| `workload_upload.py` — bulk staff / teaching upload from Excel | done |
| `workload_availability.py` — teaching availability and slot coverage | done |
| `workload_timetable.py` — classes in block × day × time slots, who's free to teach them | done |
| `workload_classlist.py` — the College's class list from timetabling, read into Timetable classes | done |
| `workload_subjects.py` — the subject list and who can teach each subject (the teaching pool) | done |
| `pages/2_Workload_Management.py` — supervisor dashboard and editors | live |

167 tests passing. Google Sheet setup: see `SETUP_GOOGLE_SHEET.md`, then
`python scripts/smoke_test_sheet.py`.

This is a **multipage app** (Streamlit's native `pages/` convention, same as
WSTUCReports) — `app.py` is just the landing page. Run it with:

```
streamlit run app.py
```

Deployed on Streamlit Community Cloud at https://wsutcreportmem.streamlit.app/
(separate from WSTUCReports' own repo/hosting).

Run the tests:

```
pip install pytest
python -m pytest
```

## How the derivation works

1. **Bands.** Each round-1 score (1–10) becomes one of four levels using cut
   points `(low, mid, high)`, default `(4, 6, 8)`: `>= high → 4`, `>= mid → 3`,
   `>= low → 2`, else `1`. A human-set band always wins over the score (and a
   confirmed row's band is never recomputed).
2. **Quadrant.** Each axis collapses to high (band ≥ 3) / low, crossed into one
   of: `High Inspire · High Assure`, `High Inspire · Low Assure`,
   `Low Inspire · High Assure`, `Low Inspire · Low Assure`. The retired
   single-label scheme ("Low value" etc.) is never produced.
3. **Position.** Per subject, from the assessment number and the subject's max:
   first of ≥2 → `early`, last of ≥2 → `final`, between → `mid`, otherwise
   `single`.
4. **Action.** Base tier from the weaker axis band: 4 → Retain, 3 → Enhance,
   2 → Targeted redesign, 1 → Full redesign. If position weighting is on
   (default, **not** part of the endorsed proposal), a weak Assure at an
   `early` task or a weak Inspire at a `final` task is treated as one band
   stronger — and only those two directions, never the reverse.

Everything contestable is in `config.py`.

## Workload Management

For supervisors. Each person's **year in hours** against an annual target:
their role's Direct Instruction (DI) hrs/wk × FTE × 36 teaching weeks — 576 h
for a full-time Teacher (The College Enterprise Agreement 2022, Sch B 2.7).
**One filter bar** at the top, under the title, drives every tab: **Year**;
**Showing** — a block (opens on the current block, or the next one in a
break), a session (its blocks added up) or the whole year; **Program** — for program
coordinators: every subject list on the page (Subject, the Timetable's,
People's) shows only that program's subjects, ones shared with other
programs, and all-diploma electives; the Timetable and Dashboard show its
classes (Program column, or blank and one of its subjects; people still
count as busy in any class); and people are those teaching in it this
year, based in it, or able to teach one of its subjects; **Supervisor**; and an optional
**Subject** (its sessional pool on Subjects, and who can teach it in a
Timetable slot). The Timetable works one block at a time (the current block
when a session or the year is showing); Availability uses the block or
session showing. The sidebar keeps only the "as at" date, saving, and **Download as
Excel**: every table (staff, subjects, subject staff, timetable classes,
availability, other teaching, duties, year plans, calendar) as one workbook,
a tab each, including unsaved changes (`workload_export.tables_xlsx`;
number columns as numbers, codes and employee numbers as text). It's built
only when clicked. To keep a copy in SharePoint or OneDrive, upload the
file; the app can't write there itself without a Microsoft Entra app that
WSU IT approves. The app's theme is WSU crimson
(#990033, `.streamlit/config.toml`, with Inter and matching light and dark
modes), which is also the colour for *over*. **Year plan**, **Calendar**
and **History** are setup tabs, hidden until *Show setup tabs* is switched on
in the sidebar; their data counts either way, and a year with nothing in the
Calendar uses the known block dates in `workload_config.BLOCK_DATES`.

- **Staff** — name, role, FTE, supervisor, home discipline, and the
  profile: **Campuses** they can teach at (`;` between, blank = any) and
  **Skills** (short tags, e.g. `Marketing; Statistics`); one row per
  person. The profile can also be set on their People tab. **Upload staff and teaching from Excel** (`workload_upload.py`): a
  template with Staff and Teaching sheets and dropdowns; uploads are checked
  and previewed, matched by Employee No then name in either order
  (`workload_import.person_keys`: "Abdullah Al Aabed" = "Al Aabed, Mr
  Abdullah", hyphens and titles ignored), blank cells keep what's on file,
  notes are added to rather than replaced, and a repeated teaching line
  updates rather than duplicates. A name that could be two people on file is
  skipped; a new one that looks like someone on file is listed to check.
  Other layouts work if the sheet's name starts with *Staff* and it has Name,
  Role and Program columns (roles such as *Sessional teacher* → Teacher
  (Casual), *Teacher* → Teacher (Ongoing)). Role sets the DI hrs/wk: Teacher (Ongoing) 16, Subject Coordinator
  10, Program Coordinator 6, Associate Director 0, Teacher (Casual) no
  target. All in `workload_config.ROLES`.
- **Calendar** — each block of the year: start date and teaching weeks.
  Hours = DI hrs/wk × these weeks; "to date" counts the weeks passed.
- **Timetable** — the main place teaching is entered, one block at a time
  (SU2, AB1–4, SB1–4, SU1 — it opens on the current or next block).
  **Load the College's class list** takes the workbook timetabling sends
  before each session (e.g. *Subject List - Autumn Blocks - 2027*: a tab per
  program code, `workload_config.PROGRAM_CODES`, a row per class meeting)
  and previews, then adds, every meeting as a class: its block (AB1 → 27
  AUT block 1, the year from the subject code), day, the time period its
  start falls in (a 9:00 lab → 8-11am; the real times, room and class size
  go in Notes), campus (Bankstown City → Bankstown, PC - Macquarie St →
  Parramatta, CA → Campbelltown, Online), program and subject. DI hrs/wk =
  the meeting's hours × its teaching weeks ÷ the block's weeks, so a group
  meeting three times a week for 4, 4 and 3 weeks counts 33 h. Each class
  keeps the meeting's code in a hidden **Ref** column, so a newer list
  updates its classes (keeping their teachers) instead of adding them again,
  and can remove the ones it no longer has. The meetings of one group (WK
  01-P1, P2, P3) have one teacher: the Timetable shows a group as one class
  and assigns it to all its meetings, free only if free at every one.
  Two views:
  - **By subject** (the default, for program coordinators): the
    program's subjects with their class and needs-a-teacher counts; pick
    one (there or under Subject at the top), then **1 · Add a class** —
    campus, one or more days and times (each shows how many people are free
    then, and how many of those are on the subject's list), how many parallel classes at each
    time (e.g. two tutorial groups: each its own class, numbered class 1,
    class 2), optional teacher (one class at each time, not where they're
    already teaching), program — and
    **2 · Assign a teacher** to each of its classes, with people free then
    and Approved / Interested / Taught before for the subject listed first.
    Anyone who entered availability for the block is offered, whatever the
    filters at the top. Someone not free says why: not available, teaching
    then, available at another campus (named), or "availability only for
    27 AUT" when theirs was entered under another session, block or year
    (`workload_availability.elsewhere`).
    Its classes are listed below, with an editor to change or remove them.
  - **Week grid**: a Mon–Fri × time-slot grid shows each slot's classes, how many need a
  teacher (crimson) and how many people are **free**: available then
  (Availability), at that campus, and not already teaching in that slot.
  Click a slot for its classes, an *Assign* form (free people first) and
  *Add a class*, and everyone's status with their hours in the block
  against their limit. Several classes can share a slot; one person in two
  classes in the same slot is flagged as double-booked. A class is one slot
  a week, `workload_config.CLASS_HOURS` (3) DI hrs/wk for its block, unless
  its row says otherwise; assigned classes count in the workload
  everywhere. Campuses are `workload_config.CAMPUSES`: Parramatta, Kingswood,
  Bankstown, Campbelltown, Liverpool and Online (Business and UPP Applied
  Policing run classes online; someone teaching them names Online among
  their campuses, or leaves campuses blank for any).
- **Subjects** — **Sessional pool**: pick a subject (optionally narrowed
  by program) to list everyone who can teach it — **Approved**,
  **Interested** (both set here or on People) or **Taught before** (any
  timetabled class or teaching line whose subject starts with the code) —
  with their campuses, free slots and hours for a chosen block, and their
  availability pills; *Sessionals only* (Teacher (Casual)) is on by
  default. **Suggested sessionals** (or people) under it: active staff not in
  the pool whose Skills match the subject's (one tag inside another counts,
  so Marketing ~ Digital marketing) or whose home program is one it's in,
  best match first, with their campuses and available slots; tick and *Add
  as Approved / Interested*. The subject's skills are set right there or in
  the Subject list. **Subject list**: code, name, programs (`;`-separated, or *All
  diplomas*), type, active. *Load The College's subject list* previews,
  then fills in, the 63 subjects in `workload_subjects.catalogue()`: each
  program's core subjects (7188–7199 diplomas, Sport (7199) new for 2027, UPP Nursing/Health, UPP
  Applied Policing; GEDU1001 in every diploma; the prep subjects GEDU0016
  and GEDU0017 left out, as they aren't workload), and the electives from
  the Elective Subjects Guide (`SEED`) that aren't core anywhere. A core
  subject that's also an elective belongs to its core program(s), noted as
  an elective. Subjects already there get the list's name, type and
  programs (programs a coordinator added stay; notes are kept). *All
  diplomas* electives aren't offered to UPP and Enabling programs
  (`workload_config.NOT_DIPLOMAS`). With one **Program** picked at the top it
  becomes *that program's subjects*: **Add subjects to** it from the list
  (shared, not copied: the program is added to the subject's Programs) or
  by typing or pasting `CODE Name` lines (two columns from Excel work);
  **Take subjects off** it removes only that program (an *All diplomas*
  elective can't leave one program). A subject in several programs is one
  row. Program names may contain a comma ("Culture, Society and Justice");
  programs are separated by `;`. On the Timetable, a slot's *Who can teach* shows each
  person's standing for the class's subject (qualified people first, with a
  Sessionals only switch), and *Add a class* picks from the subject list.
- **People** — one person's profile: role, FTE, target and pace, hours per
  block, their classes, other teaching and duties (all editable), the
  subjects they can teach (and have taught) and their availability pills.
- **Other teaching** — teaching that isn't on the Timetable: one line per
  class/subject: person, session (dropdown), block (1–4 or All),
  discipline, DI hours/week. Added to the timetabled classes.
- **Higher duties & other duties** — acting in a more senior role turns the
  DI hours that role doesn't teach into HDA hours (Teacher → Subject
  Coordinator 16 → 10 = 6 h/wk; Subject → Program Coordinator 10 → 6; Program
  Coordinator → Associate Director 6 → 0). Acting role N/A or other types
  (curriculum development, travel, other): the hours/week entered. Optional
  Weeks = part of a block, counted from its start.
- **Year plan** — per person per year, all optional: a target that overrides
  role × FTE × 36 (part-year contracts, leave; 0 counts), "other allocated"
  hours not entered as teaching lines, and the underload plan (plan?, summer
  hours needed, likelihood, subject, notes). **Import** fills it from the L&T
  load tracking spreadsheet (`workload_import.py`): main sheet + underload
  sheet, headers found by name; people matched by Employee No then name;
  new people added as Teacher (Ongoing); a newer version refreshes the
  plan fields. Warns about look-alike names and people on only one sheet.
- **Dashboard** — follows **Showing**. A block or a session: tiles for classes on the
  Timetable, classes needing a teacher, people over their limit,
  sessionals booked and total hours; each person's hours as a bar against
  their allowance (role limit × FTE × the teaching weeks; casuals have
  none), coloured Over / Healthy / Light / Casual, with a table that adds
  their year status; who has nothing yet; and the classes needing a
  teacher — click one to open it on the Timetable (its subject, or its slot
  in the week grid, and its block).
  The whole year shows the year view below.
- **Dashboard, whole year** — in sections. **Summary**: tiles for staff, on track /
  over / under, hours this year and blocks over limit (each with a small
  chart across the blocks), HDA / other duties and summer hours.
  **Work patterns**: a dot per person per block (SU2, AB1–4, SB1–4, SU1),
  coloured by how full the block is against the role's limit × FTE × its
  weeks — healthy (75–100 %), light, over, or casual (no limit).
  Beside it, **Now** — where each person stands at the As at date: on pace
  (hours to date within ±10 % of the target spread over the year's teaching
  weeks), behind but can catch up, can't reach the target (hours left exceed
  role limit × FTE × weeks to come), or ahead (heading over). **Find a
  person** narrows the whole dashboard to matching names.
  **Year grid**: one row per person, one column per block showing its total
  hours, then subjects (tagged with the program when it isn't their home
  one) and duties (*Acting SC 24h*), tinted in the same colours; ▶ marks the
  current block; target, total, ± and
  status on the right. Click a block to edit that person's teaching and duties
  for it (or their name for the whole year) in the same editors as the tabs;
  **Export the grid** downloads it as Excel with the same colours. The UI says
  *Program* for what the Sheet stores as *Discipline*. Under it, per person: target, teaching, HDA / other duties, other allocated, projected
  total, ± target, to date, left (target − to date), average hrs/wk, and
  hours per session. 🟢 on track (within ±5 %) · 🔴 off track — over ·
  🟡 off track — under; filter by status, supervisor or program. The chart
  stacks each person's teaching by program plus HDA / other duties.

- **Availability** — when each person can teach in a session, as in the
  scheduling team's availability survey: a tick per day (Mon–Fri) × time
  period (8–11am, 11:30am–2:30pm, 3–6pm, 6–9pm; `workload_config.
  AVAILABILITY_PERIODS`). **Coverage** for the session against a target
  number of staff per slot (default 3): tiles for respondents (and who's not
  yet in), slots below target, thinnest and best-covered slot; a day × time
  heatmap of how many are available, short slots pale (hover for who;
  *Who's available in each slot* lists them); and by-day / by-time bars —
  people available at some point, and the weakest slot. **Staff
  availability**: each person's slot count and a row of pills per day,
  crimson where they're available, with a search box. The whole tab is in
  WSU crimson: solid = available / covered. Enter it one person at a time (a
  form like the survey's, which replaces their row) or tick it in the grid. One row per person per session; if there are two,
  coverage counts the last and says so. With a single block showing, answers
  are entered for that block only, where it differs (e.g. away in AB3): that
  row replaces the session's for that block. **Campuses** for a session (blank = the
  profile's on the Staff tab, else any) decide who counts as free on the
  Timetable. Respects the filter bar.

**Memory.** Ten tabs, created on first save: `wl_staff`, `wl_allocations`,
`wl_adjustments`, `wl_calendar`, `wl_year_plans`, `wl_availability`, `wl_classes`, `wl_subjects`,
`wl_subject_staff`, and `wl_log` (append-only: who changed which field, from
what, to what, when; removed rows keep their contents). They live in their
own Sheet (`workload_store.DEFAULT_SHEET_ID`), which must be shared with the
service account as an Editor; `[workload] sheet_id` in secrets overrides it.

## Deployment (planned)

- Streamlit Community Cloud, viewing restricted to an email allowlist.
- State lives in one Google Sheet (a GCP service account; its key in
  `.streamlit/secrets.toml`, which is git-ignored). The Sheet is the system of
  record; Streamlit Cloud's own disk is treated as disposable.
- No WSU IT dependency. No LLM. No live SharePoint in v1 — the export seeds the
  Sheet once and a manual re-import carries results back.

### Later: live SharePoint (v2)

Reading/writing the ProgramCoordinators list directly needs a Microsoft Graph
app registration from WSU IT (`Sites.Selected`, granted on that one site). Out
of scope for v1.
