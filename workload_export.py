"""The dashboard's year grid as an Excel workbook: Name / Role / Program, then
a subjects column and an hours column (the block's total) per block in
calendar order, then target, total, ± and status. Hours are tinted with
the dashboard's band colours — healthy, light, over, casual — and the
current block's header is green. Names and the header row
are frozen. Pure: a DataFrame in, bytes out.
"""

from __future__ import annotations

from io import BytesIO

import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

import workload_config as cfg
import workload_rules as rules

GREEN = PatternFill("solid", fgColor="D5EFD9")
HEADER = PatternFill("solid", fgColor="EDEDED")

TITLES = {"Staff": "Name", "Target": "Target (h)", "Total": "Total (h)", "Variance": "± Target (h)"}


def _value(v):
    """Numbers shown as text on screen ("16", "1,024", "+12") back to numbers."""
    if v is None or (not isinstance(v, str) and pd.isna(v)):
        return None
    if isinstance(v, str):
        try:
            return float(v.replace(",", "")) if v.strip() else None
        except ValueError:
            return v
    return v


def band_fill(band: str) -> PatternFill:
    """The band's colour blended onto white, as the dashboard tints it."""
    hex_ = cfg.BAND_COLOURS[band].lstrip("#")
    a = {cfg.BAND_OVER: 0.35, cfg.BAND_CASUAL: 0.18}.get(band, 0.3)
    rgb = "".join(f"{round(255 - (255 - int(hex_[i:i + 2], 16)) * a):02X}" for i in (0, 2, 4))
    return PatternFill("solid", fgColor=rgb)


def grid_xlsx(grid: pd.DataFrame, labels: list[str], load: dict[tuple[str, str], float | None],
              now: str | None, sheet: str = "Workload") -> bytes:
    """`grid` from workload_rules.year_grid joined with Target, Total,
    Variance and Status; `load` as year_grid returns it."""
    wb = Workbook()
    ws = wb.active
    ws.title = sheet[:31]
    cols = list(grid.columns)
    hours = {f"{lb} h": lb for lb in labels}

    for j, c in enumerate(cols, 1):
        title = "Hours" if c in hours else TITLES.get(c, c)
        if c == now:
            title += " (now)"
        cell = ws.cell(row=1, column=j, value=title)
        current = c == now or hours.get(c) == now
        cell.font, cell.fill = Font(bold=True), GREEN if now and current else HEADER
        cell.alignment = Alignment(horizontal="center")

    for i, row in enumerate(grid.itertuples(index=False), 2):
        name = row[0]
        for j, (c, v) in enumerate(zip(cols, row), 1):
            cell = ws.cell(row=i, column=j, value=_value(v))
            if c in hours and (name, hours[c]) in load:
                band = rules.block_band(load[(name, hours[c])])
                cell.fill, cell.number_format = band_fill(band), "#,##0"
                if band == cfg.BAND_OVER:
                    cell.font = Font(bold=True)

    for j, c in enumerate(cols, 1):
        width = 7 if c in hours else 28 if c in labels or c in ("Staff", "Program") else 14
        ws.column_dimensions[get_column_letter(j)].width = width
    ws.freeze_panes = "D2"

    out = BytesIO()
    wb.save(out)
    return out.getvalue()


# ---------------------------------------------------------------------------
# every table, one tab each
# ---------------------------------------------------------------------------

# tab names in the workbook, in this order
TABLE_TABS = {"wl_staff": "Staff", "wl_subjects": "Subjects", "wl_subject_staff": "Subject staff",
              "wl_classes": "Timetable classes", "wl_availability": "Availability", "wl_allocations": "Other teaching",
              "wl_adjustments": "Duties", "wl_year_plans": "Year plans", "wl_calendar": "Calendar"}
NUMBER_COLUMNS = {"FTE", "Classes", "DI hrs/wk", "DI relief hrs/wk", "Weeks", "Teaching weeks", "Target (h)",
                  "Other allocated (h)", "Summer hrs needed"}
AUDIT_TITLES = {"last_saved_by": "Last saved by", "last_saved_at": "Last saved at"}


def tables_xlsx(tables: dict[str, pd.DataFrame], columns: dict[str, list[str]]) -> bytes:
    """Every table as a tab of one workbook (`tables` by Sheet tab name, with
    their `columns` in order; the hidden ID column is left out). Number
    columns are numbers; everything else stays text, so codes and employee
    numbers keep their leading zeros. Header row frozen and filterable."""
    wb = Workbook()
    wb.remove(wb.active)
    for name in sorted(tables, key=lambda n: list(TABLE_TABS).index(n) if n in TABLE_TABS else 99):
        df = tables[name]
        cols = [c for c in columns.get(name, list(df.columns)) if c != "ID" and c in df.columns]
        ws = wb.create_sheet(TABLE_TABS.get(name, name)[:31])
        for j, c in enumerate(cols, 1):
            cell = ws.cell(row=1, column=j, value=AUDIT_TITLES.get(c, c))
            cell.font, cell.fill = Font(bold=True), HEADER
        for i, row in enumerate(df[cols].itertuples(index=False), 2):
            for j, (c, v) in enumerate(zip(cols, row), 1):
                v = "" if v is None or (not isinstance(v, str) and pd.isna(v)) else v
                if c in NUMBER_COLUMNS:
                    v = _value(v)
                ws.cell(row=i, column=j, value=v if v != "" else None)
        for j, c in enumerate(cols, 1):
            longest = max([len(str(AUDIT_TITLES.get(c, c)))] + [len(str(v)) for v in df[c].head(500)])
            ws.column_dimensions[get_column_letter(j)].width = min(max(longest + 2, 8), 50)
        ws.freeze_panes = "B2" if cols and cols[0] in ("Staff", "Code") else "A2"
        if cols:
            ws.auto_filter.ref = f"A1:{get_column_letter(len(cols))}{max(len(df) + 1, 1)}"
    return _bytes(wb)


def _bytes(wb: Workbook) -> bytes:
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()
