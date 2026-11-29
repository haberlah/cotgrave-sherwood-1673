#!/usr/bin/env python3
"""
Generates the publication-grade 6-worksheet Excel workbook (`1673 FR-EN.xlsx`) for
Randle Cotgrave & Robert Sherwood's 1673 *A French and English Dictionary*, modeled on
the Taronga Hallstrom Ledger archival workbook architecture and styled in the
1673 FR-EN Archival Rubric Carmine palette.

Worksheets:
  1. 1_Overview_&_Summary  — Executive KPIs & 4 breakdown tables (Part, Typeface, A–Z Letter, Top POS)
  2. 2_FR_to_EN_Cotgrave   — Part I French -> English entries with full diplomatic & normalised columns
  3. 3_EN_to_FR_Sherwood   — Part II English -> French entries (Blackletter lemmas + italic French glosses)
  4. 4_Glossary_&_Idioms   — Curated glossary (Grammar, Obsolete †, Proverbs, Cross-Refs, Idioms) + jump links
  5. 5_Cross_References    — Normalized relational bridge table for PivotTables + jump links
  6. 6_Leaf_Register_&_QA  — Physical leaf provenance, headers, signatures, catchwords & Vision QA + jump links
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Tuple

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table, TableStyleInfo

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DIST_DIR = PROJECT_ROOT / "dist"
EXPORTS_DIR = DIST_DIR / "Data exports"
DATA_DIR = DIST_DIR / "data"
XLSX_FILENAME = "1673 FR-EN.xlsx"

# Archival Rubric Carmine Palette (harmonized with Paper theme-1673.css)
C_RUBRIC_DARK = "7B1F22"     # Primary banner & header fill
C_RUBRIC_MED = "9C2B2E"      # Subbanner fill
C_RUBRIC_SOFT = "F9EDED"     # Soft tint / total row fill
C_PARCHMENT = "FAF8F3"       # Alternating warm archival zebra row
C_WHITE = "FFFFFF"
C_BORDER = "DCD5D0"          # Subtle warm hairline border
C_TEXT_MAIN = "111418"
C_TEXT_MUTED = "5C6570"
C_LINK = "7B1F22"

CAT_FILLS = {
    "Grammar & Editorial": "EFEBF6",
    "Obsolete (†)": "F8E9E8",
    "Proverb (Prov.)": "F3EFE6",
    "Cross-Reference Target": "E8EEF5",
    "Idiom & Sub-entry": "E7F2EE",
}

FONT_FAMILY = "Calibri"

f_title = Font(name=FONT_FAMILY, size=15, bold=True, color=C_WHITE)
f_subtitle = Font(name=FONT_FAMILY, size=10, italic=True, color="F5DFDF")
f_sec_hdr = Font(name=FONT_FAMILY, size=11, bold=True, color=C_RUBRIC_DARK)
f_tbl_hdr = Font(name=FONT_FAMILY, size=10, bold=True, color=C_WHITE)
f_body = Font(name=FONT_FAMILY, size=10, bold=False, color=C_TEXT_MAIN)
f_body_bold = Font(name=FONT_FAMILY, size=10, bold=True, color=C_TEXT_MAIN)
f_body_italic = Font(name=FONT_FAMILY, size=10, italic=True, color=C_TEXT_MAIN)
f_body_muted = Font(name=FONT_FAMILY, size=9.5, bold=False, color=C_TEXT_MUTED)
f_mono = Font(name="Consolas", size=9.5, bold=True, color=C_RUBRIC_DARK)
f_link = Font(name=FONT_FAMILY, size=10, bold=True, underline="single", color=C_LINK)
f_total = Font(name=FONT_FAMILY, size=10, bold=True, color=C_RUBRIC_DARK)
f_kpi_num = Font(name="Consolas", size=17, bold=True, color=C_RUBRIC_DARK)
f_kpi_lbl = Font(name=FONT_FAMILY, size=9, bold=True, color=C_TEXT_MUTED)

fill_banner = PatternFill("solid", fgColor=C_RUBRIC_DARK)
fill_subbanner = PatternFill("solid", fgColor=C_RUBRIC_MED)
fill_hdr = PatternFill("solid", fgColor=C_RUBRIC_DARK)
fill_soft = PatternFill("solid", fgColor=C_RUBRIC_SOFT)
fill_zebra = PatternFill("solid", fgColor=C_PARCHMENT)
fill_white = PatternFill("solid", fgColor=C_WHITE)
fill_ok = PatternFill("solid", fgColor="E7F2EE")
fill_warn = PatternFill("solid", fgColor="F3EFE6")

thin_side = Side(style="thin", color=C_BORDER)
med_top = Side(style="medium", color=C_RUBRIC_DARK)
double_bottom = Side(style="double", color=C_RUBRIC_DARK)

border_data = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)
border_hdr = Border(left=thin_side, right=thin_side, top=med_top, bottom=med_top)
border_total = Border(left=thin_side, right=thin_side, top=thin_side, bottom=double_bottom)

al_left = Alignment(horizontal="left", vertical="top", wrap_text=True)
al_left_nowrap = Alignment(horizontal="left", vertical="top", wrap_text=False)
al_center = Alignment(horizontal="center", vertical="top", wrap_text=False)
al_right = Alignment(horizontal="right", vertical="top", wrap_text=False)
al_hdr = Alignment(horizontal="left", vertical="center", wrap_text=True)
al_hdr_center = Alignment(horizontal="center", vertical="center", wrap_text=True)
al_hdr_right = Alignment(horizontal="right", vertical="center", wrap_text=True)


def clean_excel_str(val: Any) -> str:
    if val is None:
        return ""
    s = str(val)
    s = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", s)
    if s.startswith(("=", "+", "-", "@")):
        s = "'" + s
    return s


def style_banner(ws, title: str, subtitle: str, max_col: int) -> None:
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=max_col)
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=max_col)
    c1 = ws.cell(row=1, column=1, value=title)
    c2 = ws.cell(row=2, column=1, value=subtitle)
    c1.font = f_title
    c2.font = f_subtitle
    c1.alignment = Alignment(horizontal="left", vertical="center", indent=1)
    c2.alignment = Alignment(horizontal="left", vertical="center", indent=1)
    for col in range(1, max_col + 1):
        ws.cell(row=1, column=col).fill = fill_banner
        ws.cell(row=2, column=col).fill = fill_subbanner
    ws.row_dimensions[1].height = 28
    ws.row_dimensions[2].height = 20


def add_excel_table(ws, name: str, start_row: int, end_row: int, max_col: int) -> None:
    if end_row <= start_row:
        return
    ref = f"A{start_row}:{get_column_letter(max_col)}{end_row}"
    tab = Table(displayName=name, ref=ref)
    tab.tableStyleInfo = TableStyleInfo(
        name="TableStyleLight9",
        showFirstColumn=False,
        showLastColumn=False,
        showRowStripes=False,
        showColumnStripes=False,
    )
    ws.add_table(tab)


def populate_entries_sheet(
    ws,
    title: str,
    subtitle: str,
    entries: List[Dict[str, Any]],
    table_name: str,
    is_part2: bool,
) -> Tuple[Dict[str, Tuple[str, int]], Dict[int, Tuple[str, int]]]:
    headers = [
        ("Entry ID", 15, al_hdr_center),
        ("Leaf", 8, al_hdr_right),
        ("Col", 6, al_hdr_center),
        ("Header", 9, al_hdr_center),
        ("Headword", 24, al_hdr),
        ("Typeface" if is_part2 else "POS / Gender", 14, al_hdr_center),
        ("Obsolete †", 11, al_hdr_center),
        ("Proverb", 10, al_hdr_center),
        ("Sub-entry", 11, al_hdr_center),
        ("Parent Headword", 20, al_hdr),
        ("French Gloss" if is_part2 else "English Gloss", 48, al_hdr),
        ("Full Entry (Modern s)", 56, al_hdr),
        ("Diplomatic (1673 ſ)", 52, al_hdr),
        ("Cross-References", 22, al_hdr),
        ("Continued On", 14, al_hdr_center),
    ]
    max_col = len(headers)
    style_banner(ws, title, subtitle, max_col)
    ws.views.sheetView[0].showGridLines = True
    ws.freeze_panes = "A5"

    # Row 4 headers
    ws.row_dimensions[4].height = 24
    for col_i, (lbl, width, al) in enumerate(headers, start=1):
        cell = ws.cell(row=4, column=col_i, value=lbl)
        cell.font = f_tbl_hdr
        cell.fill = fill_hdr
        cell.border = border_hdr
        cell.alignment = al
        ws.column_dimensions[get_column_letter(col_i)].width = width

    entry_loc: Dict[str, Tuple[str, int]] = {}
    leaf_first_loc: Dict[int, Tuple[str, int]] = {}
    sheet_name = ws.title

    for idx, e in enumerate(entries):
        r = 5 + idx
        entry_loc[e["entry_id"]] = (sheet_name, r)
        if e["leaf_num"] not in leaf_first_loc:
            leaf_first_loc[e["leaf_num"]] = (sheet_name, r)

        cont = f"L{e['continued_on_leaf']:04d} C{e['continued_on_col']}" if e.get("continued_on_leaf") else ""
        row_vals = [
            e["entry_id"],
            e["leaf_num"],
            e["col_index"],
            e["header"],
            clean_excel_str(e["headword_normalised"]),
            clean_excel_str(e["headword_typeface"] if is_part2 else (e.get("pos_or_gender") or "")),
            "†" if e["is_obsolete_dagger"] else "",
            "Prov." if e["is_proverb"] else "",
            "Yes" if e["is_subentry_or_idiom"] else "",
            clean_excel_str((e.get("parent_headword") or "").replace("ſ", "s")),
            clean_excel_str(e["target_gloss_modernised"]),
            clean_excel_str(e["raw_modernised"]),
            clean_excel_str(e["raw_entry"]),
            clean_excel_str("; ".join(x.replace("ſ", "s") for x in (e.get("cross_references") or []))),
            cont,
        ]

        row_fill = fill_zebra if idx % 2 == 1 else fill_white
        for ci, val in enumerate(row_vals, start=1):
            cell = ws.cell(row=r, column=ci, value=val)
            cell.fill = row_fill
            cell.border = border_data
            if ci == 1:
                cell.font = f_mono
                cell.alignment = al_center
            elif ci == 2:
                cell.font = f_mono
                cell.alignment = al_right
            elif ci in (3, 4, 6, 7, 8, 9, 15):
                cell.font = f_body_bold if (ci in (7, 8) and val) else f_body_muted
                cell.alignment = al_center
                if ci == 7 and val:
                    cell.fill = PatternFill("solid", fgColor="F8E9E8")
                elif ci == 8 and val:
                    cell.fill = fill_warn
            elif ci == 5:
                cell.font = f_body_bold
                cell.alignment = al_left
            elif ci == 11:
                cell.font = f_body_italic
                cell.alignment = al_left
            elif ci == 13:
                cell.font = f_body_muted
                cell.alignment = al_left
            else:
                cell.font = f_body
                cell.alignment = al_left

    add_excel_table(ws, table_name, 4, 4 + len(entries), max_col)
    return entry_loc, leaf_first_loc


def build_workbook(corpus_json: Path, out_xlsx: Path) -> Dict[str, Any]:
    corpus = json.loads(corpus_json.read_text(encoding="utf-8"))
    meta = corpus["metadata"]
    leaves = corpus["leaves"]
    entries = corpus["entries"]
    xrefs = corpus["cross_references"]
    glossary = corpus["glossary"]

    part1 = [e for e in entries if e["part"] == "french_to_english"]
    part2 = [e for e in entries if e["part"] == "english_to_french"]

    wb = Workbook()
    ws_ov = wb.active
    ws_ov.title = "1_Overview_&_Summary"
    ws_p1 = wb.create_sheet("2_FR_to_EN_Cotgrave")
    ws_p2 = wb.create_sheet("3_EN_to_FR_Sherwood")
    ws_gl = wb.create_sheet("4_Glossary_&_Idioms")
    ws_xr = wb.create_sheet("5_Cross_References")
    ws_lf = wb.create_sheet("6_Leaf_Register_&_QA")

    # Populate Part I & Part II entry sheets first so we have exact row jump maps
    loc_p1, leaf_loc_p1 = populate_entries_sheet(
        ws_p1,
        "1673 FR-EN — PART I: COTGRAVE FRENCH → ENGLISH DICTIONARY",
        f"{len(part1):,} diplomatic entries · Roman headwords · Italic English glosses · Cross-column continuations stitched",
        part1,
        "TblPart1Cotgrave",
        is_part2=False,
    )
    loc_p2, leaf_loc_p2 = populate_entries_sheet(
        ws_p2,
        "1673 FR-EN — PART II: SHERWOOD ENGLISH → FRENCH DICTIONARY",
        f"{len(part2):,} diplomatic entries · 17th-century Blackletter English headwords · Italic French glosses",
        part2,
        "TblPart2Sherwood",
        is_part2=True,
    )
    entry_loc = {**loc_p1, **loc_p2}
    leaf_first_loc = {**leaf_loc_p1, **leaf_loc_p2}

    # === Sheet 1: 1_Overview_&_Summary ===
    style_banner(
        ws_ov,
        "1673 FR-EN — RANDLE COTGRAVE & ROBERT SHERWOOD DICTIONARY ARCHIVE",
        f"London, 1673 (800 PPI Microfilm OCR Corpus) · Built {meta['built_at_utc']} · {meta['leaves_transcribed']} of {meta['total_leaves_in_edition']} leaves transcribed",
        8,
    )
    ws_ov.views.sheetView[0].showGridLines = True

    kpis = [
        ("Leaves Transcribed", f"{meta['leaves_transcribed']} / {meta['total_leaves_in_edition']}"),
        ("Total Entries", f"{meta['total_entries']:,}"),
        ("Part I (FR → EN)", f"{meta['part1_fr_en_entries']:,}"),
        ("Part II (EN → FR)", f"{meta['part2_en_fr_entries']:,}"),
        ("Blackletter Lemmas", f"{meta['blackletter_entries']:,}"),
        ("Obsolete (†) Terms", f"{meta['obsolete_dagger_count']:,}"),
        ("Proverbs (Prov.)", f"{meta['proverb_count']:,}"),
        ("Cross-References", f"{meta['cross_references_count']:,}"),
    ]
    ws_ov.row_dimensions[4].height = 18
    ws_ov.row_dimensions[5].height = 28
    for idx, (lbl, val) in enumerate(kpis, start=1):
        c_lbl = ws_ov.cell(row=4, column=idx, value=lbl)
        c_val = ws_ov.cell(row=5, column=idx, value=val)
        c_lbl.font = f_kpi_lbl
        c_val.font = f_kpi_num
        c_lbl.fill = fill_soft
        c_val.fill = fill_soft
        c_lbl.alignment = al_hdr_center
        c_val.alignment = al_hdr_center
        c_lbl.border = border_data
        c_val.border = border_data
        ws_ov.column_dimensions[get_column_letter(idx)].width = 20

    # Breakdown Table A: Part & Typeface Summary (Row 7)
    ws_ov.cell(row=7, column=1, value="Corpus Breakdown by Dictionary Section & Typeface").font = f_sec_hdr
    hdr_a = ["Category", "Metric", "Count", "Share"]
    for ci, h in enumerate(hdr_a, start=1):
        c = ws_ov.cell(row=8, column=ci, value=h)
        c.font = f_tbl_hdr; c.fill = fill_hdr; c.border = border_hdr; c.alignment = al_hdr
    total_e = max(1, meta["total_entries"])
    rows_a = [
        ("Section", "Part I — Cotgrave (French → English)", meta["part1_fr_en_entries"]),
        ("Section", "Part II — Sherwood (English → French)", meta["part2_en_fr_entries"]),
        ("Orthography", "Entries containing medial long-s (ſ)", meta["long_s_entries"]),
        ("Typeface", "Blackletter / Gothic headwords", meta["blackletter_entries"]),
        ("Structure", "Sub-entries & idiomatic phrases", meta["subentry_idiom_count"]),
        ("Continuations", "Stitched cross-column wraps", meta["cross_column_stitches"]),
        ("Continuations", "Stitched cross-page wraps", meta["cross_page_stitches"]),
        ("Quality Audit", "Leaves passing all Stage-3 gates", meta["audit_passed_leaves"]),
    ]
    for i, (cat, met, cnt) in enumerate(rows_a):
        r = 9 + i
        fl = fill_zebra if i % 2 == 1 else fill_white
        share = f"{(cnt / total_e) * 100:.1f}%" if cat != "Quality Audit" else f"{(cnt / max(1, meta['leaves_transcribed'])) * 100:.1f}%"
        for ci, v in enumerate((cat, met, cnt, share), start=1):
            c = ws_ov.cell(row=r, column=ci, value=v)
            c.fill = fl; c.border = border_data
            c.font = f_mono if ci in (3, 4) else (f_body_bold if ci == 1 else f_body)
            c.alignment = al_right if ci in (3, 4) else al_left

    # Breakdown Table B: Alphabetical Letter Distribution (Col 6..8, Row 7)
    ws_ov.cell(row=7, column=6, value="Entries by Initial Letter").font = f_sec_hdr
    for ci, h in enumerate(["Letter", "Entries", "Share"], start=6):
        c = ws_ov.cell(row=8, column=ci, value=h)
        c.font = f_tbl_hdr; c.fill = fill_hdr; c.border = border_hdr; c.alignment = al_hdr_center
    for i, (ltr, cnt) in enumerate(meta.get("letter_counts", {}).items()):
        r = 9 + i
        fl = fill_zebra if i % 2 == 1 else fill_white
        for ci, v in enumerate((ltr, cnt, f"{(cnt / total_e) * 100:.1f}%"), start=6):
            c = ws_ov.cell(row=r, column=ci, value=v)
            c.fill = fl; c.border = border_data
            c.font = f_mono if ci >= 7 else f_body_bold
            c.alignment = al_center if ci == 6 else al_right

    # Breakdown Table C: Top POS / Gender Markers (Row 19)
    ws_ov.cell(row=19, column=1, value="Top Grammatical / Gender Markers (Part I)").font = f_sec_hdr
    for ci, h in enumerate(["Marker", "Occurrences", "Share of Part I"], start=1):
        c = ws_ov.cell(row=20, column=ci, value=h)
        c.font = f_tbl_hdr; c.fill = fill_hdr; c.border = border_hdr; c.alignment = al_hdr
    p1_den = max(1, meta["part1_fr_en_entries"])
    for i, (pos, cnt) in enumerate(meta.get("pos_top20", [])):
        r = 21 + i
        fl = fill_zebra if i % 2 == 1 else fill_white
        for ci, v in enumerate((clean_excel_str(pos), cnt, f"{(cnt / p1_den) * 100:.1f}%"), start=1):
            c = ws_ov.cell(row=r, column=ci, value=v)
            c.fill = fl; c.border = border_data
            c.font = f_mono if ci >= 2 else f_body_bold
            c.alignment = al_right if ci >= 2 else al_left

    # === Sheet 4: 4_Glossary_&_Idioms ===
    gl_headers = [
        ("Term ID", 18, al_hdr_center),
        ("Category", 24, al_hdr),
        ("Term (1673)", 26, al_hdr),
        ("Normalised", 24, al_hdr),
        ("Part", 14, al_hdr_center),
        ("Count", 9, al_hdr_right),
        ("First Leaf", 11, al_hdr_center),
        ("Definition / Context", 62, al_hdr),
        ("Jump to Entry", 16, al_hdr_center),
    ]
    style_banner(
        ws_gl,
        "1673 FR-EN — HISTORICAL GLOSSARY, OBSOLETE TERMS, PROVERBS & IDIOMS",
        f"{len(glossary):,} curated glossary items with clickable jump-links to source dictionary entries",
        len(gl_headers),
    )
    ws_gl.freeze_panes = "A5"
    ws_gl.row_dimensions[4].height = 24
    for ci, (lbl, w, al) in enumerate(gl_headers, start=1):
        c = ws_gl.cell(row=4, column=ci, value=lbl)
        c.font = f_tbl_hdr; c.fill = fill_hdr; c.border = border_hdr; c.alignment = al
        ws_gl.column_dimensions[get_column_letter(ci)].width = w

    for idx, g in enumerate(glossary):
        r = 5 + idx
        fl = fill_zebra if idx % 2 == 1 else fill_white
        cat_fill = PatternFill("solid", fgColor=CAT_FILLS.get(g["category"], C_WHITE))
        first_eid = (g.get("entry_ids") or [None])[0]
        jump_loc = entry_loc.get(first_eid) if first_eid else None

        vals = [
            g["term_id"],
            g["category"],
            clean_excel_str(g["label"]),
            clean_excel_str(g["normalised"]),
            g["part"],
            g["frequency"],
            g.get("first_leaf_num") or "",
            clean_excel_str(g["definition"]),
            f"→ {first_eid}" if jump_loc else "",
        ]
        for ci, v in enumerate(vals, start=1):
            c = ws_gl.cell(row=r, column=ci, value=v)
            c.fill = cat_fill if ci == 2 else fl
            c.border = border_data
            if ci == 1:
                c.font = f_mono; c.alignment = al_center
            elif ci == 2:
                c.font = f_body_bold; c.alignment = al_left
            elif ci == 3:
                c.font = f_body_bold; c.alignment = al_left
            elif ci in (5, 7):
                c.font = f_mono; c.alignment = al_center
            elif ci == 6:
                c.font = f_mono; c.alignment = al_right
            elif ci == 9 and jump_loc:
                sname, srow = jump_loc
                c.hyperlink = f"#'{sname}'!A{srow}"
                c.font = f_link; c.alignment = al_center
            else:
                c.font = f_body; c.alignment = al_left

    add_excel_table(ws_gl, "TblGlossary", 4, 4 + len(glossary), len(gl_headers))

    # === Sheet 5: 5_Cross_References ===
    xr_headers = [
        ("XRef ID", 10, al_hdr_center),
        ("Source Entry", 16, al_hdr_center),
        ("Source Leaf", 12, al_hdr_right),
        ("Source Headword", 26, al_hdr),
        ("Part", 18, al_hdr_center),
        ("Referenced Target Lemma", 28, al_hdr),
        ("Resolved Entry", 18, al_hdr_center),
    ]
    style_banner(
        ws_xr,
        "1673 FR-EN — INTERNAL CROSS-REFERENCE NETWORK (SEE / LOOK / VOYEZ)",
        f"{len(xrefs):,} normalized relational cross-references ready for PivotTables and jump navigation",
        len(xr_headers),
    )
    ws_xr.freeze_panes = "A5"
    ws_xr.row_dimensions[4].height = 24
    for ci, (lbl, w, al) in enumerate(xr_headers, start=1):
        c = ws_xr.cell(row=4, column=ci, value=lbl)
        c.font = f_tbl_hdr; c.fill = fill_hdr; c.border = border_hdr; c.alignment = al
        ws_xr.column_dimensions[get_column_letter(ci)].width = w

    for idx, x in enumerate(xrefs):
        r = 5 + idx
        fl = fill_zebra if idx % 2 == 1 else fill_white
        src_loc = entry_loc.get(x["source_entry_id"])
        res_loc = entry_loc.get(x["resolved_entry_id"]) if x.get("resolved_entry_id") else None
        vals = [
            x["xref_id"],
            x["source_entry_id"],
            x["source_leaf_num"],
            clean_excel_str(x["source_headword"]),
            x["part"],
            clean_excel_str(x["target_headword"]),
            x.get("resolved_entry_id") or "(Variant / external)",
        ]
        for ci, v in enumerate(vals, start=1):
            c = ws_xr.cell(row=r, column=ci, value=v)
            c.fill = fl; c.border = border_data
            if ci == 1:
                c.font = f_mono; c.alignment = al_center
            elif ci == 2 and src_loc:
                c.hyperlink = f"#'{src_loc[0]}'!A{src_loc[1]}"
                c.font = f_link; c.alignment = al_center
            elif ci == 3:
                c.font = f_mono; c.alignment = al_right
            elif ci == 6:
                c.font = f_body_bold; c.alignment = al_left
            elif ci == 7 and res_loc:
                c.hyperlink = f"#'{res_loc[0]}'!A{res_loc[1]}"
                c.font = f_link; c.alignment = al_center
            else:
                c.font = f_body_muted if ci in (5, 7) else f_body
                c.alignment = al_center if ci in (5, 7) else al_left

    add_excel_table(ws_xr, "TblCrossRefs", 4, 4 + len(xrefs), len(xr_headers))

    # === Sheet 6: 6_Leaf_Register_&_QA ===
    lf_headers = [
        ("Leaf #", 10, al_hdr_right),
        ("Part", 18, al_hdr_center),
        ("Layout Type", 24, al_hdr),
        ("Running Headers", 20, al_hdr_center),
        ("Signature", 12, al_hdr_center),
        ("Catchword", 16, al_hdr),
        ("Entries", 10, al_hdr_right),
        ("Vision Lines", 13, al_hdr_right),
        ("OCR Lines", 12, al_hdr_right),
        ("Line Delta", 11, al_hdr_right),
        ("OCR Pass", 14, al_hdr_center),
        ("Audit QA", 12, al_hdr_center),
        ("Jump to First Entry", 18, al_hdr_center),
        ("Archive Scan", 16, al_hdr_center),
    ]
    style_banner(
        ws_lf,
        "1673 FR-EN — LEAF PROVENANCE REGISTER & QUALITY-GATE AUDIT",
        f"{len(leaves):,} digitized 800-PPI leaves with running headers, signatures, catchwords, Apple Vision verification, and Archive.org links",
        len(lf_headers),
    )
    ws_lf.freeze_panes = "A5"
    ws_lf.row_dimensions[4].height = 24
    for ci, (lbl, w, al) in enumerate(lf_headers, start=1):
        c = ws_lf.cell(row=4, column=ci, value=lbl)
        c.font = f_tbl_hdr; c.fill = fill_hdr; c.border = border_hdr; c.alignment = al
        ws_lf.column_dimensions[get_column_letter(ci)].width = w

    for idx, l in enumerate(leaves):
        r = 5 + idx
        fl = fill_zebra if idx % 2 == 1 else fill_white
        vl = l.get("vision_lines_total") or 0
        rl = l.get("reported_lines_total") or 0
        delta = rl - vl if (vl and rl) else 0
        jloc = leaf_first_loc.get(l["leaf_num"])
        src_url = l.get("source_url") or ""
        vals = [
            l["leaf_num"],
            l["part"],
            l["layout_type"],
            " | ".join(l.get("running_headers") or []),
            clean_excel_str(l.get("signature") or ""),
            clean_excel_str(l.get("catchword") or ""),
            l["entry_count"],
            vl,
            rl,
            delta,
            l.get("source_pass", "pass1"),
            "PASS" if l.get("audit_passed") else "FLAGGED",
            f"→ Leaf {l['leaf_num']:04d}" if jloc else "",
            f"Archive n{l['leaf_num']} ↗" if src_url else "",
        ]
        for ci, v in enumerate(vals, start=1):
            c = ws_lf.cell(row=r, column=ci, value=v)
            c.fill = fill_ok if (ci == 12 and v == "PASS") else fl
            c.border = border_data
            if ci in (1, 7, 8, 9, 10):
                c.font = f_mono; c.alignment = al_right
            elif ci in (2, 4, 5, 11, 12):
                c.font = f_body_bold if ci in (4, 12) else f_body_muted
                c.alignment = al_center
            elif ci == 13 and jloc:
                c.hyperlink = f"#'{jloc[0]}'!A{jloc[1]}"
                c.font = f_link; c.alignment = al_center
            elif ci == 14 and src_url:
                c.hyperlink = src_url
                c.font = f_link; c.alignment = al_center
            else:
                c.font = f_body; c.alignment = al_left

    add_excel_table(ws_lf, "TblLeafRegister", 4, 4 + len(leaves), len(lf_headers))

    out_xlsx.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(out_xlsx))
    return {
        "xlsx_path": str(out_xlsx),
        "size_kb": round(out_xlsx.stat().st_size / 1024, 1),
        "sheets": wb.sheetnames,
        "part1_rows": len(part1),
        "part2_rows": len(part2),
        "glossary_rows": len(glossary),
        "xref_rows": len(xrefs),
        "leaf_rows": len(leaves),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Build 6-sheet 1673 FR-EN.xlsx workbook.")
    parser.add_argument("--corpus-json", type=Path, default=EXPORTS_DIR / "1673_FR-EN.json")
    parser.add_argument("--out", type=Path, default=EXPORTS_DIR / XLSX_FILENAME)
    args = parser.parse_args()
    res = build_workbook(args.corpus_json, args.out)
    # Also mirror into dist/data/ just like Taronga Hallstrom
    mirror = DATA_DIR / XLSX_FILENAME
    mirror.parent.mkdir(parents=True, exist_ok=True)
    mirror.write_bytes(args.out.read_bytes())
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
