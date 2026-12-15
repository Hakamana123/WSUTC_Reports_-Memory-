"""Tests for the year grid's Excel export (workload_export)."""

from __future__ import annotations

from io import BytesIO

import pandas as pd
from openpyxl import load_workbook

import workload_config as cfg
import workload_export as wexport


def test_grid_xlsx_keeps_layout_numbers_and_colours():
    grid = pd.DataFrame([
        {"Staff": "Ana", "Role": "Teacher (Ongoing)", "Program": "Science", "AB1": "SCI1001", "AB1 h": "20",
         "AB2": "", "AB2 h": "", "Target": "576", "Total": "1,024", "Variance": "+448", "Status": "over"},
        {"Staff": "Ben", "Role": "Teacher (Casual)", "Program": "Business", "AB1": "BUS1001", "AB1 h": "24",
         "AB2": "BUS1002", "AB2 h": "8", "Target": "", "Total": "192", "Variance": "", "Status": "Casual"},
    ])
    load = {("Ana", "AB1"): 1.25, ("Ben", "AB1"): None, ("Ben", "AB2"): None}
    rgb = lambda band: wexport.band_fill(band).fgColor.rgb[-6:]  # noqa: E731
    data = wexport.grid_xlsx(grid, ["AB1", "AB2"], load, now="AB2", sheet="Workload 2026")
    ws = load_workbook(BytesIO(data)).active

    assert ws.title == "Workload 2026"
    assert [c.value for c in ws[1]] == ["Name", "Role", "Program", "AB1", "Hours", "AB2 (now)", "Hours",
                                        "Target (h)", "Total (h)", "± Target (h)", "Status"]
    assert ws["E2"].value == 20 and ws["I2"].value == 1024 and ws["J2"].value == 448
    assert ws["F2"].value is None and ws["H3"].value is None
    assert ws["E2"].fill.fgColor.rgb.endswith(rgb(cfg.BAND_OVER)) and ws["E2"].font.bold   # Ana over in AB1
    assert ws["E3"].fill.fgColor.rgb.endswith(rgb(cfg.BAND_CASUAL))                      # casual, never over
    assert ws["F1"].fill.fgColor.rgb.endswith("D5EFD9") and ws["G1"].fill.fgColor.rgb.endswith("D5EFD9")
    assert ws.freeze_panes == "D2"


def test_band_fills_are_tints_of_the_band_colours():
    assert wexport.band_fill(cfg.BAND_OVER).fgColor.rgb[-6:] == "DBA6B8"      # #990033 at 35 % on white
    assert len({wexport.band_fill(b).fgColor.rgb for b in cfg.BAND_COLOURS}) == len(cfg.BAND_COLOURS)


def test_every_table_as_a_tab():
    from io import BytesIO

    from openpyxl import load_workbook

    import workload_store as wstore
    staff = pd.DataFrame([{**{c: "" for c in wstore.STAFF.all_columns}, "ID": "x1", "Staff": "Ana Lee",
                           "Employee No": "0123", "FTE": "0.5", "Active": "TRUE", "last_saved_by": "Pat"}])
    subjects = pd.DataFrame(columns=wstore.SUBJECTS.all_columns)
    out = wexport.tables_xlsx({"wl_subjects": subjects, "wl_staff": staff},
                              {n: t.all_columns for n, t in wstore.TABLES.items()})
    wb = load_workbook(BytesIO(out))
    assert wb.sheetnames == ["Staff", "Subjects"]                       # in the set order
    ws = wb["Staff"]
    head = [c.value for c in ws[1]]
    assert "ID" not in head and head[0] == "Staff" and head[-2:] == ["Last saved by", "Last saved at"]
    row = dict(zip(head, [c.value for c in ws[2]]))
    assert row["Employee No"] == "0123" and row["FTE"] == 0.5 and row["Last saved by"] == "Pat"
    assert ws.freeze_panes == "B2" and wb["Subjects"].max_row == 1    # an empty table still has its header
