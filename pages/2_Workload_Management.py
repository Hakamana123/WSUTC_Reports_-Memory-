"""Workload Management — each person's year in hours, for supervisors.

Supervisors keep four lists: the staff they manage, the teaching each person
has (one line per class, with its session, block and discipline), higher
duties and other duties, and the Calendar of blocks and teaching weeks. The
Availability tab adds when each person can teach in a session (day × time
period) and how well each slot is covered. The
dashboard adds it all up per person across every discipline and session into
a year — to date, left and projected — against the annual target for their
role (16 DI hrs/wk × 36 weeks = 576 h for a full-time Teacher, pro rata).

Everything saves to the shared Google Sheet; every change is also appended to
a log tab, shown under History.
"""

from __future__ import annotations

import datetime as dt
import importlib
import re
import sys
from pathlib import Path

import altair as alt
import numpy as np
import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import auth
import store
import workload_availability as wavail
import workload_classlist as wcl
import workload_config as cfg
import workload_export as wexport
import workload_rules as rules
import workload_import as wimport
import workload_store as wstore
import workload_subjects as wsub
import workload_timetable as wtt
import workload_upload as wupload

# Streamlit Cloud pulls a new commit without restarting Python: this page is
# re-read from disk every run, but helper modules imported before the pull
# (store.py, via IA Mapping) stay as the old code until the app is rebooted.
# Reload them, in dependency order, so a push always takes effect here.
for _m in (store, cfg, rules, wstore, wimport, wexport, wupload, wavail, wtt, wsub, wcl):
    importlib.reload(_m)

from workload_store import (ADJUSTMENTS, ALLOCATIONS, AVAILABILITY, CALENDAR, CLASSES, PLANS, POOL,  # noqa: E402
                            STAFF, SUBJECTS)

st.set_page_config(page_title="Workload Management", page_icon=":material/assignment:", layout="wide")
auth.require_access()

# A little styling the theme (.streamlit/config.toml) can't do: the page
# header, section subtitles and chart legends. Only our own classes — no
# reaching into Streamlit's internals, so an upgrade can't break it.
st.html("""<style>
.wl-head{display:flex;gap:14px;align-items:stretch}
.wl-head .wl-bar{width:5px;border-radius:3px;background:#990033;flex:none}
.wl-eyebrow{font-size:.72rem;letter-spacing:.12em;text-transform:uppercase;opacity:.6;font-weight:600}
.wl-title{font-size:2rem;font-weight:700;line-height:1.2;letter-spacing:-.015em}
.wl-sub{font-size:.92rem;opacity:.68;margin-top:2px}
.wl-sec-sub{font-size:.9rem;opacity:.65;margin:-.55rem 0 .35rem}
.wl-legend{display:flex;flex-wrap:wrap;align-items:center;gap:4px 16px;font-size:.82rem;margin:0 0 4px}
.wl-legend b{font-weight:600;opacity:.6;margin-right:-8px}
.wl-legend i{display:inline-block;width:10px;height:10px;border-radius:50%;margin-right:6px;vertical-align:-1px}
.wl-legend .wl-sep{width:1px;height:14px;background:currentColor;opacity:.2}
</style>""")
_head = st.container()      # filled in once the filters are picked
_bar = st.container()       # the filters: one place for everything the tabs show
_limits = " · ".join(
    f"{r} {v:g}"
    for r, v in cfg.ROLES.items() if v is not None
)

NUMERIC = {"FTE", "Classes", "DI hrs/wk", "DI relief hrs/wk", "Weeks", "Teaching weeks", "Target (h)",
           "Other allocated (h)", "Summer hrs needed"}
BOOL = {"Active"}                       # blank = ticked
TICK = set(cfg.AVAILABILITY_SLOTS)      # blank = not ticked
DATE = {"Start date"}


# --------------------------------------------------------------------------
# connection + session state
# --------------------------------------------------------------------------


@st.cache_resource(show_spinner=False)
def _cached_backends(tables: tuple[str, ...]):  # noqa: ARG001 — cache key only
    return wstore.backends_from_secrets(st.secrets)


def _backends():
    # keyed on the table names, so an update that adds a tab gets a fresh set
    # instead of the one cached by the old code
    return _cached_backends(tuple(wstore.TABLES))


def _reload():
    b = _backends()
    st.session_state["wl_data"] = {t.name: wstore.load(b[t.name], t) for t in wstore.TABLES.values()}
    st.session_state["wl_pending"] = {t: {"changed": set(), "removed": set()} for t in wstore.TABLES}
    _bump()


def _bump():
    st.session_state["wl_ver"] = st.session_state.get("wl_ver", 0) + 1


try:
    _backends()
except Exception as exc:  # noqa: BLE001
    st.error(
        "Can't connect to the Google Sheet. Check `.streamlit/secrets.toml` "
        f"against SETUP_GOOGLE_SHEET.md.\n\n`{exc}`"
    )
    st.stop()

# (also after an update adds a table, for sessions opened before it)
if "wl_data" not in st.session_state or set(wstore.TABLES) - set(st.session_state["wl_data"]):
    with st.spinner("Loading from the Sheet…"):
        _reload()

data: dict[str, pd.DataFrame] = st.session_state["wl_data"]
pending: dict[str, dict[str, set]] = st.session_state["wl_pending"]
staff_df, alloc_df, adj_df = data[STAFF.name], data[ALLOCATIONS.name], data[ADJUSTMENTS.name]
cal_df, plans_df = data[CALENDAR.name], data[PLANS.name]
avail_df, class_df = data[AVAILABILITY.name], data[CLASSES.name]
subj_df, pool_df = data[SUBJECTS.name], data[POOL.name]
subj_labels = wsub.labels(subj_df)            # {code: "CODE Name"}
casuals = set(staff_df.loc[staff_df["Role"].str.contains("Casual", case=False), "Staff"])
# all the teaching the workload counts: the Teaching tab's lines plus every
# assigned class on the timetable
teach_df = pd.concat([alloc_df, wtt.as_allocations(class_df)], ignore_index=True)


def _fmt(v) -> str:
    """A cell as the string the Sheet stores. Handles numpy scalars too — the
    editor hands back np.bool_ / np.int64 in some rows and Python types in
    others, and both must format identically or every row looks edited."""
    if v is None or (not isinstance(v, str) and pd.isna(v)):
        return ""
    if isinstance(v, (bool, np.bool_)):
        return "TRUE" if v else "FALSE"
    if isinstance(v, dt.date):
        return v.strftime("%Y-%m-%d")
    if isinstance(v, (int, float, np.integer, np.floating)):
        return str(int(v)) if float(v).is_integer() else str(round(float(v), 2))
    return str(v)


def _add_rows(table, rows: list[dict]) -> None:
    if not rows:
        return
    df = data[table.name]
    # rows may carry different columns (an upload fills in only what's given):
    # every gap is "" as the Sheet stores it, never NaN
    new = pd.DataFrame(rows).reindex(columns=df.columns).fillna("").astype(str)
    data[table.name] = pd.concat([df, new], ignore_index=True)
    pending[table.name]["changed"].update(r["ID"] for r in rows)
    _bump()


def _section(title: str, sub: str = "", help: str | None = None) -> None:
    """A section heading, a one-line subtitle under it, and the longer
    explanation behind the heading's (?) instead of a paragraph on the page."""
    st.subheader(title, help=help, anchor=False)
    if sub:
        st.html(f'<div class="wl-sec-sub">{sub}</div>')


def _legend(*groups: tuple[str, list[tuple[str, str]]]) -> None:
    """A row of coloured dots and labels, in groups: (title, [(label, colour)])."""
    parts = []
    for i, (title, items) in enumerate(groups):
        if i:
            parts.append('<span class="wl-sep"></span>')
        if title:
            parts.append(f"<b>{title}</b>")
        parts += [f'<span><i style="background:{c}"></i>{lb}</span>' for lb, c in items]
    st.html(f'<div class="wl-legend">{"".join(parts)}</div>')


def _plain(label: str) -> str:
    """A status without its leading emoji, for legends: "🟢 On pace" → "On pace"."""
    first, _, rest = label.partition(" ")
    return rest if rest and not first.isalnum() else label


# --------------------------------------------------------------------------
# sidebar
# --------------------------------------------------------------------------


this_year = pd.Timestamp.today().year
default_session = rules.default_session()
years = sorted(
    {str(s).partition(" ")[0] for t in (alloc_df, adj_df, cal_df, class_df) for s in t["Session"] if s}
    | {str(y).strip()[-2:] for y in plans_df["Year"] if str(y).strip()}
    | {f"{y % 100:02d}" for y in (this_year - 1, this_year, this_year + 1)}
)

st.sidebar.subheader(":material/settings: Settings", anchor=False)
as_at = pd.Timestamp(st.sidebar.date_input(
    "As at", dt.date.today(), format="DD/MM/YYYY",
    help="Today, unless you want to look back or ahead. Decides the current block, and hours to date "
    "count the teaching weeks up to and including this day.",
))
default_yy = default_session.partition(" ")[0]
SESSION_NAMES = {"AUT": "Autumn", "SPR": "Spring", "SUM": "Summer"}


def _default_block_for(yy_: str) -> str:
    """The block running at the As at date, else the next one to start, else
    Autumn block 1 — where the page opens."""
    yb = wtt.year_blocks(yy_)
    starts = {(c["Session"], c["Block"]): c["start"] for c in rules.calendar_blocks(cal_df, yy_)
              if c["start"] is not None}
    upcoming = [b["Label"] for b in sorted(yb, key=lambda b: starts.get((b["Session"], b["Block"]), pd.Timestamp.max))
                if starts.get((b["Session"], b["Block"]), pd.Timestamp.min) >= as_at.normalize()]
    return rules.current_block(cal_df, yy_, as_at) or (upcoming[0] if upcoming else "AB1")


def _period_label(p: str) -> str:
    kind, _, v = p.partition(":")
    if kind == "B":
        return f"{v} · {cfg.BLOCK_NAMES[v]}"
    if kind == "S":
        return f"{SESSION_NAMES.get(v, v)} session · " + " + ".join(lb for s_, b_, lb in cfg.GRID_BLOCKS if s_ == v)
    return "Whole year"


with _bar:
    f_year, f_per, f_prog, f_sup, f_subj = st.columns([0.9, 2.8, 1.9, 1.6, 2.6], vertical_alignment="bottom")
yy = f_year.selectbox("Year", years, index=years.index(default_yy) if default_yy in years else 0,
                      format_func=lambda y: f"20{y}", key="wl_year")
year_sessions = rules.year_sessions(yy)
new_row_session = default_session if default_session in year_sessions else year_sessions[0]

default_lb = _default_block_for(yy)
period_opts = [f"B:{lb}" for lb in rules.grid_labels()] + [f"S:{s_}" for s_ in cfg.SESSIONS] + ["Y"]
period = f_per.selectbox(
    "Showing", period_opts, index=period_opts.index(f"B:{default_lb}"), format_func=_period_label,
    key=f"wl_period_{yy}",
    help="A block, a session (its blocks added up) or the whole year. Opens on the block running now, or the "
    "next one in a break. The Timetable and Availability work one block or session at a time.",
)
p_kind = {"B": "block", "S": "session", "Y": "year"}[period[0]]
p_labels = ([period[2:]] if p_kind == "block" else rules.grid_labels() if p_kind == "year"
            else [lb for s_, b_, lb in cfg.GRID_BLOCKS if s_ == period[2:]])
# the one block the Timetable shows: the block picked, else the current block if it's in the period
focus_lb = p_labels[0] if p_kind == "block" else (default_lb if default_lb in p_labels else p_labels[0])

disciplines = sorted(set(cfg.DISCIPLINES) | {d for d in teach_df["Discipline"] if d}
                     | {d for d in staff_df["Home discipline"] if d})
disc_filter = f_prog.multiselect(
    "Program", disciplines, key="wl_prog", placeholder="All programs",
    help="People teaching in these programs this year (with their whole load), and these programs' subjects.",
)
supervisors = sorted({s for s in staff_df["Supervisor"] if s})
sup_filter = f_sup.multiselect("Supervisor", supervisors, key="wl_sup", placeholder="Everyone",
                               help="The staff these people supervise.")
# with a Program picked, every subject list on the page is that program's: its own subjects, ones it shares
# with other programs, and electives open to all diplomas
prog_codes = wsub.program_codes(subj_df, disc_filter) if disc_filter else None
prog_labels = subj_labels if prog_codes is None else {c: lb for c, lb in subj_labels.items() if c in prog_codes}
subj_opts = list(prog_labels)
if st.session_state.get("wl_subject") not in subj_opts:
    st.session_state.pop("wl_subject", None)      # e.g. no longer in the programs picked
bar_subject = f_subj.selectbox(
    "Subject", subj_opts, index=None, format_func=lambda c: subj_labels.get(c, c), key="wl_subject",
    placeholder="Any subject",
    help="Optional. Subjects: its sessional pool. Timetable: who can teach it in a slot.",
)

st.sidebar.divider()
st.sidebar.subheader(":material/save: Saving", anchor=False)
by = st.sidebar.text_input("Your name (required to save)")
if st.sidebar.button("Reload from Sheet", icon=":material/refresh:"):
    _reload()
    st.rerun()
_snapshot = {n: data[n] for n in wstore.TABLES if n in data}
st.sidebar.download_button(
    "Download as Excel", icon=":material/download:", file_name=f"Workload Management {dt.date.today():%Y-%m-%d}.xlsx",
    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", on_click="ignore",
    data=lambda: wexport.tables_xlsx(_snapshot, {n: t.all_columns for n, t in wstore.TABLES.items()}),
    help="Every table (staff, subjects, timetable classes, availability, teaching, duties, year plans, "
    "calendar) as one workbook, a tab each — including changes not saved yet. To keep it in SharePoint "
    "or OneDrive, upload the file there.",
)
show_setup = st.sidebar.toggle(
    "Show setup tabs", key="wl_show_setup",
    help="Year plan, Calendar and History. Hidden doesn't switch them off: year plan targets "
    "and hours still count, and a year with nothing in the Calendar uses the known block dates.",
)

# who's in view
in_view = set(staff_df.loc[staff_df["Active"].str.upper() != "FALSE", "Staff"])
if sup_filter:
    in_view &= set(staff_df.loc[staff_df["Supervisor"].isin(sup_filter), "Staff"])
if disc_filter:
    # the program's people: teaching in it this year, based in it, or able to teach one of its subjects
    in_view &= (set(teach_df.loc[teach_df["Session"].isin(year_sessions)
                                 & teach_df["Discipline"].isin(disc_filter), "Staff"])
                | set(staff_df.loc[staff_df["Home discipline"].isin(disc_filter), "Staff"])
                | set(pool_df.loc[pool_df["Code"].map(wsub.norm_code).isin(prog_codes), "Staff"]))


# --------------------------------------------------------------------------
# save bar (top, so it's visible from every tab)
# --------------------------------------------------------------------------


n_changed = sum(len(p["changed"]) for p in pending.values())
n_removed = sum(len(p["removed"]) for p in pending.values())
with _head:
    head, save_col = st.columns([5, 1], vertical_alignment="bottom")
    head.html(
        '<div class="wl-head"><div class="wl-bar"></div><div>'
        '<div class="wl-eyebrow">The College · Western Sydney University</div>'
        '<div class="wl-title">Workload Management</div>'
        f'<div class="wl-sub">Teaching hours, duties and availability · 20{yy} · '
        f'as at {as_at.day} {as_at:%b %Y}</div>'
        '</div></div>'
    )
    if n_changed or n_removed:
        st.warning(
            f"{n_changed} row(s) changed" + (f", {n_removed} removed" if n_removed else "")
            + " — not yet saved." + ("" if by else " Enter your name under Saving in the sidebar to save."),
            icon=":material/edit_note:",
        )
with save_col:
    if st.button("Save changes", icon=":material/save:", type="primary",
                 disabled=not ((n_changed or n_removed) and by), use_container_width=True):
        b = _backends()
        for t in wstore.TABLES.values():
            p = pending[t.name]
            if p["changed"] or p["removed"]:
                data[t.name] = wstore.save(b[t.name], b[wstore.LOG_NAME], t, data[t.name],
                                           p["changed"], p["removed"], by)
        st.session_state["wl_pending"] = {t: {"changed": set(), "removed": set()} for t in wstore.TABLES}
        _bump()
        st.toast(f"Saved {n_changed + n_removed} change(s).")
        st.rerun()


# --------------------------------------------------------------------------
# generic editable table
# --------------------------------------------------------------------------


def edit_table(table, visible: pd.DataFrame, column_config: dict, order: list[str],
               defaults: dict, key: str, num_rows: str = "dynamic") -> None:
    """A dynamic-rows editor over `visible` (a slice of the table). Changes,
    new rows and deleted rows are merged straight back into the session copy
    and queued for saving."""
    view = visible.copy()
    for c in order:
        if c in NUMERIC:
            view[c] = pd.to_numeric(view[c], errors="coerce")
        elif c in BOOL:
            view[c] = view[c].str.upper() != "FALSE"
        elif c in TICK:
            view[c] = view[c].map(wavail.ticked)
        elif c in DATE:
            view[c] = pd.to_datetime(view[c], errors="coerce").dt.date
    view = view[["ID"] + order].reset_index(drop=True)

    ed_key = f"{key}_{st.session_state['wl_ver']}"
    edited = st.data_editor(
        view,
        column_config={"ID": None, **column_config},
        num_rows=num_rows,
        hide_index=True,
        use_container_width=True,
        key=ed_key,
    )
    # nothing typed into this table yet: skip comparing every row (slow on big tables)
    ed_state = st.session_state.get(ed_key)
    if isinstance(ed_state, dict) and not any(ed_state.get(k) for k in ("edited_rows", "added_rows",
                                                                         "deleted_rows")):
        return

    df = data[table.name].set_index("ID", drop=False)
    before = view.set_index("ID", drop=False)
    changed, removed = set(), set()
    renames: dict[str, str] = {}

    kept_ids = {i for i in edited["ID"] if isinstance(i, str) and i}
    for rid in before.index:
        if rid not in kept_ids:
            removed.add(rid)

    for _, row in edited.iterrows():
        rid = row["ID"] if isinstance(row["ID"], str) and row["ID"] else None
        values = {c: _fmt(row[c]) for c in order}
        if rid is None:
            rid = wstore.new_id()
            values = {**{c: _fmt(v) for c, v in defaults.items()},
                      **{c: v for c, v in values.items() if v != ""}}
            df.loc[rid] = pd.Series({"ID": rid, **values}).reindex(df.columns, fill_value="")
            changed.add(rid)
            continue
        old = {c: _fmt(before.loc[rid, c]) for c in order}
        if values != old:
            if table is STAFF and values["Staff"] != old["Staff"] and old["Staff"]:
                renames[old["Staff"]] = values["Staff"]
            for c, v in values.items():
                df.loc[rid, c] = v
            changed.add(rid)

    if not (changed or removed):
        return
    data[table.name] = df.drop(index=list(removed)).reset_index(drop=True)
    pending[table.name]["changed"] |= changed
    pending[table.name]["changed"] -= removed
    pending[table.name]["removed"] |= removed

    # a renamed staff member keeps their teaching and duties
    for old_name, new_name in renames.items():
        for t in (ALLOCATIONS, ADJUSTMENTS, PLANS, AVAILABILITY, CLASSES, POOL):
            tdf = data[t.name]
            hit = tdf["Staff"] == old_name
            if hit.any():
                tdf.loc[hit, "Staff"] = new_name
                pending[t.name]["changed"] |= set(tdf.loc[hit, "ID"])
    _bump()
    st.rerun()


staff_names = sorted(n for n in staff_df["Staff"] if n)

# the Teaching and Duties editors' columns — also used by the grid's cell editor
ALLOC_COLUMNS = {
    "Staff": st.column_config.SelectboxColumn("✏️ Staff", options=staff_names, required=True),
    "Session": st.column_config.SelectboxColumn("✏️ Session", options=year_sessions, required=True,
                                                width="small"),
    "Block": st.column_config.SelectboxColumn("✏️ Block", options=cfg.BLOCK_OPTIONS, required=True, width="small"),
    "Discipline": st.column_config.SelectboxColumn("✏️ Program", options=disciplines),
    "Subject": st.column_config.TextColumn("✏️ Subject / unit"),
    "Classes": st.column_config.NumberColumn("✏️ Classes", min_value=0, step=1, width="small"),
    "DI hrs/wk": st.column_config.NumberColumn(
        "✏️ DI hrs/wk", min_value=0, step=0.5, required=True,
        help="Direct Instruction hours per week for this line (face-to-face, online or hybrid).",
    ),
    "Notes": st.column_config.TextColumn("✏️ Notes", width="medium"),
}
ALLOC_ORDER = ["Staff", "Session", "Block", "Discipline", "Subject", "Classes", "DI hrs/wk", "Notes"]
ADJ_COLUMNS = {
    "Staff": st.column_config.SelectboxColumn("✏️ Staff", options=staff_names, required=True),
    "Session": st.column_config.SelectboxColumn("✏️ Session", options=year_sessions, required=True,
                                                width="small"),
    "Block": st.column_config.SelectboxColumn("✏️ Block", options=cfg.BLOCK_OPTIONS, required=True, width="small"),
    "Weeks": st.column_config.NumberColumn(
        "✏️ Weeks", min_value=0, step=1, width="small",
        help="Blank = the whole block. Otherwise how many weeks of the block it covers, "
        "from the block's start.",
    ),
    "Type": st.column_config.SelectboxColumn("✏️ Type", options=cfg.ADJUSTMENT_TYPES, required=True),
    "Acting role": st.column_config.SelectboxColumn(
        "✏️ Acting role", options=cfg.ACTING_ROLES,
        help="Higher duties: the role they're acting in — the DI hours it doesn't teach "
        "become HDA hours. N/A for anything without an acting role; enter hours/week instead.",
    ),
    "DI relief hrs/wk": st.column_config.NumberColumn(
        "✏️ Hours/wk", min_value=0, step=0.5,
        help="Acting role N/A or anything other than higher duties: hours per week it takes "
        "out of teaching.",
    ),
    "Notes": st.column_config.TextColumn("✏️ Notes", width="medium",
                                         help="e.g. dates, approval reference."),
}
ADJ_ORDER = ["Staff", "Session", "Block", "Weeks", "Type", "Acting role", "DI relief hrs/wk", "Notes"]
# campuses: the configured list first, then any others already in the Sheet
campuses = list(dict.fromkeys(cfg.CAMPUSES + sorted({c for c in class_df["Campus"] if c} - set(cfg.CAMPUSES))))
CLASS_COLUMNS = {
    "Staff": st.column_config.SelectboxColumn("✏️ Teacher", options=staff_names,
                                              help="Who teaches it. Blank = needs a teacher."),
    "Session": st.column_config.SelectboxColumn("✏️ Session", options=year_sessions, required=True, width="small"),
    "Block": st.column_config.SelectboxColumn("✏️ Block", options=cfg.BLOCKS, required=True, width="small"),
    "Day": st.column_config.SelectboxColumn("✏️ Day", options=list(cfg.AVAILABILITY_DAYS), required=True,
                                            width="small"),
    "Time": st.column_config.SelectboxColumn("✏️ Time", options=cfg.AVAILABILITY_PERIODS, required=True),
    "Campus": st.column_config.SelectboxColumn("✏️ Campus", options=campuses),
    "Discipline": st.column_config.SelectboxColumn("✏️ Program", options=disciplines),
    "Subject": st.column_config.TextColumn("✏️ Subject / unit"),
    "DI hrs/wk": st.column_config.NumberColumn(
        "✏️ DI hrs/wk", min_value=0, step=0.5, width="small",
        help=f"Blank = one slot, {cfg.CLASS_HOURS:g} h a week, for the block."),
    "Notes": st.column_config.TextColumn("✏️ Notes", width="medium"),
}
CLASS_EDIT = [c for c in CLASSES.columns if c != "Ref"]     # Ref: the College's class list code, kept as is


# --------------------------------------------------------------------------
# tabs
# --------------------------------------------------------------------------


_tabs = st.tabs([":material/space_dashboard: Dashboard", ":material/calendar_view_week: Timetable",
                 ":material/person: People", ":material/event_available: Availability",
                 ":material/menu_book: Subjects", ":material/school: Other teaching", ":material/trending_up: Higher duties & other duties",
                 ":material/group: Staff"]
                + ([":material/flag: Year plan", ":material/calendar_month: Calendar", ":material/history: History"]
                   if show_setup else []))
tab_dash, tab_tt, tab_person, tab_avail, tab_subj, tab_teach, tab_adj, tab_staff = _tabs[:8]
tab_plan, tab_cal, tab_hist = _tabs[8:] if show_setup else (None, None, None)

# discipline colours; HDA / other duties and other allocated hours always the same greys
_PALETTE = ["#4c78a8", "#f58518", "#e45756", "#72b7b2", "#54a24b", "#eeca3b", "#b279a2",
            "#ff9da6", "#9d755d"]
_DUTIES_COLOUR = "#9e9e9e"
_OTHER = "Other allocated"
_OTHER_COLOUR = "#c7c7c7"


def _block_limits(label: str) -> tuple[dict[str, float], dict[str, float | None]]:
    """({name: hours in the block}, {name: the role's allowance for it}) for
    every active person, from the year grid (teaching + duties)."""
    g_all, _ = rules.year_grid(staff_df, teach_df, adj_df, cal_df, yy)
    hrs = {n: (0.0 if h is None or pd.isna(h) else float(h)) for n, h in zip(g_all["Staff"], g_all[f"{label} h"])}
    s_, b_ = next((s, b) for s, b, lb in cfg.GRID_BLOCKS if lb == label)
    weeks = next((c["weeks"] for c in rules.calendar_blocks(cal_df, yy)
                  if c["Session"] == f"{yy} {s_}" and c["Block"] == b_), 0.0)
    lim = {}
    for r in staff_df.to_dict("records"):
        per_wk = rules.role_limit(r["Role"], rules.fte(r["FTE"]))
        lim[r["Staff"]] = None if per_wk is None else per_wk * weeks
    return hrs, lim


def _fmt_load(h: float, lim: float | None) -> str:
    return f"{h:,.0f} h (no limit)" if lim is None else f"{h:,.0f} of {lim:,.0f} h"


# ---------------------------------------------------------------- dashboard
with tab_dash:
    blocks = rules.calendar_blocks(cal_df, yy)
    cal_weeks = sum(b["weeks"] for b in blocks)
    d_view = {"block": "Block", "session": "Session", "year": "Year"}[p_kind]
    if d_view == "Year":
        summary = rules.summarise_year(staff_df, teach_df, adj_df, cal_df, yy, as_at, plans_df)
        if not summary.empty:
            summary = summary[summary["Staff"].isin(in_view)]
        blocks = rules.calendar_blocks(cal_df, yy)
        cal_weeks = sum(b["weeks"] for b in blocks)

        if staff_df.empty:
            st.info("Start on the Staff tab — add the people you supervise, then their teaching on "
                    "Teaching.")
        elif summary.empty:
            st.info("Nobody matches the filters at the top.")
        else:
            if not blocks:
                st.warning(f"No blocks in the Calendar for 20{yy} and no known dates on file — every hour "
                           "counts as zero until they're entered (sidebar: Show setup tabs).")

            grid, load = rules.year_grid(staff_df, teach_df, adj_df, cal_df, yy)
            load = {k: v for k, v in load.items() if k[0] in set(summary["Staff"])}
            over = rules.over_limit(load)

            labels = rules.grid_labels()
            in_view_grid = grid[grid["Staff"].isin(summary["Staff"])]
            per_block = [float(pd.to_numeric(in_view_grid[f"{lb} h"], errors="coerce").sum()) for lb in labels]
            over_per_block = [sum(1 for _, lb_ in over if lb_ == lb) for lb in labels]
            summer = summary["Summer hrs needed"].fillna(0)
            confirmed = summer[summary["Likelihood"] == "Confirmed"].sum()
            n = summary["Status"].value_counts()

            _section("Summary", f"Everyone in view, projected to the end of 20{yy}.")
            r1, r2 = st.columns(4), st.columns(4)
            r1[0].metric("Staff", len(summary), border=True)
            r1[1].metric(rules.STATUS_ON, int(n.get(rules.STATUS_ON, 0)), border=True,
                         help=f"Projected year within ±{cfg.ON_TRACK_TOLERANCE:.0%} of the target.")
            r1[2].metric(rules.STATUS_OVER, int(n.get(rules.STATUS_OVER, 0)), border=True)
            r1[3].metric(rules.STATUS_UNDER, int(n.get(rules.STATUS_UNDER, 0)), border=True)
            r2[0].metric("Hours this year", f"{summary['Total'].sum():,.0f}", border=True,
                         chart_data=per_block, chart_type="area",
                         help="Projected hours across everyone shown. Chart: hours in each block, SU2 → SU1 "
                         "(other allocated hours have no block, so aren't in it).")
            r2[1].metric("Blocks over limit", len(over), border=True, chart_data=over_per_block, chart_type="bar",
                         help="Blocks where someone's hours (teaching + duties) are above their role's limit × FTE "
                         "× the block's weeks — even if their year is on track. Casuals have no limit. "
                         "Chart: how many in each block, SU2 → SU1.")
            r2[2].metric(f"{rules.DUTIES} (h)", f"{summary['Duties'].sum():,.0f}", border=True, height="stretch",
                         help="Higher duties and other duties across everyone shown, for the year.")
            r2[3].metric("Summer hrs needed", f"{summer.sum():,.0f}", border=True, height="stretch",
                         delta=f"{confirmed:,.0f} confirmed" if summer.sum() else None, delta_color="off",
                         help="From the Year plan: summer teaching hours needed to make up underloads.")

            f1, f2 = st.columns([1, 2])
            find = f1.text_input("Find a person", placeholder="Type part of a name", key="wl_find",
                                 help="Narrows the work patterns, grid and tables to matching names.")
            status_filter = f2.multiselect(
                "Show", rules.STATUSES, placeholder="Everyone — or pick a status",
                help="Filter the work patterns, grid and tables by status.",
            )
            shown = summary[summary["Status"].isin(status_filter)] if status_filter else summary
            if find.strip():
                shown = shown[shown["Staff"].str.contains(find.strip(), case=False, regex=False)]
            if shown.empty:
                st.info("Nobody matches — clear the search or the status filter.")

            # the year grid: one row per person, one column per block in calendar
            # order — the block's total hours, then what they do — tinted by how
            # full the block is; then the year against the target
            now = rules.current_block(cal_df, yy, as_at)
            totals = shown.drop_duplicates("Staff").set_index("Staff")[["Target", "Total", "Variance", "Status", "Now"]]
            g = (grid[grid["Staff"].isin(shown["Staff"])].drop_duplicates("Staff").join(totals, on="Staff")
                 .sort_values("Staff").reset_index(drop=True))

            # work patterns: a dot per person per block, coloured by how full it is
            _section(
                "Work patterns", "How full each person's blocks are, and where they stand now.",
                help="Each dot is a block someone works in, against their role's limit × FTE × the block's weeks: "
                f"healthy ({cfg.BLOCK_HEALTHY_FROM:.0%}–100 %), light (under {cfg.BLOCK_HEALTHY_FROM:.0%}), over, "
                "or casual (no limit). An empty block is normal — nobody teaches every block."
                + (f" The shaded column is the current block ({now})." if now else "")
                + f" **Now** is where each person stands at the As at date ({as_at:%d/%m/%Y}): hours so far against "
                "the target spread evenly over the year's teaching weeks (±"
                f"{cfg.PACE_TOLERANCE:.0%} = on pace), and whether the hours left still fit in the weeks to come.",
            )
            _legend(("Blocks", [(b_, c_) for b_, c_ in cfg.BAND_COLOURS.items()]),
                    ("Now", [(_plain(p_), rules.PACE_COLOURS[p_]) for p_ in rules.PACES]))
            bands = list(cfg.BAND_COLOURS)
            dots = pd.DataFrame([
                {"Staff": name, "Block": lb, "Band": rules.block_band(load[(name, lb)]),
                 "Hours": float(g.at[i, f"{lb} h"]), "What": g.at[i, lb],
                 "Of limit": "no limit" if load[(name, lb)] is None else f"{load[(name, lb)]:.0%}"}
                for i, name in g["Staff"].items() for lb in labels if (name, lb) in load
            ], columns=["Staff", "Block", "Band", "Hours", "What", "Of limit"])
            y = alt.Y("Staff:N", sort=list(g["Staff"]), title=None, scale=alt.Scale(paddingInner=0.08),
                      axis=alt.Axis(labelLimit=220, domain=False, ticks=False))
            x = alt.X("Block:N", sort=labels, title=None, scale=alt.Scale(paddingInner=0.06),
                      axis=alt.Axis(orient="top", labelAngle=0, domain=False, ticks=False))
            cells_bg = alt.Chart(pd.DataFrame([{"Staff": s_, "Block": lb} for s_ in g["Staff"] for lb in labels])
                                 ).mark_rect(color="#888888", opacity=0.1, cornerRadius=4).encode(x=x, y=y)
            layers = [cells_bg]
            if now:
                layers.append(alt.Chart(pd.DataFrame([{"Block": now}])).mark_rect(color="#54a24b", opacity=0.12)
                              .encode(x=x))
            layers.append(alt.Chart(dots).mark_circle(size=260, opacity=1).encode(
                x=x, y=y,
                color=alt.Color("Band:N", title=None,
                                scale=alt.Scale(domain=bands, range=list(cfg.BAND_COLOURS.values())), legend=None),
                tooltip=["Staff", "Block", alt.Tooltip("Hours:Q", format=",.0f"), "Of limit", "What"],
            ))
            pace_rows = shown.drop_duplicates("Staff").assign(
                Col=f"Now ({as_at:%d/%m})",
                Detail=[("no target" if e is None or pd.isna(e) else
                         f"to date {d:,.0f} h of {e:,.0f} h expected; {lft:,.0f} h left"
                         + ("" if pos is None or pd.isna(pos) else f", {pos:,.0f} h possible"))
                        for d, e, lft, pos in zip(shown.drop_duplicates("Staff")["To date"],
                                                  shown.drop_duplicates("Staff")["Expected to date"],
                                                  shown.drop_duplicates("Staff")["Left"],
                                                  shown.drop_duplicates("Staff")["Possible left"])],
            )[["Staff", "Col", "Now", "Detail"]]
            now_chart = alt.Chart(pace_rows).mark_circle(size=260, opacity=1).encode(
                x=alt.X("Col:N", title=None, axis=alt.Axis(orient="top", labelAngle=0, domain=False, ticks=False)),
                y=alt.Y("Staff:N", sort=list(g["Staff"]), axis=None),
                color=alt.Color("Now:N", title=None, legend=None,
                                scale=alt.Scale(domain=rules.PACES, range=[rules.PACE_COLOURS[p_] for p_ in rules.PACES])),
                tooltip=["Staff", "Now", alt.Tooltip("Detail:N", title="Why")],
            ).properties(width=110, height=alt.Step(30))
            patterns = (alt.hconcat(alt.layer(*layers).properties(width=alt.Step(52), height=alt.Step(30)), now_chart,
                                    spacing=4)
                        .resolve_scale(color="independent").configure_view(stroke=None))
            # a long staff list scrolls inside a box (the legend above stays in view)
            n_rows = len(g)
            with st.container(height=560 if n_rows > 15 else "content", border=n_rows > 15):
                st.altair_chart(patterns, use_container_width=False)

            _section(
                "Year grid", "Click a block to edit it, or a name to edit their whole year.",
                help="Each block: its total hours (teaching + duties), then subjects — tagged with the program when "
                "it isn't the person's own — and duties such as *Acting SC*. Colours as in Work patterns; the limit "
                f"for a full-time Teacher's 4-week block is {cfg.ROLES[cfg.DEFAULT_ROLE] * 4:g} h. "
                + (f"▶ marks the block the As at date falls in ({now}). " if now else "")
                + "Other allocated hours (Year plan) have no block, so they count only in Total.",
            )

            def _txt(fmt: str):
                # numbers as text, so blanks show blank rather than "None"
                return lambda v: "" if v is None or pd.isna(v) else format(v, fmt)

            view = g[["Staff", "Role", "Program"]].copy()
            for lb in labels:
                view[lb] = [f"{h:,.0f}h · {w}" if h is not None and not pd.isna(h) else ""
                            for h, w in zip(g[f"{lb} h"], g[lb])]
            view["Target"], view["Total"], view["Variance"] = (
                g["Target"].map(_txt(",.0f")), g["Total"].map(_txt(",.0f")), g["Variance"].map(_txt("+,.0f")))
            view["Status"] = g["Status"]
            view["Now"] = g["Now"]

            def _tint(v: float | None) -> str:
                band = rules.block_band(v)
                r, g_, b = (int(cfg.BAND_COLOURS[band][i:i + 2], 16) for i in (1, 3, 5))
                alpha = {cfg.BAND_OVER: 0.35, cfg.BAND_CASUAL: 0.18}.get(band, 0.3)
                bold = "; font-weight: 600" if band == cfg.BAND_OVER else ""
                return f"background-color: rgba({r}, {g_}, {b}, {alpha}){bold}"

            def _grid_css(df: pd.DataFrame) -> pd.DataFrame:
                css = pd.DataFrame("", index=df.index, columns=df.columns)
                for i, name in df["Staff"].items():
                    for lb in labels:
                        if (name, lb) in load:
                            css.loc[i, lb] = _tint(load[(name, lb)])
                return css

            styled = view.style.apply(_grid_css, axis=None)
            starts = {(b["Session"], b["Block"]): b for b in blocks}

            def _block_help(session: str, block: str) -> str:
                b = starts.get((f"{yy} {session}", block))
                when = (f"starts {b['start']:%d/%m/%Y}, {b['weeks']:g} weeks" if b and b["start"] is not None
                        else "no dates in the Calendar")
                return f"{yy} {session} block {block}: {when}. Total hours, then subjects and duties."

            grid_config = {
                "Staff": st.column_config.TextColumn("Name", pinned=True),
                "Role": st.column_config.TextColumn("Role", pinned=True),
                "Program": st.column_config.TextColumn("Program", pinned=True, help="Home program (Staff)."),
                "Target": st.column_config.TextColumn("Target (h)"),
                "Total": st.column_config.TextColumn("Total (h)", help="Projected year, incl. other allocated hours."),
                "Variance": st.column_config.TextColumn("± Target (h)"),
                "Now": st.column_config.TextColumn(f"Now ({as_at:%d/%m})", help="Where they stand at the As at date "
                                                   "— see Work patterns."),
            }
            for s_, b_, lb in cfg.GRID_BLOCKS:
                grid_config[lb] = st.column_config.TextColumn(f"▶ {lb} · now" if lb == now else lb,
                                                              help=_block_help(s_, b_), width="medium")
            picked = st.dataframe(styled, hide_index=True, use_container_width=True, column_config=grid_config,
                                  height=min(38 + 35 * len(view), 640), on_select="rerun", selection_mode="single-cell",
                                  key=f"wl_grid_{st.session_state.get('wl_grid_k', 0)}")
            st.download_button(
                "Export the grid (Excel)", icon=":material/download:",
                data=wexport.grid_xlsx(g, labels, load, now, sheet=f"Workload 20{yy}"),
                file_name=f"workload_grid_20{yy}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )

            # click-to-edit: a grid cell opens that person's lines for the block
            # (or, for their name, the year) in the same editors as the tabs. The
            # pick is kept in session state, as the grid's own selection is lost
            # whenever an edit redraws it.
            cells = picked.selection.cells if picked else []
            if cells:
                row, col = cells[0]
                st.session_state["wl_cell"] = (view.iloc[row]["Staff"], col)
            cell = st.session_state.get("wl_cell")
            by_label = {lb: (s, b) for s, b, lb in cfg.GRID_BLOCKS}
            if cell and cell[0] in set(g["Staff"]) and (cell[1] in by_label or cell[1] == "Staff"):
                who, what = cell
                home = staff_df.loc[staff_df["Staff"] == who, "Home discipline"].iloc[0]
                with st.container(border=True):
                    t1, t2 = st.columns([5, 1])
                    if what == "Staff":
                        sessions, blk = year_sessions, None
                        t1.markdown(f"**✏️ {who} — 20{yy}**")
                    else:
                        s, blk = by_label[what]
                        sessions = [f"{yy} {s}"]
                        t1.markdown(f"**✏️ {who} — {what}** ({yy} {s} block {blk})")
                    if t2.button("✕ Close", use_container_width=True):
                        st.session_state.pop("wl_cell", None)
                        st.session_state["wl_grid_k"] = st.session_state.get("wl_grid_k", 0) + 1
                        st.rerun()

                    def _mine(df: pd.DataFrame) -> pd.DataFrame:
                        hit = (df["Staff"] == who) & df["Session"].isin(sessions)
                        if blk:
                            hit &= df["Block"].map(lambda b: rules.in_block(b, blk))
                        mine = df[hit]
                        return mine.assign(_s=mine["Session"].map(rules.session_sort_key)).sort_values(
                            ["_s", "Block"]).drop(columns="_s")

                    new_defaults = {"Staff": who, "Session": sessions[0] if blk else new_row_session,
                                    "Block": blk or cfg.ALL_BLOCKS}
                    st.caption("Teaching" + (" — lines for block *All* run every block of the session, so a "
                                             "change there applies to all of them." if blk else ""))
                    edit_table(ALLOCATIONS, _mine(alloc_df), ALLOC_COLUMNS, ALLOC_ORDER,
                               {**new_defaults, "Discipline": home}, key=f"ed_cell_alloc_{who}_{what}")
                    st.caption("Timetabled classes")
                    edit_table(CLASSES, _mine(class_df), CLASS_COLUMNS, CLASS_EDIT,
                               {**new_defaults, "Block": blk or "1", "Day": "Mon", "Time": cfg.AVAILABILITY_PERIODS[0],
                                "Discipline": home}, key=f"ed_cell_cls_{who}_{what}")
                    st.caption("Higher duties & other duties")
                    edit_table(ADJUSTMENTS, _mine(adj_df), ADJ_COLUMNS, ADJ_ORDER,
                               {**new_defaults, "Acting role": cfg.NOT_ACTING}, key=f"ed_cell_adj_{who}_{what}")
                    st.caption("Changes show in the grid straight away; press Save changes at the top to keep them.")

            _section("Detail", "The numbers behind the grid, per person and per program.")
            with st.expander("Chart and full table", icon=":material/table_chart:"):
                # the year per person: teaching by discipline, then HDA / other duties
                long = [
                    {"Staff": r["Staff"], "Part": d, "Hours": h}
                    for _, r in shown.iterrows() for d, h in r["by_discipline"].items()
                ] + [
                    {"Staff": r["Staff"], "Part": rules.DUTIES, "Hours": r["Duties"]}
                    for _, r in shown.iterrows() if r["Duties"]
                ] + [
                    {"Staff": r["Staff"], "Part": _OTHER, "Hours": r["Other"]}
                    for _, r in shown.iterrows() if r["Other"]
                ]
                if long:
                    parts = sorted({x["Part"] for x in long} - {rules.DUTIES, _OTHER})
                    colours = [_PALETTE[i % len(_PALETTE)] for i in range(len(parts))]
                    y = alt.Y("Staff:N", sort=list(shown.sort_values("Total", ascending=False)["Staff"]),
                              title=None)
                    bars = alt.Chart(pd.DataFrame(long)).mark_bar().encode(
                        y=y,
                        x=alt.X("sum(Hours):Q", title=f"Hours in 20{yy} (projected)"),
                        color=alt.Color("Part:N", title=None,
                                        scale=alt.Scale(domain=parts + [rules.DUTIES, _OTHER],
                                                        range=colours + [_DUTIES_COLOUR, _OTHER_COLOUR]),
                                        legend=alt.Legend(orient="bottom")),
                        order=alt.Order("Part:N"),
                        tooltip=["Staff", alt.Tooltip("Part:N", title="Program / duties"),
                                 alt.Tooltip("sum(Hours):Q", title="Hours", format=",.0f")],
                    )
                    targets = shown[shown["Target"].notna()][["Staff", "Target", "To date"]]
                    target_tick = alt.Chart(targets).mark_tick(color="black", thickness=2, size=18).encode(
                        y=y, x="Target:Q", tooltip=[alt.Tooltip("Target:Q", format=",.0f")])
                    done_tick = alt.Chart(shown[["Staff", "To date"]]).mark_point(
                        shape="triangle-down", filled=True, color="black", size=60, yOffset=-10,
                    ).encode(y=y, x="To date:Q", tooltip=[alt.Tooltip("To date:Q", format=",.0f")])
                    chart = alt.layer(bars, target_tick, done_tick).properties(height=alt.Step(30))
                    st.altair_chart(chart, use_container_width=True)
                    st.caption(
                        "Bars: each person's projected year — teaching by program, then "
                        f"{rules.DUTIES} in grey and {_OTHER.lower()} hours (Year plan) in light grey. "
                        "Black tick: annual target. ▼: hours to date "
                        f"(as at {as_at:%d/%m/%Y})."
                    )

                order = {s: i for i, s in enumerate([rules.STATUS_OVER, rules.STATUS_UNDER, rules.STATUS_ON,
                                                     rules.STATUS_CASUAL])}
                table = shown.assign(_o=shown["Status"].map(order)).sort_values(["_o", "Staff"])
                hours = lambda label, help_: st.column_config.NumberColumn(label, format="%.0f", help=help_)  # noqa: E731
                st.dataframe(
                    table[["Status", "Staff", "Role", "FTE", "Target", "Teaching", "Duties", "Other", "Total",
                           "Variance", "To date", "Left", "Avg hrs/wk", "Plan", "Summer hrs needed", "Likelihood",
                           *cfg.SESSIONS, "Disciplines", "Adjustments", "Supervisor"]],
                    hide_index=True,
                    use_container_width=True,
                    column_config={
                        "Target": hours("Target (h)", f"The Year plan's target if set, otherwise role DI hrs/wk "
                                        f"× FTE × {cfg.ANNUAL_WEEKS:g} weeks."),
                        "Other": hours("Other allocated (h)", "Hours allocated outside the teaching lines — e.g. "
                                       "imported from the load tracking spreadsheet (Year plan)."),
                        "Plan": st.column_config.TextColumn("Plan?", width="small",
                                                            help="Articulated plan if underloaded (Year plan)."),
                        "Summer hrs needed": hours("Summer hrs needed", "From the Year plan."),
                        "Teaching": hours("Teaching (h)", "DI hrs/wk × the teaching weeks of each block, every "
                                          "program and session added up."),
                        "Duties": hours(f"{rules.DUTIES} (h)", "Higher duties (the DI hours an acting role "
                                        "doesn't teach) plus other duties, for the weeks they cover."),
                        "Total": hours("Total (h)", "Projected year: teaching + HDA / other duties + other "
                                       "allocated."),
                        "Variance": hours("± Target (h)", "Total − target. Positive = over."),
                        "To date": hours("To date (h)", "Teaching + duties in the teaching weeks up to the "
                                         "'As at' date."),
                        "Left": hours("Left (h)", "Target − to date: hours still to reach the target by year end."),
                        "Avg hrs/wk": st.column_config.NumberColumn(
                            "Avg hrs/wk", format="%.1f",
                            help=f"Total ÷ {cfg.ANNUAL_WEEKS:g} weeks — comparable with the role's "
                            "DI hrs/wk (16 for a full-time Teacher).",
                        ),
                        **{s: hours(f"{s} (h)", f"Teaching + duties in {yy} {s}.") for s in cfg.SESSIONS},
                        "Disciplines": st.column_config.TextColumn("Programs", width="medium"),
                        "Adjustments": st.column_config.TextColumn("HDA / other duties", width="medium"),
                    },
                )
                st.caption(
                    f"{rules.STATUS_ON} — projected year within ±{cfg.ON_TRACK_TOLERANCE:.0%} of the target. "
                    f"{rules.STATUS_OVER} / {rules.STATUS_UNDER} — outside it. "
                    "One row per person, however many programs they teach in."
                )

            # discipline view
            with st.expander("By program", icon=":material/category:"):
                rows = []
                y_alloc = teach_df[teach_df["Session"].isin(year_sessions) & teach_df["Staff"].isin(shown["Staff"])]
                for d, g in y_alloc.groupby(y_alloc["Discipline"].replace("", "(none)")):
                    r = {"Program": d, "Staff": g["Staff"].nunique(),
                         "Classes": sum(rules.num(c) for c in g["Classes"])}
                    for s in cfg.SESSIONS:
                        r[f"{s} (h)"] = sum(
                            rules.num(line["DI hrs/wk"]) * b["weeks"]
                            for _, line in g[g["Session"] == f"{yy} {s}"].iterrows()
                            for b in blocks if b["Session"] == f"{yy} {s}" and rules.in_block(line["Block"], b["Block"])
                        )
                    r["Year (h)"] = sum(r[f"{s} (h)"] for s in cfg.SESSIONS)
                    rows.append(r)
                if rows:
                    st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True)
                    st.caption("Teaching hours in each program, by session.")
                else:
                    st.caption("No teaching this year.")

            st.download_button(
                "Export this view (CSV)", icon=":material/download:",
                data=table.drop(columns=["by_discipline", "_o"]).to_csv(index=False).encode("utf-8-sig"),
                file_name=f"workload_20{yy}.csv",
                mime="text/csv",
            )
    else:
        yb_d = {b["Label"]: b for b in wtt.year_blocks(yy)}
        d_labels = p_labels
        if d_view == "Block":
            d_title = f"{yb_d[focus_lb]['Name']} · {yb_d[focus_lb]['Session']}"
            d_word = "this block"
        else:
            d_title = f"{SESSION_NAMES.get(period[2:], period[2:])} session · {yy} {period[2:]}"
            d_word = "this session"
        d_keys = {(f"{yy} {s}", b): lb for s, b, lb in cfg.GRID_BLOCKS if lb in d_labels}

        pl = rules.period_loads(staff_df, teach_df, adj_df, cal_df, yy, d_labels)
        pl = pl[pl["Staff"].isin(in_view)].reset_index(drop=True)
        # a boolean Series, not a list: an empty list would select no columns
        d_cls = class_df[pd.Series([(s, b) in d_keys for s, b in zip(class_df["Session"], class_df["Block"])],
                                   index=class_df.index, dtype=bool)]
        if disc_filter:
            d_cls = d_cls[wtt.in_programs(d_cls, disc_filter, prog_codes)]
        d_open = d_cls[~wtt.assigned(d_cls)]
        busy = pl[pl["Hours"] > 0]
        idle = sorted(pl.loc[pl["Hours"] <= 0, "Staff"])
        n_over = int((pl["Band"] == cfg.BAND_OVER).sum())
        ys = rules.summarise_year(staff_df[staff_df["Staff"].isin(in_view)], teach_df, adj_df, cal_df, yy, as_at,
                                  plans_df)
        year_status = dict(zip(ys["Staff"], ys["Status"])) if not ys.empty else {}

        _section(d_title, f"Everyone in view: who's teaching {d_word}, how full they are, and what still needs "
                 "a teacher.",
                 help="Hours are teaching (Timetable classes and Other teaching) plus duties in "
                 f"{d_word}. Each person's allowance is their role's limit × FTE × the teaching weeks; "
                 "casual teachers have none. Switch to **Year** for targets and the year grid.")
        if staff_df.empty:
            st.info("Start on the Staff tab — add the people you supervise, then their classes on the Timetable.")
        else:
            t = st.columns(5)
            t[0].metric("Classes", len(d_cls), border=True, help=f"Classes on the Timetable {d_word}.")
            t[1].metric("Need a teacher", len(d_open), border=True,
                        help="Classes with no teacher yet — listed below.")
            t[2].metric("Over their limit", n_over, border=True,
                        help=f"People whose hours {d_word} are above their allowance.")
            t[3].metric("Sessionals booked", int(busy["Staff"].isin(casuals).sum()), border=True,
                        help=f"Casual teachers with any hours {d_word}.")
            t[4].metric(f"Hours {d_word}", f"{pl['Hours'].sum():,.0f}", border=True,
                        help="Teaching + duties across everyone in view.")

            _section("Load", f"Each person's hours {d_word} against their allowance.",
                     help="Bar = hours, coloured by how full: Over (above the allowance), Healthy "
                     f"({cfg.BLOCK_HEALTHY_FROM:.0%}–100 %), Light (under {cfg.BLOCK_HEALTHY_FROM:.0%}), Casual "
                     "(no limit). The grey tick is the allowance. Hover a bar for the subjects and duties.")
            if busy.empty:
                st.caption(f"Nobody in view has any hours {d_word} yet.")
            else:
                ch = busy.assign(
                    _o=busy["Load"].fillna(-1),
                    Allow=busy["Allowance"],
                    Label=[f"{h:,.0f} h" if pd.isna(a) else f"{h:,.0f} of {a:,.0f} h"
                           for h, a in zip(busy["Hours"], busy["Allowance"])],
                    Pct=[None if pd.isna(x) else f"{x:.0%}" for x in busy["Load"]],
                ).sort_values(["_o", "Hours"], ascending=False)
                order = list(ch["Staff"])
                y = alt.Y("Staff:N", sort=order, title=None, axis=alt.Axis(labelLimit=180))
                base = alt.Chart(ch)
                bars = base.mark_bar(cornerRadiusTopRight=4, cornerRadiusBottomRight=4, height=16).encode(
                    x=alt.X("Hours:Q", title="Hours"), y=y,
                    color=alt.Color("Band:N", legend=None, scale=alt.Scale(
                        domain=list(cfg.BAND_COLOURS), range=list(cfg.BAND_COLOURS.values()))),
                    tooltip=["Staff", "Role", alt.Tooltip("Label:N", title="Hours"),
                             alt.Tooltip("Pct:N", title="Of allowance"), "Band", "What"],
                )
                ticks = base.transform_filter("isValid(datum.Allow)").mark_tick(
                    color="#8a8a8a", thickness=2, size=22).encode(x="Allow:Q", y=y)
                labels_ = base.mark_text(align="left", dx=6, color="#8a8a8a", fontSize=11).encode(
                    x=alt.X("max_x:Q"), y=y, text="Label:N",
                ).transform_calculate(max_x="max(datum.Hours, isValid(datum.Allow) ? datum.Allow : 0)")
                _legend(("", [(b, c) for b, c in cfg.BAND_COLOURS.items()] + [("Allowance", "#8a8a8a")]))
                # 28 px a person: a whole-chart height let Streamlit squash two or three rows into one
                st.altair_chart((bars + ticks + labels_).properties(height=alt.Step(28)),
                                use_container_width=True)
                with st.expander("As a table, with each person's year", icon=":material/table_chart:"):
                    st.dataframe(
                        ch.assign(Year=ch["Staff"].map(year_status).fillna(""))[
                            ["Staff", "Role", "Hours", "Allowance", "Pct", "Band", "Year", "What"]],
                        hide_index=True, use_container_width=True,
                        column_config={
                            "Hours": st.column_config.NumberColumn(format="%.0f"),
                            "Allowance": st.column_config.NumberColumn(format="%.0f"),
                            "Pct": st.column_config.TextColumn("Of allowance"),
                            "Year": st.column_config.TextColumn("Year", help="Projected year against target."),
                            "What": st.column_config.TextColumn("Teaching and duties", width="large"),
                        },
                    )
            if idle and len(idle) <= 12:
                st.caption(f"Nothing {d_word} yet: " + ", ".join(idle))
            elif idle:
                with st.expander(f"{len(idle)} people with nothing {d_word} yet", icon=":material/person_off:"):
                    st.write(", ".join(idle))

            _section("Classes needing a teacher", "Click one to open it on the Timetable tab.")
            if d_open.empty:
                st.caption("None — every class on the Timetable has a teacher." if not d_cls.empty
                           else f"No classes on the Timetable {d_word} yet.")
            else:
                dd = {d: i for i, d in enumerate(cfg.AVAILABILITY_DAYS)}
                pp = {p: i for i, p in enumerate(cfg.AVAILABILITY_PERIODS)}
                ov = d_open.assign(
                    Blk=[d_keys[(s, b)] for s, b in zip(d_open["Session"], d_open["Block"])],
                    _l=[rules.grid_labels().index(d_keys[(s, b)]) for s, b in zip(d_open["Session"], d_open["Block"])],
                    _d=d_open["Day"].map(dd), _t=d_open["Time"].map(pp),
                ).sort_values(["_l", "_d", "_t"]).reset_index(drop=True)
                ov_key = f"dash_open_{st.session_state.get('dash_open_k', 0)}"

                def _open_slot(key=ov_key, frame=ov):
                    # runs before the rerun, so it can set the Showing filter at the top
                    rows = st.session_state[key]["selection"]["rows"]
                    if not rows:
                        return
                    r_ = frame.iloc[rows[0]]
                    st.session_state[f"wl_period_{yy}"] = f"B:{r_['Blk']}"
                    st.session_state["tt_slot"] = (r_["Day"], r_["Time"])
                    code_ = wsub.code_of(r_["Subject"])
                    if code_ in prog_labels:        # the subject view, on this class
                        st.session_state["wl_subject"], st.session_state["tt_view"] = code_, "By subject"
                        st.session_state["tt_pick"] = r_["ID"]
                    else:
                        st.session_state["tt_view"] = "Week grid"
                    st.session_state["tt_grid_k"] = st.session_state.get("tt_grid_k", 0) + 1
                    # a fresh table next time, so the pick isn't applied again
                    st.session_state["dash_open_k"] = st.session_state.get("dash_open_k", 0) + 1
                    st.session_state["dash_open_msg"] = (
                        f"Opened {r_['Blk']} {cfg.AVAILABILITY_DAYS.get(r_['Day'], r_['Day'])} {r_['Time']} "
                        "on the **Timetable** tab — go there to assign a teacher.")

                st.dataframe(
                    ov[["Blk", "Day", "Time", "Campus", "Subject", "Discipline"]], hide_index=True,
                    use_container_width=True, on_select=_open_slot, selection_mode="single-row", key=ov_key,
                    column_config={"Blk": st.column_config.TextColumn("Block", width="small"),
                                   "Discipline": st.column_config.TextColumn("Program")},
                )
            if st.session_state.get("dash_open_msg"):
                st.success(st.session_state.pop("dash_open_msg"), icon=":material/calendar_view_week:")

    gaps = rules.calendar_gaps(teach_df, adj_df, cal_df, yy)
    if gaps:
        st.warning("Teaching or duties in blocks with no teaching weeks in the Calendar "
                   "(counted as zero): " + ", ".join(gaps))
    if blocks and cal_weeks < cfg.ANNUAL_WEEKS - 1e-9:
        st.info(f"The Calendar has only {cal_weeks:g} teaching weeks in 20{yy} — fewer than the "
                f"{cfg.ANNUAL_WEEKS:g} the target assumes, so some blocks are probably missing.")
    missing = (rules.orphans(staff_df, teach_df) + rules.orphans(staff_df, adj_df)
               + rules.orphans(staff_df, plans_df))
    if missing:
        st.warning("Teaching or duties for people not on the Staff list: "
                   + ", ".join(sorted(set(missing))))
    dupes = staff_df["Staff"][staff_df["Staff"].duplicated() & (staff_df["Staff"] != "")]
    if not dupes.empty:
        st.warning("The same name is on the Staff list twice: " + ", ".join(sorted(set(dupes)))
                   + " — keep one row per person; teaching in other programs goes on Teaching.")


def _year_rows(df: pd.DataFrame) -> pd.DataFrame:
    """Rows in the selected year, plus half-entered rows with no session yet."""
    return df[df["Session"].isin(year_sessions) | (df["Session"] == "")]


# ---------------------------------------------------------------- teaching
with tab_teach:
    st.caption(
        "Teaching that isn't on the Timetable — classes on the Timetable count automatically. "
        f"One line per class or subject someone teaches in 20{yy}. Pick the session and block "
        "on each line; block *All* = the same hours every block of that session. Someone "
        "teaching in several programs just has several lines — the dashboard adds them up."
    )
    vis = _year_rows(alloc_df)
    vis = vis[vis["Staff"].isin(in_view) | (vis["Staff"] == "")]
    if disc_filter:
        vis = vis[vis["Discipline"].isin(disc_filter) | (vis["Discipline"] == "")]
    vis = vis.assign(_s=vis["Session"].map(rules.session_sort_key)).sort_values(
        ["Staff", "_s", "Block", "Subject"]).drop(columns="_s")
    edit_table(
        ALLOCATIONS, vis,
        column_config=ALLOC_COLUMNS,
        order=ALLOC_ORDER,
        defaults={"Session": new_row_session, "Block": cfg.ALL_BLOCKS,
                  "Discipline": disc_filter[0] if len(disc_filter) == 1 else ""},
        key="ed_alloc",
    )

    with st.expander("Copy teaching from another year", icon=":material/content_copy:"):
        others = [y for y in years if y != yy]
        src = st.selectbox("From", others, key="copy_src", format_func=lambda y: f"20{y}",
                           index=others.index(f"{int(yy) - 1:02d}") if f"{int(yy) - 1:02d}" in others else 0)
        st.caption(f"Copies every line for the staff in view from 20{src} into the same sessions "
                   f"of 20{yy}. Nothing is saved until you press Save.")
        if st.button(f"Copy 20{src} → 20{yy}"):
            rows = wstore.copy_year(alloc_df, src, yy, staff=in_view)
            _add_rows(ALLOCATIONS, rows)
            st.toast(f"Copied {len(rows)} line(s).")
            st.rerun()


# ---------------------------------------------------------------- adjustments
with tab_adj:
    st.caption(cfg.ADJUSTMENT_HELP)
    vis = _year_rows(adj_df)
    vis = vis[vis["Staff"].isin(in_view) | (vis["Staff"] == "")]
    vis = vis.assign(_s=vis["Session"].map(rules.session_sort_key)).sort_values(
        ["Staff", "_s", "Block"]).drop(columns="_s")
    edit_table(
        ADJUSTMENTS, vis,
        column_config=ADJ_COLUMNS,
        order=ADJ_ORDER,
        defaults={"Session": new_row_session, "Block": cfg.ALL_BLOCKS, "Acting role": cfg.NOT_ACTING},
        key="ed_adj",
    )
    st.caption(" · ".join(
        f"{a} → {b}: {cfg.ROLES[a] - cfg.ROLES[b]:g} h/wk HDA"
        for a, b in [("Teacher (Ongoing)", "Subject Coordinator"), ("Subject Coordinator", "Program Coordinator"),
                     ("Program Coordinator", "Associate Director")]
    ) + " (full-time; × FTE).")


# ---------------------------------------------------------------- year plan
def _update_rows(table, updates: dict[str, dict]) -> None:
    df = data[table.name]
    for rid, vals in updates.items():
        for c, v in vals.items():
            df.loc[df["ID"] == rid, c] = v
    pending[table.name]["changed"] |= set(updates)


def _remove_rows(table, ids: set[str]) -> None:
    if not ids:
        return
    df = data[table.name]
    data[table.name] = df[~df["ID"].isin(ids)].reset_index(drop=True)
    pending[table.name]["changed"] -= ids
    pending[table.name]["removed"] |= ids


def _set_pool(want: dict, scope) -> int:
    """Make the teaching pool rows `scope` selects say `want`; returns how
    many rows changed."""
    updates, adds, removes = wsub.diff(data[POOL.name], want, scope)
    _update_rows(POOL, updates)
    _add_rows(POOL, [{"ID": wstore.new_id(), **r} for r in adds])
    _remove_rows(POOL, removes)
    _bump()
    return len(updates) + len(adds) + len(removes)


def _group_ids(cid: str) -> list[str]:
    """The classes taught together with `cid`: from the College's class list,
    every meeting of its group in that block (one teacher for them all);
    otherwise just itself."""
    row = class_df.loc[class_df["ID"] == cid]
    if row.empty or not str(row.iloc[0]["Ref"]).strip():
        return [cid]
    r = row.iloc[0]
    g = wcl.group_of(r["Ref"])
    same = class_df[(class_df["Session"] == r["Session"]) & (class_df["Block"] == r["Block"])
                    & (class_df["Ref"].str.startswith(g))]
    return [i for i, ref in zip(same["ID"], same["Ref"]) if wcl.group_of(ref) == g] or [cid]


def _subject_text(code: str) -> str:
    return subj_labels.get(code, code)


if show_setup:
    with tab_plan:
        year = rules.year_label(yy)
        st.caption(
            f"One row per person for {year}, all optional. **Target** replaces role × FTE × "
            f"{cfg.ANNUAL_WEEKS:g} weeks (part-year contracts, leave — 0 counts). **Other allocated** "
            "counts hours not entered as Teaching lines, e.g. the spreadsheet's allocated hours — "
            "don't enter the same teaching both ways. The rest records how an underload will be made up."
        )

        with st.expander("Import the L&T load tracking spreadsheet", icon=":material/upload_file:"):
            st.caption(
                f"Reads the main sheet and the underload sheet into **{year}**: adds anyone not yet on "
                "Staff (matched by Employee No, then name — existing people keep their role, FTE and "
                "supervisor), and sets each person's Year plan from it: target = required load, other "
                "allocated = allocated hours, plus plan, summer hours, likelihood, subject and details. "
                "Re-importing a newer version refreshes those fields. Nothing is saved until you press Save."
            )
            up = st.file_uploader("Load tracking spreadsheet (.xlsx)", type=["xlsx"], key="wl_import_file")
            if up is not None:
                parsed = wimport.parse_workbook(up)
                ch = wimport.plan_changes(parsed, staff_df, plans_df, year)
                for w in parsed.warnings:
                    st.warning(w)
                i1, i2, i3, i4 = st.columns(4)
                i1.metric("People in the file", len(parsed.people))
                i2.metric("New staff", len(ch.new_staff))
                i3.metric(f"New {year} plans", len(ch.new_plans))
                i4.metric("Updates", len(ch.staff_updates) + len(ch.plan_updates))
                st.dataframe(
                    pd.DataFrame([{
                        "Name": p["name"], "Employee No": p["emp"], "Unit": p["unit"], "Required": p["required"],
                        "Allocated": p["allocated"], "Plan": p["plan"], "Summer hrs": p["summer"],
                        "Likelihood": p["likelihood"], "Subject": p["subject"], "Details": p["details"],
                    } for p in parsed.people]),
                    hide_index=True, use_container_width=True, height=250,
                )
                n_changes = (len(ch.new_staff) + len(ch.new_plans) + len(ch.staff_updates)
                             + len(ch.plan_updates))
                if st.button(f"Apply to {year}", disabled=not n_changes,
                             help="Nothing to change." if not n_changes else None):
                    _add_rows(STAFF, ch.new_staff)
                    _update_rows(STAFF, ch.staff_updates)
                    _add_rows(PLANS, ch.new_plans)
                    _update_rows(PLANS, ch.plan_updates)
                    _bump()
                    st.toast(f"{n_changes} change(s) ready — press Save to keep them.")
                    st.rerun()

        vis = plans_df[(plans_df["Year"].astype(str).str.strip() == year) | (plans_df["Year"] == "")]
        vis = vis[vis["Staff"].isin(in_view) | (vis["Staff"] == "")].sort_values("Staff")
        edit_table(
            PLANS, vis,
            column_config={
                "Staff": st.column_config.SelectboxColumn("✏️ Staff", options=staff_names, required=True),
                "Target (h)": st.column_config.NumberColumn(
                    "✏️ Target (h)", min_value=0, step=1,
                    help=f"Blank = role × FTE × {cfg.ANNUAL_WEEKS:g} weeks. 0 = no load this year (e.g. on leave).",
                ),
                "Other allocated (h)": st.column_config.NumberColumn(
                    "✏️ Other allocated (h)", min_value=0, step=1,
                    help="Hours allocated that aren't Teaching lines (e.g. from the spreadsheet).",
                ),
                "Plan": st.column_config.SelectboxColumn("✏️ Plan?", options=cfg.PLAN_OPTIONS, width="small",
                                                         help="Articulated plan if underloaded."),
                "Summer hrs needed": st.column_config.NumberColumn("✏️ Summer hrs needed", min_value=0, step=1),
                "Likelihood": st.column_config.SelectboxColumn("✏️ Likelihood", options=cfg.LIKELIHOOD_OPTIONS),
                "Subject": st.column_config.TextColumn("✏️ Subject", help="e.g. EDUC1010"),
                "Notes": st.column_config.TextColumn("✏️ Notes / details", width="large"),
            },
            order=["Staff", "Target (h)", "Other allocated (h)", "Plan", "Summer hrs needed", "Likelihood",
                   "Subject", "Notes"],
            defaults={"Year": year},
            key="ed_plan",
        )


# ---------------------------------------------------------------- calendar
if show_setup:
    with tab_cal:
        st.caption(
            f"Each block of 20{yy}: when it starts and how many teaching weeks it has. Hours are "
            "DI hrs/wk × these weeks, and 'to date' counts the weeks up to the As at date. "
            f"The target stays {cfg.ANNUAL_WEEKS:g} weeks' worth however many blocks the year has — "
            "nobody teaches every block. Breaks between blocks simply aren't listed."
        )
        c1, c2 = st.columns([1, 3])
        c1.metric("Teaching weeks", f"{cal_weeks:g}")
        new_blocks, fills = rules.calendar_fill(cal_df, yy)
        if (new_blocks or fills) and c2.button(
            f"➕ Add the year's blocks, with the known dates ({len(new_blocks)} new, {len(fills)} to fill in)",
            help="Adds any of the year's blocks not yet listed, and fills blank start dates / weeks "
            "from the dates on file. Nothing is saved until you press Save.",
        ):
            for rid, vals in fills.items():
                for c, v in vals.items():
                    cal_df.loc[cal_df["ID"] == rid, c] = v
            pending[CALENDAR.name]["changed"] |= set(fills)
            _add_rows(CALENDAR, [{"ID": wstore.new_id(), **r} for r in new_blocks])
            _bump()
            st.rerun()
        vis = _year_rows(cal_df)
        vis = vis.assign(_s=vis["Session"].map(rules.session_sort_key)).sort_values(["_s", "Block"]).drop(columns="_s")
        edit_table(
            CALENDAR, vis,
            column_config={
                "Session": st.column_config.SelectboxColumn("✏️ Session", options=year_sessions, required=True),
                "Block": st.column_config.SelectboxColumn("✏️ Block", options=cfg.BLOCKS, required=True, width="small"),
                "Start date": st.column_config.DateColumn("✏️ Start date", format="DD/MM/YYYY"),
                "Teaching weeks": st.column_config.NumberColumn("✏️ Teaching weeks", min_value=0, step=1),
                "Notes": st.column_config.TextColumn("✏️ Notes", width="medium"),
            },
            order=["Session", "Block", "Start date", "Teaching weeks", "Notes"],
            defaults={"Session": new_row_session},
            key="ed_cal",
        )


# ---------------------------------------------------------------- staff
with tab_staff:
    st.caption(
        "Everyone whose workload is managed here — one row per person, even if they teach "
        "in several programs. Role sets the annual target (DI hrs/wk × "
        f"{cfg.ANNUAL_WEEKS:g} weeks); FTE scales it; a Year plan target overrides it for that "
        "year. Untick Active for someone who's left — "
        "their history stays."
    )
    with st.expander("Upload staff and teaching from Excel", icon=":material/upload_file:"):
        st.caption(
            "Download the template, fill in the **Staff** sheet — and the **Teaching** sheet too if you "
            "like, one line per subject — then upload it. A staff list in another layout works too if its "
            "first sheet's name starts with *Staff* and it has Name, Role and Program columns. People "
            "already here are matched by Employee No, then by name in either order (*Abdullah Al Aabed* is "
            "*Al Aabed, Mr Abdullah*), so nobody is added twice. Blank cells keep what's on file, notes are "
            "added to, and the same file can be uploaded again. Nothing is saved until you press Save."
        )
        st.download_button(
            "Download the template", icon=":material/download:", data=wupload.template_xlsx(disciplines, year_sessions),
            file_name="workload_upload_template.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        up_file = st.file_uploader("Filled-in file (.xlsx)", type=["xlsx"], key="wl_upload_file")
        if up_file is not None:
            up = wupload.parse_upload(up_file, disciplines)
            ch = wupload.upload_changes(up, staff_df, alloc_df)
            u = st.columns(4)
            u[0].metric("New staff", len(ch.new_staff))
            u[1].metric("Staff updated", len(ch.staff_updates))
            u[2].metric("New teaching lines", len(ch.new_teaching))
            u[3].metric("Teaching updated", len(ch.teaching_updates))
            if ch.check:
                st.warning("**Check before applying — new, but like someone already here:**\n"
                           + "\n".join(f"- {x}" for x in ch.check), icon=":material/group:")
            skipped = up.problems + ch.problems
            if skipped:
                st.warning(f"**{len(skipped)} row(s) skipped:**\n" + "\n".join(f"- {x}" for x in skipped))
            if up.notes:
                st.info("\n".join(f"- {x}" for x in up.notes))
            name_by_id = {**dict(zip(staff_df["ID"], staff_df["Staff"])),
                          **{r["ID"]: r["Staff"] for r in ch.new_staff}}
            alloc_by_id = alloc_df.set_index("ID")
            preview = (
                [{"What": "New staff", "Who": r["Staff"],
                  "Details": " · ".join(f"{c}: {r[c]}" for c in ("Role", "FTE", "Supervisor", "Home discipline")
                                        if r.get(c))} for r in ch.new_staff]
                + [{"What": "Staff updated", "Who": name_by_id.get(i, i)
                    + (f"  ← {ch.matched[i]}" if i in ch.matched else ""),
                    "Details": " · ".join(f"{c}: {v}" for c, v in upd.items())} for i, upd in ch.staff_updates.items()]
                + [{"What": "New teaching", "Who": r["Staff"],
                    "Details": " · ".join(str(r.get(c, "")) for c in ("Session", "Block", "Subject", "Discipline")
                                          if r.get(c)) + f" · {r.get('DI hrs/wk', '')} hrs/wk"}
                   for r in ch.new_teaching]
                + [{"What": "Teaching updated", "Who": alloc_by_id.loc[i, "Staff"],
                    "Details": f"{alloc_by_id.loc[i, 'Session']} {alloc_by_id.loc[i, 'Subject']} — "
                    + " · ".join(f"{c}: {v}" for c, v in upd.items())} for i, upd in ch.teaching_updates.items()]
            )
            if preview:
                st.dataframe(pd.DataFrame(preview), hide_index=True, use_container_width=True,
                             height=min(38 + 35 * len(preview), 320))
            if st.button(f"Apply {ch.count} change(s)", type="primary", disabled=not ch.count,
                         help="Nothing to change." if not ch.count else None):
                _add_rows(STAFF, ch.new_staff)
                _update_rows(STAFF, ch.staff_updates)
                _add_rows(ALLOCATIONS, ch.new_teaching)
                _update_rows(ALLOCATIONS, ch.teaching_updates)
                _bump()
                st.toast(f"{ch.count} change(s) ready — press Save to keep them.")
                st.rerun()

    vis = staff_df
    if sup_filter:
        vis = vis[vis["Supervisor"].isin(sup_filter) | (vis["Supervisor"] == "")]
    edit_table(
        STAFF, vis.sort_values("Staff"),
        column_config={
            "Staff": st.column_config.TextColumn("✏️ Name", required=True),
            "Employee No": st.column_config.TextColumn("✏️ Employee No", width="small",
                                                       help="Used to match people on import."),
            "Role": st.column_config.SelectboxColumn(
                "✏️ Role", options=cfg.STAFF_ROLES, required=True,
                help="Sets the DI hrs/wk behind the annual target — " + _limits + " full-time. "
                "Casual: no target.",
            ),
            "FTE": st.column_config.NumberColumn("✏️ FTE", min_value=0.1, max_value=1.0, step=0.1, width="small"),
            "Supervisor": st.column_config.TextColumn("✏️ Supervisor"),
            "Home discipline": st.column_config.SelectboxColumn("✏️ Home program", options=disciplines),
            "Campuses": st.column_config.TextColumn(
                "✏️ Campuses", width="medium",
                help="Where they can teach, with ; between — " + ", ".join(cfg.CAMPUSES) + ". Blank = any. A "
                "session's availability can name different ones."),
            "Skills": st.column_config.TextColumn(
                "✏️ Skills", width="medium",
                help="Short tags with ; between, e.g. Marketing; Statistics. Sessionals whose skills match a "
                "subject's are suggested for it on the Subjects tab."),
            "Active": st.column_config.CheckboxColumn("✏️ Active", width="small"),
            "Notes": st.column_config.TextColumn("✏️ Notes", width="medium"),
        },
        order=["Staff", "Employee No", "Role", "FTE", "Supervisor", "Home discipline", "Campuses", "Skills",
               "Active", "Notes"],
        defaults={"Role": cfg.DEFAULT_ROLE, "FTE": "1", "Active": "TRUE",
                  "Supervisor": sup_filter[0] if len(sup_filter) == 1 else ""},
        key="ed_staff",
    )


# ---------------------------------------------------------------- availability
# The Availability tab is in Western Sydney University crimson (#990033, the
# app's theme colour): solid = available / covered, pale = short or not.
_CRIMSON = cfg.BAND_COLOURS[cfg.BAND_OVER]
_PALE_CRIMSON, _MID_CRIMSON = "#f4d9e1", "#dc9fb2"
_OFF = "rgba(136, 136, 136, 0.2)"        # an unticked slot; reads in light and dark mode
_MUTED = "#8a8a8a"                       # chart text that must read on light and dark backgrounds
_MEETS, _SHORT = "Meets target", "Short"


def _period_start(p: str) -> str:
    """When a period starts, for narrow column headers: "8-11am" → "8am",
    "11:30am-2:30pm" → "11:30"."""
    start, _, end = p.partition("-")
    if start[-2:] in ("am", "pm"):
        start = start[:-2]
    return start if ":" in start else start + end[-2:]


def _availability_bars(df: pd.DataFrame, cat: str, order: list[str], target: int, title: str, sub: str):
    """Grouped bars per day (or period): people available at some point (pale)
    and in the weakest slot (crimson, marked "short N" when below target),
    against a dashed target line."""
    long = df.melt(id_vars=cat, var_name="Measure", value_name="Staff")
    long["Label"] = [f"short {target - n}" if m == "Weakest slot" and n < target else ""
                     for m, n in zip(long["Measure"], long["Staff"])]
    measures = ["At some point", "Weakest slot"]
    enc = dict(x=alt.X(f"{cat}:N", sort=order, title=None, axis=alt.Axis(labelAngle=0)),
               xOffset=alt.XOffset("Measure:N", sort=measures),
               y=alt.Y("Staff:Q", title="Staff", axis=alt.Axis(tickMinStep=1)))
    bars = alt.Chart(long).mark_bar(cornerRadiusTopLeft=3, cornerRadiusTopRight=3).encode(
        **enc,
        color=alt.Color("Measure:N", title=None, scale=alt.Scale(domain=measures, range=[_MID_CRIMSON, _CRIMSON]),
                        legend=alt.Legend(orient="bottom", direction="horizontal", labelLimit=200)),
        tooltip=[cat, "Measure", "Staff"],
    )
    short = alt.Chart(long).mark_text(dy=-7, fontSize=10, color=_MUTED).encode(**enc, text="Label:N")
    rule = alt.Chart(pd.DataFrame({"Target": [target]})).mark_rule(
        strokeDash=[5, 4], color=_CRIMSON).encode(y="Target:Q", tooltip=["Target"])
    return alt.layer(bars, short, rule).properties(
        title=alt.Title(title, subtitle=sub, anchor="start", subtitleColor=_MUTED), height=260)


def _availability_pills(resp: pd.DataFrame):
    """Each person's week as a row of pills: their slot count, then each day's
    periods — crimson where they're available, grey where not."""
    order = list(resp["Staff"])
    times = [_period_start(p) for p in cfg.AVAILABILITY_PERIODS]
    long = resp.melt(id_vars=["Staff", "Email", "Slots"], value_vars=cfg.AVAILABILITY_SLOTS,
                     var_name="Slot", value_name="Available")
    long["Day"] = long["Slot"].str.partition(" ")[0].map(cfg.AVAILABILITY_DAYS)
    long["Period"] = long["Slot"].str.partition(" ")[2]
    long["Time"] = long["Period"].map(_period_start)
    long["State"] = np.where(long["Available"], "Available", "Not available")
    rows = alt.Y("Staff:N", sort=order, title=None, scale=alt.Scale(paddingInner=0.22))
    height = alt.Step(32)
    counts = alt.Chart(resp).mark_text(fontWeight="bold", fontSize=13, color=_MUTED).encode(
        y=rows.axis(labelLimit=180, labelFontSize=13, domain=False, ticks=False, labelPadding=12),
        text="Slots:Q",
        tooltip=["Staff", "Email", alt.Tooltip("Slots:Q", title="Slots available")],
    ).properties(width=44, height=height, title=alt.Title("Slots", fontSize=12, anchor="middle"))
    days = [
        alt.Chart(long[long["Day"] == day]).mark_rect(cornerRadius=9).encode(
            x=alt.X("Time:N", sort=times, title=None, scale=alt.Scale(paddingInner=0.12),
                    axis=alt.Axis(orient="top", labelAngle=0, domain=False, ticks=False, labelFontSize=10)),
            y=rows.axis(None),
            color=alt.Color("State:N", scale=alt.Scale(domain=["Available", "Not available"],
                                                       range=[_CRIMSON, _OFF]), legend=None),
            tooltip=["Staff", "Day", "Period", "State"],
        ).properties(width=alt.Step(36), height=height, title=alt.Title(day, fontSize=13, anchor="middle"))
        for day in cfg.AVAILABILITY_DAYS.values()
    ]
    return alt.hconcat(counts, *days, spacing=10).configure_view(stroke=None)


with tab_avail:
    _fs, _fb = next((s_, b_) for s_, b_, lb in cfg.GRID_BLOCKS if lb == focus_lb)
    av_session = f"{yy} {period[2:]}" if p_kind == "session" else f"{yy} {_fs}"
    av_block = _fb if p_kind == "block" else wavail.ALL
    av_when = av_session if av_block == wavail.ALL else f"{av_session} block {av_block}"
    a2, a1 = st.columns([1, 3], vertical_alignment="bottom")
    a1.caption(
        f"**{av_when}**" + (" — a block's own answers replace the session's where someone entered them. Pick "
                            "the session under **Showing** to enter answers for the whole session."
                            if av_block != wavail.ALL else
                            " — pick a single block under **Showing** to enter answers for just that block.")
    )
    av_target = int(a2.number_input(
        "Target staff per slot", min_value=1, max_value=50, step=1, value=cfg.AVAILABILITY_TARGET,
        key="av_target", help="A slot with fewer people available than this is short.",
    ))

    resp, dupes = wavail.responses(avail_df, av_session, staff=in_view, block=av_block)
    cov = wavail.coverage(resp, av_target)
    summ = wavail.summarise(cov, len(resp))
    missing = sorted(in_view - set(resp["Staff"]))

    _section(
        "Coverage", f"How many people can teach each day and time in {av_when}.",
        help="When each person can teach in a session (a tick per day and time period, as in the scheduling "
        "team's availability survey) and how well each slot is covered, for planning timetables, cover and "
        "new classes. One row per person per session. Nothing is saved until you press Save.",
    )
    t = st.columns(4)
    t[0].metric("Respondents", f"{summ.respondents} of {summ.respondents + len(missing)}", border=True,
                help="Staff in view (filters at the top, active only) with availability for this session.")
    t[1].metric("Slots below target", f"{summ.below_target} / {summ.slots}", border=True,
                help=f"Slots with fewer than {av_target} people available.")
    t[2].metric("Thinnest slot", summ.thinnest, border=True,
                help="Fewest people available in any one slot: " + ", ".join(summ.thinnest_slots) + ".")
    t[3].metric("Best-covered slot", summ.best, border=True,
                help="Most people available in any one slot: " + ", ".join(summ.best_slots) + ".")
    if missing:
        st.caption(f"**Not yet in for {av_session}** ({len(missing)}): " + ", ".join(missing))
    if dupes:
        st.warning(f"{', '.join(dupes)}: more than one row for {av_session}. Coverage counts only the last "
                   "one; delete the others in the grid below.")

    if resp.empty:
        st.info(f"No availability for {av_session} yet. Enter it below, one person at a time or in the grid.")
    else:
        days = list(cfg.AVAILABILITY_DAYS.values())
        cells = cov.assign(
            State=np.where(cov["Short"] > 0, _SHORT, _MEETS),
            Label=[f"short {n}" if n else "" for n in cov["Short"]],
            Names=[", ".join(w) if w else "nobody" for w in cov["Who"]],
        ).drop(columns="Who")
        base = alt.Chart(cells).encode(
            x=alt.X("Day:N", sort=days, title=None, scale=alt.Scale(paddingInner=0.04),
                    axis=alt.Axis(orient="top", labelAngle=0, domain=False, ticks=False, labelFontSize=13)),
            y=alt.Y("Period:N", sort=cfg.AVAILABILITY_PERIODS, title=None, scale=alt.Scale(paddingInner=0.08),
                    axis=alt.Axis(domain=False, ticks=False, labelFontSize=13, labelLimit=160)),
            tooltip=["Day", "Period", alt.Tooltip("Available:Q", title="Available"),
                     alt.Tooltip("Names:N", title="Who")],
        )
        heat = alt.layer(
            base.mark_rect(cornerRadius=8).encode(
                color=alt.Color("State:N", title=None, scale=alt.Scale(domain=[_MEETS, _SHORT],
                                                                       range=[_CRIMSON, _PALE_CRIMSON]),
                                legend=alt.Legend(orient="top", direction="horizontal"))),
            base.mark_text(fontSize=22, fontWeight="bold", dy=-7).encode(
                text="Available:Q",
                color=alt.condition(alt.datum.Short > 0, alt.value(_CRIMSON), alt.value("white"))),
            base.mark_text(fontSize=11, dy=15, color=_CRIMSON).encode(text="Label:N"),
        ).properties(height=320).configure_view(stroke=None)
        st.altair_chart(heat, use_container_width=True)
        st.caption(f"People available in each slot; pale cells are short of the target ({av_target}). "
                   "Hover a slot to see who.")
        with st.expander("Who's available in each slot", icon=":material/groups:"):
            who_tbl = cov.assign(Names=[", ".join(w) for w in cov["Who"]]).pivot(
                index="Period", columns="Day", values="Names").reindex(index=cfg.AVAILABILITY_PERIODS,
                                                                       columns=days)
            st.dataframe(who_tbl, use_container_width=True)

        c1, c2 = st.columns(2)
        with c1:
            st.altair_chart(_availability_bars(
                wavail.by_day(resp, cov), "Day", days, av_target, "By day",
                "Staff available at some point that day, and in its weakest slot"), use_container_width=True)
        with c2:
            st.altair_chart(_availability_bars(
                wavail.by_period(resp, cov), "Period", cfg.AVAILABILITY_PERIODS, av_target, "By time of day",
                "Staff available in that period on some day, and on its weakest day"), use_container_width=True)
        st.caption(f"Pale bar: people available at some point · crimson bar: the weakest slot, marked short when "
                   f"it's under the dashed line (the target, {av_target} per slot).")

    _section("Staff availability", f"Each person's available slots by day and time, {av_session}.")
    if not resp.empty:
        look = st.text_input("Search staff", placeholder="Type part of a name", key="av_find",
                             label_visibility="collapsed")
        pills = resp[resp["Staff"].str.contains(look.strip(), case=False, regex=False)] if look.strip() else resp
        if pills.empty:
            st.info("Nobody matches — clear the search.")
        else:
            with st.container(height=560 if len(pills) > 15 else "content", border=len(pills) > 15):
                st.altair_chart(_availability_pills(pills), use_container_width=False)
    with st.expander("Enter one person's availability", icon=":material/edit_calendar:", expanded=resp.empty):
        who = st.selectbox("Name", sorted(n for n in staff_names if n in in_view), index=None,
                           placeholder="Pick a person", key="av_who")
        if who:
            rid, _ = wavail.entry(avail_df, who, av_session, set(), block=av_block)
            # a block with nothing of its own starts from the session's answers
            start = rid or (wavail.entry(avail_df, who, av_session, set())[0] if av_block != wavail.ALL else None)
            cur = avail_df.set_index("ID").loc[start] if start else None
            k = f"{who}_{av_session}_{av_block}_{st.session_state['wl_ver']}"
            with st.form(f"av_form_{k}", border=False):
                email = st.text_input("Email", value="" if cur is None else cur["Email"],
                                      placeholder="name@westernsydney.edu.au")
                st.caption(f"Tick every day and time period {who} is available to teach in {av_when}.")
                widths = [1.2] + [1] * len(cfg.AVAILABILITY_PERIODS)
                hdr = st.columns(widths)
                hdr[0].markdown("**Day**")
                for i, p in enumerate(cfg.AVAILABILITY_PERIODS):
                    hdr[i + 1].markdown(f"**{p}**")
                picked = set()
                for d, day in cfg.AVAILABILITY_DAYS.items():
                    row = st.columns(widths, vertical_alignment="center")
                    row[0].write(day)
                    for i, p in enumerate(cfg.AVAILABILITY_PERIODS):
                        s_ = wavail.slot(d, p)
                        if row[i + 1].checkbox(s_, value=cur is not None and wavail.ticked(cur[s_]),
                                               label_visibility="collapsed"):
                            picked.add(s_)
                had = [] if cur is None else wavail.campus_list(cur["Campuses"])
                prof_c = staff_df.loc[staff_df["Staff"] == who, "Campuses"]
                prof_c = wavail.campus_list(prof_c.iloc[0]) if len(prof_c) else []
                camps = st.multiselect(
                    "Campuses this session", list(dict.fromkeys(campuses + had)), default=had,
                    placeholder=("Their profile's: " + ", ".join(prof_c)) if prof_c else "Any campus",
                    help="Leave empty to use the campuses on their profile (Staff or People tab), or any campus "
                    "if it names none. Pick some only if this session is different.")
                notes = st.text_input("Notes", value="" if cur is None else cur["Notes"],
                                      placeholder="e.g. not Week 3; prefers online")
                done = st.form_submit_button("Replace their availability" if rid
                                             else "Add their availability", type="primary")
            if done:
                rid, values = wavail.entry(avail_df, who, av_session, picked, email.strip(), notes.strip(),
                                           block=av_block, campuses=camps)
                if rid:
                    _update_rows(AVAILABILITY, {rid: values})
                else:
                    _add_rows(AVAILABILITY, [{"ID": wstore.new_id(), **values}])
                _bump()
                st.toast(f"{who}: {len(picked)} slot(s) for {av_when} — press Save to keep them.")
                st.rerun()

    vis = avail_df[avail_df["Session"].isin([av_session, ""])]
    vis = vis[vis["Staff"].isin(in_view) | (vis["Staff"] == "")].sort_values("Staff")
    with st.expander("Edit availability in a grid", icon=":material/grid_on:", expanded=resp.empty):
        st.caption("One row per person for the session above (Block All), plus a row for any block that "
                   "differs. Campuses: separate with ; and leave blank for any. Hover a column for its time.")
        edit_table(
            AVAILABILITY, vis,
            column_config={
                "Staff": st.column_config.SelectboxColumn("✏️ Staff", options=staff_names, required=True, pinned=True),
                "Email": st.column_config.TextColumn("✏️ Email", width="small"),
                "Session": st.column_config.SelectboxColumn("✏️ Session", options=year_sessions, required=True,
                                                            width="small"),
                "Block": st.column_config.SelectboxColumn("✏️ Block", options=cfg.AVAILABILITY_BLOCKS,
                                                          width="small"),
                "Campuses": st.column_config.TextColumn("✏️ Campuses", width="small"),
                **{wavail.slot(d, p): st.column_config.CheckboxColumn(
                    f"{d} {_period_start(p)}", width=92, help=f"{day} {p}")
                   for d, day in cfg.AVAILABILITY_DAYS.items() for p in cfg.AVAILABILITY_PERIODS},
                "Notes": st.column_config.TextColumn("✏️ Notes", width="medium"),
            },
            order=AVAILABILITY.columns,
            defaults={"Session": av_session, "Block": av_block},
            key="ed_avail",
        )


# ---------------------------------------------------------------- timetable
with tab_tt:
    yb = wtt.year_blocks(yy)
    by_lb = {b["Label"]: b for b in yb}
    tt_lb = focus_lb
    c1, c2 = st.columns([3, 1], vertical_alignment="bottom")
    tt_view = c1.segmented_control(
        "Timetable view", ["By subject", "Week grid"], default="By subject", key="tt_view",
        label_visibility="collapsed",
        help="By subject: pick a subject, then add its classes and assign teachers. Week grid: every class by "
        "day and time.",
    ) or "By subject"
    tt_camp = c2.selectbox("Campus", ["All campuses"] + campuses, key="tt_campus")
    if p_kind != "block":
        st.caption(f"The Timetable shows one block at a time — {tt_lb} here. Pick a block under **Showing** "
                   "at the top to see another.")
    tt_campus = None if tt_camp == "All campuses" else tt_camp

    with st.expander("Load the College's class list", icon=":material/upload_file:"):
        st.caption(
            "The workbook timetabling sends before each session (e.g. *Subject List - Autumn Blocks - 2027*): a tab "
            "per program, a row per class meeting. Each meeting becomes a class in its block, with its campus, "
            "program, day and time period (a 9:00 lab goes in 8-11am; its real times are in Notes, with the room "
            "and class size). A group's meetings (01-P1, P2, P3) have one teacher, assigned together. Hours: each "
            "meeting's length × its teaching weeks, so three 3-hour meetings over 4, 4 and 3 weeks count 33 h. "
            "Load a newer list the same way: its classes are updated and keep their teachers.")
        up_cl = st.file_uploader("Class list (.xlsx)", type=["xlsx"], key="tt_cl_file")
        if up_cl is not None:
            if st.session_state.get("tt_cl_key") != up_cl.file_id:       # read once per file, not every rerun
                try:
                    st.session_state["tt_cl_parsed"] = wcl.parse(up_cl, subj_labels, set(staff_names))
                except Exception as e:  # noqa: BLE001 - any unreadable file
                    st.session_state["tt_cl_parsed"] = None
                    st.error(f"Couldn't read that file: {e}")
                st.session_state["tt_cl_key"] = up_cl.file_id
            cl_up = st.session_state.get("tt_cl_parsed")
            if cl_up is not None and cl_up.meetings.empty:
                st.warning("No classes found: the tabs need a header row with *subject code*, *Session*, "
                           "*activity code*, *campus*, *day of week* and *start time*.")
            elif cl_up is not None:
                cl_new, cl_upd, cl_gone = wcl.changes(cl_up, class_df)
                summ_cl = wcl.summary(cl_up)
                lb_of = {(s2, b2): lb_ for s2, b2, lb_ in cfg.GRID_BLOCKS}       # ("AUT", "1") → "AB1"
                st.dataframe(summ_cl.assign(Block=[
                    cfg.BLOCK_NAMES.get(lb_of.get((s_.split()[-1], b_), ""), f"Block {b_}")
                    for s_, b_ in zip(summ_cl["Session"], summ_cl["Block"])]),
                    hide_index=True, use_container_width=True,
                    column_config={"Groups": st.column_config.NumberColumn(help="Teaching groups: one teacher each"),
                                   "Meetings": st.column_config.NumberColumn(help="Classes a week, one per row"),
                                   "Hours": st.column_config.NumberColumn("Hours", help="DI hours over the block")})
                st.caption("Programs: " + ", ".join(f"{c_} {n_}" for c_, n_ in sorted(cl_up.programs.items())))
                if cl_up.unknown_programs:
                    st.warning("Programs the app doesn't know (their classes have no program): "
                               + ", ".join(cl_up.unknown_programs))
                if cl_up.unknown_campuses:
                    st.warning("Campuses the app doesn't know (kept as written): " + ", ".join(cl_up.unknown_campuses))
                new_codes = sorted(c_ for c_ in cl_up.subjects if c_ not in subj_labels)
                new_subj = [{"ID": wstore.new_id(), "Code": c_, "Subject": cl_up.subjects[c_],
                             "Programs": "; ".join(sorted(set(cl_up.meetings.loc[
                                 cl_up.meetings["Subject"].str.startswith(c_), "Discipline"]) - {""})),
                             "Type": "Core", "Active": "TRUE", "Notes": "From the class list"} for c_ in new_codes]
                if new_subj:
                    st.caption("New subjects, added to the Subjects tab: "
                               + ", ".join(f"{r_['Code']} {r_['Subject']}" for r_ in new_subj))
                if cl_up.skipped:
                    with st.expander(f"{len(cl_up.skipped)} row(s) not read"):
                        st.write("\n".join(f"- {x}" for x in cl_up.skipped[:200]))
                st.markdown(f"**{len(cl_new)} new** · {len(cl_upd)} to update · {len(cl_gone)} no longer in the list")
                drop_gone = len(cl_gone) and st.checkbox(
                    f"Also remove the {len(cl_gone)} class(es) from an earlier list that this one doesn't have",
                    key="tt_cl_gone", help=", ".join(sorted(set(cl_gone["Subject"])))[:500])
                if st.button(f"Load {len(cl_new) + len(cl_upd) + (len(cl_gone) if drop_gone else 0)} class(es)",
                             icon=":material/upload:", type="primary",
                             disabled=not (cl_new or cl_upd or drop_gone or new_subj)):
                    _add_rows(CLASSES, [{"ID": wstore.new_id(), **m_} for m_ in cl_new])
                    _update_rows(CLASSES, cl_upd)
                    if drop_gone:
                        _remove_rows(CLASSES, set(cl_gone["ID"]))
                    _add_rows(SUBJECTS, new_subj)
                    _bump()
                    st.session_state.pop("tt_cl_key", None)
                    st.toast(f"{len(cl_new)} added, {len(cl_upd)} updated — press Save to keep them.")
                    st.rerun()
    tb = by_lb[tt_lb]
    tt_session, tt_block = tb["Session"], tb["Block"]

    people_names = sorted(n for n in staff_names if n in in_view)

    def _free_text(free, listed):
        return f" · {free} free" + (f" ({listed} on the subject list)" if free and listed != free else "")

    tt_resp, _ = wavail.responses(avail_df, tt_session, staff=in_view, block=tt_block)
    tt_resp = wavail.with_profile_campuses(tt_resp, staff_df)
    blk_classes = wtt.in_block(class_df, tt_session, tt_block)
    prog_cls = blk_classes if not disc_filter else blk_classes[wtt.in_programs(blk_classes, disc_filter, prog_codes)]
    shown_cls = prog_cls if tt_campus is None else prog_cls[prog_cls["Campus"] == tt_campus]
    n_open = int((~wtt.assigned(shown_cls)).sum())

    for x in wtt.clashes(blk_classes):
        st.warning(f"Double-booked: {x}.", icon=":material/event_busy:")
    if tt_view == "By subject" and not bar_subject:
        _section(f"Subjects · {tb['Name']}",
                 "Pick a subject (here, or under Subject at the top) to add its classes and assign teachers.")
        if not prog_labels:
            st.info("No subjects yet. Add them on the **Subjects** tab.", icon=":material/menu_book:")
        else:
            at_camp = blk_classes if tt_campus is None else blk_classes[blk_classes["Campus"] == tt_campus]
            lst = []
            for c_, lb_ in prog_labels.items():
                sc_ = wtt.of_subject(at_camp, c_)
                lst.append({"Code": c_, "Subject": lb_, "Classes": len(sc_),
                            "Need a teacher": int((~wtt.assigned(sc_)).sum()),
                            "Campuses": ", ".join(sorted({x for x in sc_["Campus"] if x}))})
            lst = pd.DataFrame(lst).sort_values(["Need a teacher", "Classes", "Code"],
                                                ascending=[False, False, True]).reset_index(drop=True)
            lk = f"tt_list_{st.session_state.get('tt_list_k', 0)}"

            def _pick_subject(key=lk, frame=lst):
                rows = st.session_state[key]["selection"]["rows"]
                if rows:
                    st.session_state["wl_subject"] = frame.iloc[rows[0]]["Code"]
                    st.session_state["tt_list_k"] = st.session_state.get("tt_list_k", 0) + 1

            st.dataframe(
                lst.drop(columns="Code"), hide_index=True, use_container_width=True, key=lk,
                on_select=_pick_subject, selection_mode="single-row",
                column_config={"Subject": st.column_config.TextColumn("Subject", width="large"),
                               "Need a teacher": st.column_config.NumberColumn("Need a teacher")},
            )
            st.caption("Click a subject to open it." + (f" Counts are for {tt_campus}." if tt_campus else ""))

    elif tt_view == "By subject":
        code = bar_subject
        label_ = subj_labels.get(code, code)
        quals = wsub.statuses(pool_df, class_df, alloc_df, code)
        sc_all = wtt.of_subject(blk_classes, code)
        sc = sc_all if tt_campus is None else sc_all[sc_all["Campus"] == tt_campus]
        n_open_s = int((~wtt.assigned(sc)).sum())
        _section(
            f"{label_} · {tb['Name']}",
            f"{len(sc)} class(es), {n_open_s} needing a teacher" + (f", at {tt_campus}." if tt_campus else ".")
            + " Add its classes, then assign a teacher to each.",
            help="Teachers are listed free and able to teach this subject first: available then (Availability), "
            "at the class's campus (their profile, or that session's availability), not already teaching in that "
            "slot, and Approved / Interested / Taught before for this subject. Pick another subject under "
            "**Subject** at the top.",
        )
        s_cas = st.toggle("Sessionals only", key="tt_s_cas",
                          help="List only Teacher (Casual) staff as teachers.")
        resp_all = wavail.with_profile_campuses(wavail.responses(avail_df, tt_session, block=tt_block)[0], staff_df)
        active = set(staff_df.loc[staff_df["Active"].str.upper() != "FALSE", "Staff"])
        # anyone who said they're available this block is offered, whatever the filters at the top
        has_avail = set(resp_all.loc[resp_all["Slots"] > 0, "Staff"])
        cands = sorted(n for n in staff_names if n in active and (n in in_view or n in quals or n in has_avail)
                       and (not s_cas or n in casuals))
        else_av = wavail.elsewhere(avail_df, tt_session, tt_block)
        camp_of = dict(zip(resp_all["Staff"], resp_all["Campuses"]))

        def _why(n, status):
            """A person's status in words, saying where their availability is when it isn't for here."""
            if status == wtt.UNKNOWN and n in else_av:
                w = else_av[n]
                return f"availability only for {', '.join(w[:2])}" + (f" and {len(w) - 2} more" if len(w) > 2 else "")
            if status == wtt.OTHER_CAMPUS and wavail.campus_list(camp_of.get(n, "")):
                return "available at " + ", ".join(wavail.campus_list(camp_of[n]))
            return status
        s_hrs, s_lim = _block_limits(tt_lb)
        s_rank = {x: i for i, x in enumerate(wtt.STATUSES)}

        def _people_for(day, per, campus):
            ppl = wtt.slot_people(blk_classes, resp_all, cands, day, per, campus)
            ppl["This subject"] = [quals.get(n, "") for n in ppl["Staff"]]
            ppl["This block"] = [_fmt_load(s_hrs.get(n, 0.0), s_lim.get(n)) for n in ppl["Staff"]]
            ppl["Availability"] = [_why(n, x) for n, x in zip(ppl["Staff"], ppl["Status"])]
            return ppl.assign(_a=ppl["Status"].map(s_rank),
                              _q=ppl["This subject"].map(lambda q: wsub.RANK.get(q, 9))).sort_values(
                ["_a", "_q", "Staff"]).drop(columns=["_a", "_q"]).reset_index(drop=True)

        def _who(ppl):
            st_of, q_of = dict(zip(ppl["Staff"], ppl["Status"])), dict(zip(ppl["Staff"], ppl["This subject"]))
            return lambda n: n + "".join(f" · {x[0].lower() + x[1:]}" for x in (
                q_of.get(n), None if st_of.get(n) == wtt.AVAILABLE else _why(n, st_of.get(n))) if x) \
                if n else "Needs a teacher"

        s_dd = {d: i for i, d in enumerate(cfg.AVAILABILITY_DAYS)}
        s_pp = {x: i for i, x in enumerate(cfg.AVAILABILITY_PERIODS)}
        cl = sc.assign(_d=sc["Day"].map(s_dd), _t=sc["Time"].map(s_pp)).sort_values(["_d", "_t", "Campus"])

        # parallel classes (same day, time and campus) are numbered: class 1, class 2, …
        grp = cl.groupby(["Day", "Time", "Campus"])["ID"]
        par_no = dict(zip(cl["ID"], grp.cumcount() + 1))
        par_n = dict(zip(cl["ID"], grp.transform("size")))
        # classes from the College's class list come in groups (WK 01 meets Mon, Tue and Thu): one teacher
        # each, so a group is picked and assigned as one; a class added here is a group of its own
        cl_g = [wcl.group_of(r_) if str(r_).strip() else i_ for r_, i_ in zip(cl["Ref"], cl["ID"])]
        g_ids = {}
        for i_, g_ in zip(cl["ID"], cl_g):
            g_ids.setdefault(g_, []).append(i_)
        g_of = dict(zip(cl["ID"], cl_g))
        cl_by_id = cl.set_index("ID")

        def _group_name(cid):
            """ "WK 01" for a class list group, "" otherwise."""
            m_ = re.search(r" ([A-Z]{2}) (\d+)-P\d+$", str(cl_by_id.at[cid, "Ref"]))
            return f"{m_.group(1)} {m_.group(2)}" if m_ else ""

        def _cls_text(cid):
            ids_ = g_ids[g_of[cid]]
            rs_ = cl_by_id.loc[ids_]
            day_ = lambda d: cfg.AVAILABILITY_DAYS.get(d, d)[:3]
            if rs_["Time"].nunique() == 1:
                when = ", ".join(day_(d) for d in rs_["Day"]) + f" {rs_['Time'].iloc[0]}"
            else:
                when = ", ".join(f"{day_(d)} {t}" for d, t in zip(rs_["Day"], rs_["Time"]))
            who_ = sorted({x for x in rs_["Staff"] if str(x).strip()})
            unset = (rs_["Staff"].str.strip() == "").sum()
            teacher = (" & ".join(who_) + (f" ({unset} need a teacher)" if unset else "")) if who_ \
                else "needs a teacher"
            gname = _group_name(cid)
            return (f"{when} · {rs_['Campus'].iloc[0] or 'no campus'}"
                    + (f" · {gname}" if gname else f" · class {par_no[cid]}" if par_n[cid] > 1 else "")
                    + f" · {teacher}")

        def _people_for_group(cid):
            """_people_for over every meeting of the class's group: free only if free at them all
            (otherwise their first problem), and everything they already teach then."""
            rs_ = cl_by_id.loc[g_ids[g_of[cid]]]
            per = [_people_for(d, t, c or None) for d, t, c in zip(rs_["Day"], rs_["Time"], rs_["Campus"])]
            if len(per) == 1:
                return per[0]
            status, busy = {}, {}
            for p_ in per:
                for n_, s_, t_ in zip(p_["Staff"], p_["Status"], p_["Teaching"]):
                    if status.get(n_, wtt.AVAILABLE) == wtt.AVAILABLE:
                        status[n_] = s_
                    if t_:
                        busy.setdefault(n_, []).append(t_)
            out = per[0].assign(Status=lambda x: x["Staff"].map(status),
                                Teaching=lambda x: x["Staff"].map(lambda n_: "; ".join(busy.get(n_, []))))
            out["Availability"] = [_why(n_, x_) for n_, x_ in zip(out["Staff"], out["Status"])]
            return out.assign(_a=out["Status"].map(s_rank),
                              _q=out["This subject"].map(lambda q: wsub.RANK.get(q, 9))).sort_values(
                ["_a", "_q", "Staff"]).drop(columns=["_a", "_q"]).reset_index(drop=True)

        left, right = st.columns([1, 1], gap="large")
        with left:
            st.markdown("**1 · Add a class**")
            n1, n2 = st.columns(2)
            if tt_campus:
                camp_new = tt_campus
                n1.text_input("Campus", tt_campus, disabled=True, key=f"tt_s_campro_{code}")
            else:
                camp_new = n1.selectbox("Campus", campuses, index=None, placeholder="Pick a campus",
                                        key=f"tt_s_camp_{code}")
            free_ct = wtt.free_for_subject(blk_classes, resp_all, cands, quals, camp_new) if camp_new else {}
            slot_keys = [f"{d}|{x}" for d in wtt.DAYS for x in wtt.PERIODS]
            fk = st.session_state.get("tt_s_fk", 0)     # bumped after adding, to clear the form
            n_each = n2.number_input(
                "Classes at each time", min_value=1, max_value=10, value=1, step=1, key=f"tt_s_n_{code}_{tt_lb}_{fk}",
                help="More than one when the subject runs parallel classes at the same campus and time, e.g. two "
                "tutorial groups. Each is its own class with its own teacher.")
            sls = st.multiselect(
                "Days and times", slot_keys, placeholder="Pick one or more",
                key=f"tt_s_slot_{code}_{tt_lb}_{fk}",
                format_func=lambda k: f"{cfg.AVAILABILITY_DAYS[k.split('|')[0]]} {k.split('|')[1]}" + (
                    _free_text(*free_ct[tuple(k.split('|'))]) if camp_new else ""),
                help="A class is added at each time picked. With a campus picked, each time says how many people "
                "are free then (available on the Availability tab, at that campus, not already teaching), and how "
                "many of them are on the subject's list (Approved / Interested / Taught before).",
            )
            n3, n4 = st.columns(2)
            # who's free at the times picked: one time → their status then; several → free at how many
            sl_pairs = [tuple(k.split("|")) for k in sls]
            if camp_new and sl_pairs:
                per_slot = [_people_for(d_, p_, camp_new) for d_, p_ in sl_pairs]
                if len(per_slot) == 1:
                    ppl_new, who_new = per_slot[0], _who(per_slot[0])
                else:
                    n_free = {n: sum(int(dict(zip(x["Staff"], x["Status"])).get(n) == wtt.AVAILABLE)
                                     for x in per_slot) for n in cands}
                    ppl_new = per_slot[0].assign(_f=lambda x: x["Staff"].map(n_free)).assign(
                        _q=lambda x: x["This subject"].map(lambda q: wsub.RANK.get(q, 9))).sort_values(
                        ["_f", "_q", "Staff"], ascending=[False, True, True])
                    q_new = dict(zip(ppl_new["Staff"], ppl_new["This subject"]))
                    who_new = (lambda n: n + "".join(f" · {x}" for x in (
                        (q_new.get(n) or "").lower(), f"free {n_free.get(n, 0)} of {len(sl_pairs)}") if x)
                               if n else "Needs a teacher")
                busy_at = {(d_, p_): set(x.loc[x["Status"] == wtt.TEACHING, "Staff"])
                           for (d_, p_), x in zip(sl_pairs, per_slot)}
            else:
                ppl_new, who_new, busy_at = None, (lambda n: n or "Needs a teacher"), {}
            t_new = n3.selectbox(
                "Teacher (optional)", [""] + ([] if ppl_new is None else list(ppl_new["Staff"])),
                format_func=who_new, key=f"tt_s_tnew_{code}_{tt_lb}_{'+'.join(sls)}_{camp_new}_{fk}",
                help="Free people who can teach it come first. They take one class at each time picked (not where "
                "they're already teaching); leave it as Needs a teacher to staff them later.",
            )
            s_progs = [x for x in wsub.programs_of(subj_df.loc[subj_df["Code"].map(wsub.norm_code) == code,
                                                                "Programs"].iloc[0]) if x != wsub.ALL_PROGRAMS] \
                if code in set(subj_df["Code"].map(wsub.norm_code)) else []
            prog_new = (disc_filter[0] if len(disc_filter) == 1 else s_progs[0] if s_progs else None)
            pr_new = n4.selectbox("Program", disciplines, key=f"tt_s_prog_{code}",
                                  index=disciplines.index(prog_new) if prog_new in disciplines else None,
                                  placeholder="Pick a program")
            n_add = len(sls) * int(n_each)
            if st.button("Add class" if n_add <= 1 else f"Add {n_add} classes", icon=":material/add:",
                         type="primary", disabled=not (camp_new and sls), key=f"tt_s_add_{code}_{tt_lb}"):
                rows_new, skipped = [], []
                for d_new, p_new in sl_pairs:
                    for k_ in range(int(n_each)):
                        who_ = t_new if k_ == 0 and t_new and t_new not in busy_at.get((d_new, p_new), set()) else ""
                        if k_ == 0 and t_new and not who_:
                            skipped.append(f"{cfg.AVAILABILITY_DAYS[d_new]} {p_new}")
                        rows_new.append({"ID": wstore.new_id(), "Staff": who_, "Session": tt_session,
                                         "Block": tt_block, "Day": d_new, "Time": p_new, "Campus": camp_new,
                                         "Discipline": pr_new or "", "Subject": label_, "DI hrs/wk": "",
                                         "Notes": ""})
                _add_rows(CLASSES, rows_new)
                st.session_state["tt_s_fk"] = fk + 1
                st.toast(f"{len(rows_new)} class(es) added — press Save to keep them."
                         + (f" {t_new} is already teaching at {', '.join(skipped)}, so that one needs a teacher."
                            if skipped else ""))
                st.rerun()

        with right:
            st.markdown("**2 · Assign a teacher**")
            if cl.empty:
                st.caption("Add a class first.")
            else:
                ids = [v_[0] for v_ in g_ids.values()]          # one per group
                want = st.session_state.pop("tt_pick", None)
                want = g_ids[g_of[want]][0] if want in g_of else want
                unassigned = set(cl.loc[~wtt.assigned(cl), "ID"])
                open_ids = [i_ for i_ in ids if unassigned & set(g_ids[g_of[i_]])]
                k_cls = f"tt_s_cls_{code}_{tt_lb}_{tt_camp}"
                if want in ids:
                    st.session_state[k_cls] = want
                elif st.session_state.get(k_cls) not in ids:
                    st.session_state[k_cls] = open_ids[0] if open_ids else ids[0]
                cid = st.selectbox("Class", ids, format_func=_cls_text, key=k_cls)
                grp_ids = g_ids[g_of[cid]]
                r_c = cl_by_id.loc[cid]
                cur_t = {x for x in cl_by_id.loc[grp_ids, "Staff"] if str(x).strip()}
                ppl = _people_for_group(cid)
                ppl = ppl[~ppl["Staff"].isin(cur_t)]          # not the one already teaching it
                if len(grp_ids) > 1:
                    st.caption(f"A group of {len(grp_ids)} meetings a week, one teacher for them all — free means "
                               "free at every one of them.")
                t_pick = st.selectbox(
                    "Teacher", list(ppl["Staff"]), format_func=_who(ppl), key=f"tt_s_t_{cid}",
                    index=0 if len(ppl) and ppl.iloc[0]["Status"] == wtt.AVAILABLE else None,
                    placeholder="Pick a teacher",
                )
                a1, a2 = st.columns(2)
                if a1.button("Assign", icon=":material/person_add:", type="primary", disabled=not t_pick,
                             use_container_width=True, key=f"tt_s_assign_{cid}"):
                    _update_rows(CLASSES, {i_: {"Staff": t_pick} for i_ in grp_ids})
                    _bump()
                    st.toast(f"{t_pick} assigned" + (f" to all {len(grp_ids)} meetings" if len(grp_ids) > 1 else "")
                             + " — press Save to keep it.")
                    st.rerun()
                if cur_t and a2.button("Clear teacher", icon=":material/person_remove:",
                                       use_container_width=True, key=f"tt_s_clear_{cid}"):
                    _update_rows(CLASSES, {i_: {"Staff": ""} for i_ in grp_ids})
                    _bump()
                    st.rerun()
                with st.expander(f"Who can teach it then · {int((ppl['Status'] == wtt.AVAILABLE).sum())} free",
                                 icon=":material/group:"):
                    st.dataframe(
                        ppl[["Staff", "Availability", "This subject", "This block", "Teaching"]], hide_index=True,
                        use_container_width=True, height=min(38 + 35 * max(len(ppl), 1), 360),
                        column_config={"Staff": st.column_config.TextColumn("Name"),
                                       "Teaching": st.column_config.TextColumn("Already teaching then")},
                    )

        st.markdown("**Its classes**" + (f" at {tt_campus}" if tt_campus else ""))
        if cl.empty:
            st.caption("None yet.")
        else:
            show_cl = pd.DataFrame({
                "Day": cl["Day"].map(lambda d: cfg.AVAILABILITY_DAYS.get(d, d)), "Time": cl["Time"],
                "Campus": cl["Campus"], "Teacher": cl["Staff"].where(cl["Staff"].str.strip() != "", "Needs a teacher"),
                "Program": cl["Discipline"]})
            if cl["Ref"].str.strip().any():
                show_cl.insert(3, "Group", [_group_name(i_) for i_ in cl["ID"]])
                show_cl["Notes"] = cl["Notes"].values
            st.dataframe(
                show_cl.style.apply(lambda col: ["color: #990033; font-weight: 600" if v == "Needs a teacher" else ""
                                                 for v in col], subset=["Teacher"]),
                hide_index=True, use_container_width=True)
            with st.expander("Change or remove its classes", icon=":material/edit:"):
                edit_table(CLASSES, cl.drop(columns=["_d", "_t"]), CLASS_COLUMNS,
                           ["Staff", "Day", "Time", "Campus", "Discipline", "DI hrs/wk", "Notes"],
                           {"Session": tt_session, "Block": tt_block, "Subject": label_, "Campus": tt_campus or ""},
                           key=f"ed_tt_s_{code}_{tt_lb}_{tt_camp}")

    else:
        _section(
            f"{tb['Name']} · {tt_session}",
            f"{len(shown_cls)} " + (", ".join(disc_filter) + " " if disc_filter else "") + f"class(es), {n_open} "
            "needing a teacher, " + (f"at {tt_campus}." if tt_campus else "across all campuses."),
            help="Each cell is a day and time slot: how many classes run in it, how many still need a teacher, and "
            "how many people are free to teach in it — available then (Availability tab), at this campus, and not "
            f"already teaching in that slot. A class is one slot a week ({cfg.CLASS_HOURS:g} DI hrs/wk for the "
            "block) unless its row says otherwise; assigned classes count in everyone's workload. "
            "**Click a slot to see its classes and who can teach them.**",
        )
        if not people_names:
            st.info("Nobody matches the filters at the top.")
        else:
            sg = wtt.slot_grid(blk_classes, tt_resp, people_names, tt_campus, shown=prog_cls)

            def _slot_text(r) -> str:
                if not r["Classes"]:
                    return f"{r['Free']} free" if r["Free"] else "—"
                t = f"{r['Classes']} class" + ("es" if r["Classes"] > 1 else "")
                if r["Unassigned"]:
                    t += f" · {r['Unassigned']} open"
                return t + f" · {r['Free']} free"

            days = list(cfg.AVAILABILITY_DAYS)
            tt_view = pd.DataFrame(
                [{"Time": p, **{cfg.AVAILABILITY_DAYS[d]: _slot_text(sg[(sg["Day"] == d) & (sg["Period"] == p)].iloc[0])
                                for d in days}} for p in cfg.AVAILABILITY_PERIODS])

            def _tt_css(df: pd.DataFrame) -> pd.DataFrame:
                css = pd.DataFrame("", index=df.index, columns=df.columns)
                for i, p in enumerate(cfg.AVAILABILITY_PERIODS):
                    for d in days:
                        r = sg[(sg["Day"] == d) & (sg["Period"] == p)].iloc[0]
                        if r["Unassigned"]:
                            css.loc[i, cfg.AVAILABILITY_DAYS[d]] = "background-color: rgba(153, 0, 51, 0.16); font-weight: 600"
                        elif r["Classes"]:
                            css.loc[i, cfg.AVAILABILITY_DAYS[d]] = "background-color: rgba(84, 162, 75, 0.18)"
                return css

            ev = st.dataframe(
                tt_view.style.apply(_tt_css, axis=None), hide_index=True, use_container_width=True,
                column_config={"Time": st.column_config.TextColumn("Time", pinned=True, width=120)},
                on_select="rerun", selection_mode="single-cell",
                key=f"tt_grid_{st.session_state.get('tt_grid_k', 0)}",
            )
            _legend(("", [("Needs a teacher (open)", "rgba(153, 0, 51, 0.45)"),
                          ("All classes staffed", "rgba(84, 162, 75, 0.6)")]))
            cells = ev.selection.cells if ev else []
            if cells and cells[0][1] != "Time":
                row_, col_ = cells[0]
                day_key = next(d for d, name in cfg.AVAILABILITY_DAYS.items() if name == col_)
                st.session_state["tt_slot"] = (day_key, cfg.AVAILABILITY_PERIODS[row_])
            slot_pick = st.session_state.get("tt_slot")

            if not slot_pick:
                st.caption("Click a slot to see its classes and who can teach them. *Free* = available then, at "
                           "this campus, and not already teaching in that slot.")
            else:
                day_, per_ = slot_pick
                hrs, lim = _block_limits(tt_lb)
                people = wtt.slot_people(blk_classes, tt_resp, people_names, day_, per_, tt_campus)
                people["This block"] = [_fmt_load(hrs.get(n, 0.0), lim.get(n)) for n in people["Staff"]]
                slot_cls = wtt.in_slot(shown_cls, day_, per_)
                with st.container(border=True):
                    h1, h2 = st.columns([5, 1], vertical_alignment="center")
                    h1.markdown(f"#### {cfg.AVAILABILITY_DAYS[day_]} {per_} · {tb['Name']}"
                                + (f" · {tt_campus}" if tt_campus else ""))
                    if h2.button("Close", icon=":material/close:", use_container_width=True, key="tt_close"):
                        st.session_state.pop("tt_slot", None)
                        st.session_state["tt_grid_k"] = st.session_state.get("tt_grid_k", 0) + 1
                        st.rerun()

                    # who can teach the subject: open classes' subjects first
                    in_slot_codes = list(dict.fromkeys(
                        wsub.code_of(x) for x in pd.concat([slot_cls[~wtt.assigned(slot_cls)], slot_cls])["Subject"]
                        if wsub.code_of(x)))
                    q_opts = in_slot_codes + [c for c in prog_labels if c not in in_slot_codes]
                    q1, q2 = st.columns([3, 1], vertical_alignment="bottom")
                    q_code = q1.selectbox(
                        "Who can teach", q_opts, format_func=_subject_text,
                        index=(q_opts.index(bar_subject) if bar_subject in q_opts else 0 if in_slot_codes else None),
                        placeholder="Pick a subject to see who can teach it",
                        key=f"tt_q_{tt_lb}_{day_}_{per_}_{bar_subject}",
                        help="Approved / Interested come from the Subjects tab; Taught before from any timetable or "
                        "teaching line for the subject.")
                    only_cas = q2.toggle("Sessionals only", key="tt_cas")
                    quals = wsub.statuses(pool_df, class_df, alloc_df, q_code) if q_code else {}
                    people["Can teach it"] = [quals.get(n, "") for n in people["Staff"]]
                    if only_cas:
                        people = people[people["Staff"].isin(casuals)]
                    rank = {s: i for i, s in enumerate(wtt.STATUSES)}
                    people = people.assign(
                        _a=people["Status"].map(rank), _q=people["Can teach it"].map(lambda q: wsub.RANK.get(q, 9))
                    ).sort_values(["_a", "_q", "Staff"]).drop(columns=["_a", "_q"]).reset_index(drop=True)
                    free = list(people.loc[people["Status"] == wtt.AVAILABLE, "Staff"])

                    left, right = st.columns([1, 1], gap="large")
                    with left:
                        st.markdown("**Classes in this slot**")
                        if slot_cls.empty:
                            st.caption("No classes yet.")
                        # quick assign: an open class + someone free
                        open_cls = slot_cls[~wtt.assigned(slot_cls)]
                        if not open_cls.empty:
                            with st.form(f"tt_assign_{tt_lb}_{day_}_{per_}_{tt_camp}", border=False):
                                fa, fb = st.columns(2)
                                cls_id = fa.selectbox(
                                    "Class needing a teacher", list(open_cls["ID"]),
                                    format_func=lambda i: " · ".join(
                                        x for x in (open_cls.set_index("ID").at[i, "Subject"] or "(no subject)",
                                                    open_cls.set_index("ID").at[i, "Campus"]) if x))
                                order = free + [n for n in people["Staff"] if n not in free]
                                status_of = dict(zip(people["Staff"], people["Status"]))
                                can_of = dict(zip(people["Staff"], people["Can teach it"]))
                                teacher = fb.selectbox(
                                    "Teacher", order, index=0 if free else None, placeholder="Pick a teacher",
                                    format_func=lambda n: n + "".join(
                                        f" · {x.lower()}" for x in (can_of.get(n), None if status_of.get(n) ==
                                                                    wtt.AVAILABLE else status_of.get(n)) if x))
                                if st.form_submit_button("Assign", icon=":material/person_add:", type="primary") \
                                        and teacher:
                                    g_ = _group_ids(cls_id)
                                    _update_rows(CLASSES, {i_: {"Staff": teacher} for i_ in g_})
                                    _bump()
                                    st.toast(f"{teacher} assigned" + (f" to all {len(g_)} meetings of its group"
                                                                       if len(g_) > 1 else "")
                                             + " — press Save to keep it.")
                                    st.rerun()
                        with st.expander("Add a class to this slot", icon=":material/add:", expanded=slot_cls.empty):
                            with st.form(f"tt_add_{tt_lb}_{day_}_{per_}_{tt_camp}", border=False):
                                fa, fb = st.columns(2)
                                subj = fa.selectbox("Subject", list(prog_labels.values()), index=None,
                                                    placeholder="Pick or type a subject", accept_new_options=True,
                                                    help="The subjects of the Program picked at the top, and shared "
                                                    "ones." if disc_filter else None)
                                prog = fb.selectbox("Program", disciplines, placeholder="Pick a program",
                                                    index=disciplines.index(disc_filter[0])
                                                    if len(disc_filter) == 1 and disc_filter[0] in disciplines else None)
                                fc, fd = st.columns(2)
                                camp = tt_campus or fc.selectbox("Campus", campuses, index=None, placeholder="Pick a campus")
                                if tt_campus:
                                    fc.text_input("Campus", tt_campus, disabled=True)
                                t_new = fd.selectbox("Teacher (optional)", [""] + free + [n for n in people["Staff"]
                                                                                        if n not in free],
                                                     format_func=lambda n: n or "Needs a teacher")
                                if st.form_submit_button("Add class", icon=":material/add:", type="primary"):
                                    _add_rows(CLASSES, [{"ID": wstore.new_id(), "Staff": t_new, "Session": tt_session,
                                                         "Block": tt_block, "Day": day_, "Time": per_,
                                                         "Campus": camp or "", "Discipline": prog or "",
                                                         "Subject": (subj or "").strip(), "DI hrs/wk": "",
                                                         "Notes": ""}])
                                    st.toast("Class added — press Save to keep it.")
                                    st.rerun()
                        if not slot_cls.empty:
                            st.caption("Change or remove classes here:")
                            edit_table(CLASSES, slot_cls, CLASS_COLUMNS,
                                       ["Staff", "Subject", "Campus", "Discipline", "DI hrs/wk", "Notes"],
                                       {"Session": tt_session, "Block": tt_block, "Day": day_, "Time": per_,
                                        "Campus": tt_campus or ""},
                                       key=f"ed_tt_{tt_lb}_{day_}_{per_}_{tt_camp}")
                    with right:
                        n_q = sum(1 for n in free if people.set_index("Staff").at[n, "Can teach it"])
                        st.markdown(f"**Who can teach** · {len(free)} free" + (f" ({n_q} for this subject)"
                                                                               if q_code else ""))
                        st.dataframe(
                            people[["Staff", "Status", "Can teach it", "This block", "Teaching"]], hide_index=True,
                            use_container_width=True, height=min(38 + 35 * len(people), 460),
                            column_config={
                                "Staff": st.column_config.TextColumn("Name"),
                                "This block": st.column_config.TextColumn(
                                    "This block", help="Their hours in this block (teaching + duties) against their "
                                    "role's limit × FTE × the block's weeks."),
                                "Can teach it": st.column_config.TextColumn("This subject"),
                                "Teaching": st.column_config.TextColumn("Already teaching here"),
                            },
                        )


# ---------------------------------------------------------------- people
with tab_person:
    pp_names = sorted(n for n in staff_names if n in in_view)
    pp_who = st.selectbox("Person", pp_names, index=None, placeholder="Pick a person", key="pp_who",
                          label_visibility="collapsed")
    if not pp_who:
        st.info("Pick someone to see their year: blocks, classes, duties and availability, all in one place.",
                icon=":material/person_search:")
    else:
        srow = staff_df[staff_df["Staff"] == pp_who].iloc[0]
        pp_sum = rules.summarise_year(staff_df[staff_df["Staff"] == pp_who], teach_df, adj_df, cal_df, yy, as_at,
                                      plans_df)
        prow = pp_sum.iloc[0] if not pp_sum.empty else None
        facts = " · ".join(x for x in (srow["Role"], f"FTE {srow['FTE']}" if srow["FTE"] else "",
                                       srow["Home discipline"], f"Supervisor: {srow['Supervisor']}"
                                       if srow["Supervisor"] else "",
                                       ", ".join(wavail.campus_list(srow["Campuses"])),
                                       "Skills: " + ", ".join(wsub.skills_of(srow["Skills"]))
                                       if str(srow["Skills"]).strip() else "") if x)
        st.html(f'<div class="wl-title" style="font-size:1.5rem">{pp_who}</div><div class="wl-sub">{facts}</div>')
        if prow is not None:
            m = st.columns(5)
            num = lambda v, f=",.0f": "—" if v is None or pd.isna(v) else format(v, f)  # noqa: E731
            m[0].metric("Target", num(prow["Target"]), border=True)
            m[1].metric("Projected", num(prow["Total"]), border=True)
            m[2].metric("± Target", num(prow["Variance"], "+,.0f"), border=True)
            m[3].metric("Year", _plain(prow["Status"]), border=True)
            m[4].metric(f"Now ({as_at:%d/%m})", _plain(prow["Now"]), border=True)

        pb = rules.person_blocks(srow.to_dict(), teach_df, adj_df, cal_df, yy)
        strip = pd.DataFrame([{"Block": lb, "Name": cfg.BLOCK_NAMES[lb],
                               "Hours": pb[lb]["hours"] if lb in pb else 0.0,
                               "Band": rules.block_band(pb[lb]["load"]) if lb in pb else "Empty",
                               "What": pb[lb]["what"] if lb in pb else ""} for lb in rules.grid_labels()])
        _section("Blocks", f"Hours in each block of 20{yy}, coloured by how full it is.")
        st.altair_chart(
            alt.Chart(strip).mark_bar(cornerRadiusTopLeft=4, cornerRadiusTopRight=4).encode(
                x=alt.X("Block:N", sort=rules.grid_labels(), title=None, axis=alt.Axis(labelAngle=0)),
                y=alt.Y("Hours:Q", title="Hours"),
                color=alt.Color("Band:N", title=None, legend=alt.Legend(orient="bottom", direction="horizontal"),
                                scale=alt.Scale(domain=list(cfg.BAND_COLOURS) + ["Empty"],
                                                range=list(cfg.BAND_COLOURS.values()) + ["#cccccc"])),
                tooltip=["Name", alt.Tooltip("Hours:Q", format=",.0f"), "Band", "What"],
            ).properties(height=200),
            use_container_width=True,
        )

        _section("Classes", f"Their timetabled classes in 20{yy}. Assigned classes count as teaching.")
        mine_cls = class_df[(class_df["Staff"] == pp_who) & class_df["Session"].isin(year_sessions)]
        mine_cls = mine_cls.assign(_s=mine_cls["Session"].map(rules.session_sort_key),
                                   _d=mine_cls["Day"].map({d: i for i, d in enumerate(cfg.AVAILABILITY_DAYS)}),
                                   _t=mine_cls["Time"].map({p: i for i, p in enumerate(cfg.AVAILABILITY_PERIODS)})
                                   ).sort_values(["_s", "Block", "_d", "_t"]).drop(columns=["_s", "_d", "_t"])
        edit_table(CLASSES, mine_cls, CLASS_COLUMNS, CLASS_EDIT,
                   {"Staff": pp_who, "Session": new_row_session, "Block": "1", "Day": "Mon",
                    "Time": cfg.AVAILABILITY_PERIODS[0], "Discipline": srow["Home discipline"]},
                   key=f"ed_pp_cls_{pp_who}")

        _section("Other teaching and duties", "Teaching that isn't on the Timetable, higher duties and other duties.")
        mine_alloc = alloc_df[(alloc_df["Staff"] == pp_who) & alloc_df["Session"].isin(year_sessions)]
        st.caption("Other teaching")
        edit_table(ALLOCATIONS, mine_alloc, ALLOC_COLUMNS, ALLOC_ORDER,
                   {"Staff": pp_who, "Session": new_row_session, "Block": cfg.ALL_BLOCKS,
                    "Discipline": srow["Home discipline"]}, key=f"ed_pp_alloc_{pp_who}")
        mine_adj = adj_df[(adj_df["Staff"] == pp_who) & adj_df["Session"].isin(year_sessions)]
        st.caption("Higher duties & other duties")
        edit_table(ADJUSTMENTS, mine_adj, ADJ_COLUMNS, ADJ_ORDER,
                   {"Staff": pp_who, "Session": new_row_session, "Block": cfg.ALL_BLOCKS,
                    "Acting role": cfg.NOT_ACTING}, key=f"ed_pp_adj_{pp_who}")

        _section("Profile", "Where they can teach and what they're good at. Campuses decide where they count as "
                 "free on the Timetable; skills suggest them for matching subjects.")
        with st.form(f"pp_profile_{pp_who}_{st.session_state['wl_ver']}", border=False):
            f1, f2 = st.columns(2)
            had_c = wavail.campus_list(srow["Campuses"])
            p_camps = f1.multiselect("Campuses", list(dict.fromkeys(campuses + had_c)), default=had_c,
                                     placeholder="Any campus", help="Leave empty for any campus.")
            p_skills = f2.text_input("Skills", value=srow["Skills"], placeholder="e.g. Marketing; Statistics",
                                     help="Short tags with ; between.")
            if st.form_submit_button("Update their profile", icon=":material/badge:"):
                new_vals = {"Campuses": "; ".join(p_camps), "Skills": "; ".join(wsub.skills_of(p_skills))}
                if any(new_vals[c] != str(srow[c]) for c in new_vals):
                    _update_rows(STAFF, {srow["ID"]: new_vals})
                    _bump()
                    st.toast(f"{pp_who}'s profile updated — press Save to keep it.")
                st.rerun()

        _section("Subjects they can teach", "The teaching pool: what the Timetable and Subjects tab use to "
                 "find who can teach a subject.")
        mine = wsub.person_codes(pool_df, pp_who)
        opts = list(dict.fromkeys(list(prog_labels) + mine[wsub.APPROVED] + mine[wsub.INTERESTED]))
        with st.form(f"pp_pool_{pp_who}_{st.session_state['wl_ver']}", border=False):
            f1, f2 = st.columns(2)
            ap = f1.multiselect("Approved to teach", opts, default=mine[wsub.APPROVED], format_func=_subject_text,
                                placeholder="Pick subjects")
            it = f2.multiselect("Interested / pending", opts, default=mine[wsub.INTERESTED],
                                format_func=_subject_text, placeholder="Pick subjects")
            if st.form_submit_button("Update their subjects", icon=":material/menu_book:"):
                n = _set_pool(wsub.want_from(ap, it, name=pp_who), lambda r: r["Staff"] == pp_who)
                st.toast(f"{pp_who}: {n} change(s) to their subjects — press Save to keep them.")
                st.rerun()
        before = sorted(c for c, names in wsub.taught(class_df, alloc_df).items() if pp_who in names)
        if before:
            st.caption("Taught before: " + ", ".join(_subject_text(c) for c in before))

        _section("Availability", "When they can teach, per session. Change it on the Availability tab.")
        shown_any = False
        for ses in year_sessions:
            r_, _ = wavail.responses(avail_df, ses, staff={pp_who})
            r_ = wavail.with_profile_campuses(r_, staff_df)
            if r_.empty:
                continue
            shown_any = True
            camps = wavail.campus_list(r_.iloc[0]["Campuses"])
            st.markdown(f"**{ses}** · " + (", ".join(camps) if camps else "any campus"))
            st.altair_chart(_availability_pills(r_), use_container_width=False)
        if not shown_any:
            st.caption(f"No availability entered for 20{yy} yet.")


# ---------------------------------------------------------------- subjects
with tab_subj:
    _section(
        "Sessional pool", "Everyone who can teach the Subject picked at the top, and whether they're free in the block showing.",
        help="**Approved** and **Interested** are set here or on a person's People tab. **Taught before** is "
        "anyone with a timetabled class or teaching line whose subject starts with the code, in any year. "
        "Availability, campuses and hours are for the block you pick. Nothing is saved until you press Save.",
    )
    if not subj_labels:
        st.info("No subjects yet. Under **Subject list** below, load The College's subject list with one click.",
                icon=":material/menu_book:")
    else:
        sp_code = bar_subject
        sp_cas = st.toggle("Sessionals only", value=True, key="sp_cas")
        if not sp_code:
            st.info("Pick a **Subject** at the top of the page to see who can teach it.", icon=":material/arrow_upward:")
        else:
            yb_s = wtt.year_blocks(yy)
            lb_s = focus_lb
            b_s = next(b for b in yb_s if b["Label"] == lb_s)
            resp_s, _ = wavail.responses(avail_df, b_s["Session"], block=b_s["Block"])
            resp_s = wavail.with_profile_campuses(resp_s, staff_df)
            resp_s = resp_s.set_index("Staff")
            busy_s = wtt.in_block(class_df, b_s["Session"], b_s["Block"])
            busy_s = busy_s[wtt.assigned(busy_s)]
            hrs_s, lim_s = _block_limits(lb_s)
            quals = wsub.statuses(pool_df, class_df, alloc_df, sp_code)
            names = [n for n in staff_names if n in in_view and n in quals and (not sp_cas or n in casuals)]
            rows = []
            for n in names:
                slots = [x for x in wavail.SLOTS if n in resp_s.index and resp_s.at[n, x]]
                taken = {f"{d} {t}" for d, t in zip(busy_s.loc[busy_s["Staff"] == n, "Day"],
                                                    busy_s.loc[busy_s["Staff"] == n, "Time"])}
                rows.append({
                    "Staff": n, "Can teach it": quals[n],
                    "Role": staff_df.loc[staff_df["Staff"] == n, "Role"].iloc[0],
                    "Campuses": ", ".join(wavail.campus_list(
                        resp_s.at[n, "Campuses"] if n in resp_s.index
                        else staff_df.loc[staff_df["Staff"] == n, "Campuses"].iloc[0])) or "Any",
                    "Free slots": None if n not in resp_s.index else len(set(slots) - taken),
                    "Classes": len(taken),
                    "This block": _fmt_load(hrs_s.get(n, 0.0), lim_s.get(n)),
                })
            pool_view = pd.DataFrame(rows, columns=["Staff", "Can teach it", "Role", "Campuses", "Free slots",
                                                    "Classes", "This block"])
            pool_view["Free slots"] = pool_view["Free slots"].astype("Int64")
            pool_view = pool_view.assign(_q=pool_view["Can teach it"].map(wsub.RANK)).sort_values(
                ["_q", "Free slots", "Staff"], ascending=[True, False, True]).drop(columns="_q")
            st.markdown(f"**{_subject_text(sp_code)}** · {len(pool_view)} "
                        + ("sessional(s)" if sp_cas else "people") + f" · {cfg.BLOCK_NAMES[lb_s]}")
            if pool_view.empty:
                st.caption("Nobody yet. Add people below.")
            else:
                st.dataframe(
                    pool_view, hide_index=True, use_container_width=True,
                    column_config={
                        "Staff": st.column_config.TextColumn("Name", pinned=True),
                        "Can teach it": st.column_config.TextColumn("Status"),
                        "Free slots": st.column_config.NumberColumn(
                            "Free slots", help="Day × time slots they're available in this block, less ones "
                            "they're already teaching. Blank = no availability entered."),
                        "Classes": st.column_config.NumberColumn("Classes", help="Classes they teach this block."),
                        "This block": st.column_config.TextColumn("Hours this block"),
                    },
                )
                with_avail = [n for n in pool_view["Staff"] if n in resp_s.index]
                if with_avail:
                    with st.expander("When they're available", icon=":material/event_available:"):
                        st.altair_chart(_availability_pills(resp_s.loc[with_avail].reset_index()),
                                        use_container_width=False)

            cur = wsub.subject_people(pool_df, sp_code)
            pick_from = sorted(n for n in staff_names if (not sp_cas or n in casuals) or n in sum(cur.values(), []))
            with st.form(f"sp_pool_{sp_code}_{st.session_state['wl_ver']}", border=True):
                st.markdown("**Who can teach it**")
                f1, f2 = st.columns(2)
                ap = f1.multiselect("Approved", pick_from, default=cur[wsub.APPROVED], placeholder="Pick people")
                it = f2.multiselect("Interested / pending", pick_from, default=cur[wsub.INTERESTED],
                                    placeholder="Pick people")
                if st.form_submit_button("Update the pool", icon=":material/group_add:", type="primary"):
                    n_ch = _set_pool(wsub.want_from(ap, it, code=sp_code),
                                     lambda r: wsub.norm_code(r["Code"]) == sp_code)
                    st.toast(f"{sp_code}: {n_ch} change(s) — press Save to keep them.")
                    st.rerun()

            # ---- suggested people: skills and home program that match the subject
            s_row = subj_df[subj_df["Code"].map(wsub.norm_code) == sp_code]
            s_row = s_row.iloc[0] if len(s_row) else None
            st.markdown("**Suggested " + ("sessionals" if sp_cas else "people") + "**")
            st.caption("Not in the pool yet, but their skills match this subject's, or their home program is one "
                       "it's in. Tick the ones you want and add them.")
            if s_row is not None:
                with st.form(f"sp_skills_{sp_code}_{st.session_state['wl_ver']}", border=False):
                    k1, k2 = st.columns([3, 1], vertical_alignment="bottom")
                    s_sk = k1.text_input(f"Skills for {sp_code}", value=s_row["Skills"],
                                         placeholder="e.g. Marketing; Consumer behaviour",
                                         help="Short tags with ; between. People whose Skills match are suggested; "
                                         "Marketing also matches Digital marketing.")
                    if k2.form_submit_button("Save skills", icon=":material/sell:"):
                        new_sk = "; ".join(wsub.skills_of(s_sk))
                        if new_sk != str(s_row["Skills"]):
                            _update_rows(SUBJECTS, {s_row["ID"]: {"Skills": new_sk}})
                            _bump()
                            st.toast(f"{sp_code} skills updated — press Save to keep them.")
                        st.rerun()
                sug = wsub.suggestions(staff_df, s_row.to_dict(), already=set(quals) | set(sum(cur.values(), [])),
                                       casual_only=sp_cas)
                if sug.empty:
                    st.caption("Nobody matches yet. Give this subject some skills above, and people theirs on the "
                               "Staff or People tab.")
                else:
                    sug = sug.assign(**{
                        "Campuses": sug["Campuses"].map(lambda c: ", ".join(wavail.campus_list(c)) or "Any"),
                        "Free slots": [None if n not in resp_s.index else int(resp_s.at[n, "Slots"]) for n in sug["Staff"]],
                    })
                    sug["Free slots"] = sug["Free slots"].astype("Int64")
                    sug_key = f"sp_sug_{sp_code}_{st.session_state['wl_ver']}"
                    ev_s = st.dataframe(
                        sug.drop(columns="Score"), hide_index=True, use_container_width=True,
                        on_select="rerun", selection_mode="multi-row", key=sug_key,
                        column_config={
                            "Staff": st.column_config.TextColumn("Name", pinned=True),
                            "Free slots": st.column_config.NumberColumn(
                                "Available slots", help=f"Day × time slots they're available in {lb_s}. Blank = "
                                "no availability entered."),
                        },
                    )
                    chosen = [sug.iloc[i]["Staff"] for i in (ev_s.selection.rows if ev_s else [])]
                    b1, b2, _ = st.columns([1, 1, 2])
                    for col, status in ((b1, wsub.APPROVED), (b2, wsub.INTERESTED)):
                        if col.button(f"Add as {status}" + (f" ({len(chosen)})" if chosen else ""),
                                      disabled=not chosen, key=f"sp_sug_{status}_{sp_code}",
                                      icon=":material/person_add:", use_container_width=True):
                            ap2 = cur[wsub.APPROVED] + (chosen if status == wsub.APPROVED else [])
                            it2 = cur[wsub.INTERESTED] + (chosen if status == wsub.INTERESTED else [])
                            n_ch = _set_pool(wsub.want_from(ap2, it2, code=sp_code),
                                             lambda r: wsub.norm_code(r["Code"]) == sp_code)
                            st.toast(f"{sp_code}: {len(chosen)} added as {status} — press Save to keep them.")
                            st.rerun()

    sl_prog = disc_filter[0] if len(disc_filter) == 1 else None
    sl_cfg = {
        "Code": st.column_config.TextColumn("✏️ Code", required=True, width=110, pinned=True),
        "Subject": st.column_config.TextColumn("✏️ Subject", width="large"),
        "Programs": st.column_config.TextColumn("✏️ Programs", width="medium",
                                                help="Separate with ; — or All diplomas."),
        "Skills": st.column_config.TextColumn("✏️ Skills", width="medium",
                                              help="Short tags with ; between, e.g. Marketing — to suggest people "
                                              "whose skills match."),
        "Type": st.column_config.SelectboxColumn("✏️ Type", options=wsub.TYPES, width="small"),
        "Active": st.column_config.CheckboxColumn("✏️ Active", width="small"),
        "Notes": st.column_config.TextColumn("✏️ Notes", width="large"),
    }

    def _sorted(df):
        return df.assign(_c=df["Code"].map(wsub.norm_code)).sort_values("_c").drop(columns="_c")

    def _apply_program(updates, new, notes, what):
        _update_rows(SUBJECTS, updates)
        _add_rows(SUBJECTS, [{"ID": wstore.new_id(), **r} for r in new])
        msg = [f"{len(new)} new" if new else "", f"{len(updates)} {what}" if updates else ""]
        if notes["already"]:
            msg.append(f"{len(notes['already'])} already in {sl_prog}")
        if notes["all"]:
            msg.append(f"{', '.join(notes['all'])} open to all diplomas, so left in")
        st.session_state["sl_msg"] = "; ".join(m for m in msg if m) + (
            " — press Save to keep them." if updates or new else ".")
        _bump()
        st.rerun()

    if sl_prog is None:
        _section(
            "Subject list", "Every subject, and the programs it belongs to.",
            help="One row per subject, however many programs it's in. **Programs**: separate several with ; — "
            "*All diplomas* for an elective open to every diploma. Untick **Active** for a subject that no "
            "longer runs (its history stays). Class subjects on the Timetable start with the code, which is "
            "how Taught before is found.",
        )
        st.info("**Program coordinators:** pick your program under **Program** at the top to add your subjects "
                "and manage them. A subject in several programs is one row, shared.",
                icon=":material/arrow_upward:")
        cat_new, cat_upd, cat_extra = wsub.catalogue_changes(subj_df)
        if cat_new or cat_upd:
            n_cat = len(wsub.catalogue())
            with st.expander(f"Load The College's subject list · {len(cat_new)} new, {len(cat_upd)} to update",
                             icon=":material/download:", expanded=subj_df.empty):
                st.caption(
                    f"{n_cat} subjects: each program's core subjects (7188–7199 diplomas, UPP Nursing/Health, UPP "
                    "Applied Policing), GEDU1001 in every diploma, and the electives that aren't core anywhere. "
                    "A subject in several programs is one row. The prep subjects GEDU0016 and GEDU0017 are left "
                    "out. Subjects already here get the list's name, type and programs; programs a coordinator "
                    "added stay, and notes are kept.")
                if cat_new:
                    st.markdown(f"**New** · {len(cat_new)}")
                    st.dataframe(pd.DataFrame(cat_new)[["Code", "Subject", "Programs", "Type", "Notes"]],
                                 hide_index=True, use_container_width=True, height=min(38 + 35 * len(cat_new), 320))
                if cat_upd:
                    by_id = subj_df.set_index("ID")
                    st.markdown(f"**Updated** · {len(cat_upd)}")
                    st.dataframe(pd.DataFrame([
                        {"Code": by_id.at[i, "Code"], "Change": c, "Now": by_id.at[i, c], "Becomes": v}
                        for i, ch_ in cat_upd.items() for c, v in ch_.items()]),
                        hide_index=True, use_container_width=True)
                if cat_extra:
                    st.caption("Here but not in The College's list (left as they are): " + ", ".join(cat_extra))
                if st.button("Load the subject list", icon=":material/download:", type="primary"):
                    _update_rows(SUBJECTS, cat_upd)
                    _add_rows(SUBJECTS, [{"ID": wstore.new_id(), **r} for r in cat_new])
                    _bump()
                    st.toast(f"{len(cat_new)} added, {len(cat_upd)} updated — press Save to keep them.")
                    st.rerun()
        # .astype(bool): on an empty table the mask would be an empty list of columns
        sl_vis = subj_df if not disc_filter else subj_df[subj_df["Programs"].map(
            lambda v: any(wsub.in_program(v, p_) for p_ in disc_filter)).astype(bool)]
        if disc_filter:
            st.caption("Subjects in " + ", ".join(disc_filter) + " (Program, at the top), and those open to "
                       "all diplomas. Pick one program to add or take off subjects.")
        edit_table(SUBJECTS, _sorted(sl_vis), column_config=sl_cfg, order=SUBJECTS.columns,
                   defaults={"Active": "TRUE", "Type": "Core"}, key="ed_subjects")
    else:
        in_p = subj_df["Programs"].map(lambda v: wsub.in_program(v, sl_prog)).astype(bool)
        own = subj_df[in_p]
        n_all = int(own["Programs"].map(lambda v: wsub.ALL_PROGRAMS in wsub.programs_of(v)).sum())
        n_shared = int(own["Programs"].map(lambda v: len(wsub.programs_of(v)) > 1
                                           and wsub.ALL_PROGRAMS not in wsub.programs_of(v)).sum())
        _section(
            f"{sl_prog} subjects",
            f"{len(own)} subject(s): {len(own) - n_all - n_shared} only in {sl_prog}, {n_shared} shared with "
            f"other programs, {n_all} open to all diplomas.",
            help=f"The subjects in {sl_prog} (Program, at the top). A subject in several programs is one row: "
            f"adding one that's already in another program adds {sl_prog} to it, and taking it off removes "
            f"only {sl_prog}. Edit names, type, active and notes in the table; *Programs* shows every program "
            "it's in.",
        )
        if st.session_state.get("sl_msg"):
            st.success(st.session_state.pop("sl_msg"), icon=":material/check:")

        others = {c: lb for c, lb in wsub.labels(subj_df).items() if c not in set(own["Code"].map(wsub.norm_code))}
        progs_by_code = dict(zip(subj_df["Code"].map(wsub.norm_code), subj_df["Programs"]))
        with st.expander(f"Add subjects to {sl_prog}", expanded=own.empty, icon=":material/add:"):
            with st.form(f"sl_add_{sl_prog}", clear_on_submit=True, border=False):
                pick = st.multiselect(
                    "From the subject list", list(others), format_func=lambda c: others[c] + (
                        f"  ·  in {progs_by_code[c]}" if str(progs_by_code.get(c, "")).strip() else ""),
                    placeholder="Subjects already in other programs" if others else "Nothing else in the list yet",
                    help=f"Shared, not copied: {sl_prog} is added to the subject's Programs.",
                )
                pasted = st.text_area(
                    "Or type or paste new ones, one per line", height=120,
                    placeholder="BUSM1045 Marketing Principles\nACCT1001 Accounting Information for Business",
                    help="Code then name, one subject a line. Two columns copied from Excel work too. A code "
                    "that's already in the list is shared, not copied.",
                )
                if st.form_submit_button(f"Add to {sl_prog}", icon=":material/add:", type="primary"):
                    found, bad = wsub.parse_list(pasted)
                    if bad:
                        st.warning("No subject code at the start of: " + "; ".join(bad[:5])
                                   + (" …" if len(bad) > 5 else "") + ". Use e.g. BUSM1045 Marketing.")
                    if pick or found:
                        _apply_program(*wsub.program_changes(subj_df, sl_prog, add=[(c, "") for c in pick] + found),
                                       f"shared into {sl_prog}")
        if own.empty:
            st.caption(f"No subjects in {sl_prog} yet. Add them above.")
        else:
            edit_table(
                SUBJECTS, _sorted(own),
                column_config={**sl_cfg, "Programs": st.column_config.TextColumn(
                    "Programs", width="medium", disabled=True,
                    help=f"Every program it's in. Use Add / Take off to change {sl_prog}'s; pick no program at "
                    "the top to edit this column directly.")},
                order=SUBJECTS.columns, defaults={}, key=f"ed_subjects_{sl_prog}", num_rows="fixed",
            )
            takeable = {wsub.norm_code(c): wsub.label(wsub.norm_code(c), n) for c, n, p in
                        zip(own["Code"], own["Subject"], own["Programs"])
                        if wsub.ALL_PROGRAMS not in wsub.programs_of(p)}
            with st.expander(f"Take subjects off {sl_prog}", icon=":material/remove:"):
                with st.form(f"sl_off_{sl_prog}", clear_on_submit=True, border=False):
                    off = st.multiselect(
                        "Subjects", list(takeable), format_func=takeable.get,
                        placeholder="Pick subjects" if takeable else "Nothing to take off",
                        help="Removes them from this program only; other programs keep them. Electives open to "
                        "all diplomas can't leave one program. To stop a subject everywhere, untick Active.",
                    )
                    if st.form_submit_button(f"Take off {sl_prog}", icon=":material/remove:") and off:
                        _apply_program(*wsub.program_changes(subj_df, sl_prog, remove=off), f"taken off {sl_prog}")


# ---------------------------------------------------------------- history
if show_setup:
    with tab_hist:
        st.caption("Every saved change, newest first. Removed rows keep their last contents here.")
        log = wstore.load_log(_backends()[wstore.LOG_NAME])
        if log.empty:
            st.caption("Nothing saved yet.")
        else:
            h1, h2 = st.columns(2)
            who = h1.selectbox("Staff member", ["Everyone"] + staff_names, key="hist_who")
            what = h2.multiselect("Table", list(wstore.TABLES), format_func=lambda t: t.removeprefix("wl_").title())
            if who != "Everyone":
                log = log[log["Row"].str.split(" · ").str[0] == who]
            if what:
                log = log[log["Table"].isin(what)]
            log = log.assign(Table=log["Table"].str.removeprefix("wl_").str.title())
            st.dataframe(log.drop(columns="ID"), hide_index=True, use_container_width=True)

