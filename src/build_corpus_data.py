#!/usr/bin/env python3
"""
Canonical Corpus Builder for 1673 FR-EN (Randle Cotgrave & Robert Sherwood, 1673).

Reads validated OCR leaf JSONs (preferring Pass-2 verified outputs, falling back to Pass-1),
stitches cross-column and cross-page continuations, extracts cross-references & historical
glossary terms, and builds:
  1. SQLite 3 database with FTS5 full-text search:  dist/Data exports/1673_FR-EN.sqlite
  2. Canonical structured JSON corpus:              dist/Data exports/1673_FR-EN.json
  3. Standalone Python glossary module + CLI:       dist/Data exports/cotgrave_1673_glossary.py
  4. Flat UTF-8 CSV tables:                         dist/Data exports/csv/*.csv
  5. Diplomatic plain-text exports:                 dist/Data exports/text/*.txt
  6. Mirror JSON metadata for XLSX & HTML builders: dist/data/
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import re
import sqlite3
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from stage2_transcribe import join_continuation

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_LEAVES_DIR = PROJECT_ROOT / "data" / "leaves"
TILES_DIR = PROJECT_ROOT / "work" / "tiles"
PASS1_LEAVES_DIR = PROJECT_ROOT / "output" / "leaves"
VERIFIED_DIR = PROJECT_ROOT / "output" / "verified"
AUDIT_DIR = PROJECT_ROOT / "work" / "audit"
DIST_DIR = PROJECT_ROOT / "dist"
ARCHIVE_BASE_URL = "https://archive.org/details/bim_early-english-books-1641-1700_a-french-and-english-dic_cotgrave-randle_1673"

# Editorial & grammatical abbreviations reference glossary for 1673 Cotgrave & Sherwood
EDITORIAL_GLOSSARY = [
    ("pos:m.", "Grammar & Editorial", ": m.", "Masculine noun or masculine adjective form in Part I (Cotgrave French -> English)."),
    ("pos:f.", "Grammar & Editorial", ": f.", "Feminine noun or feminine adjective form in Part I (Cotgrave French -> English)."),
    ("pos:m.ée:f.", "Grammar & Editorial", ": m. ée : f.", "Participial adjective showing masculine (-é) and feminine (-ée) inflectional endings."),
    ("pos:m.iue:f.", "Grammar & Editorial", ": m. iue : f.", "Adjective showing 17th-century masculine (-if) and feminine (-iue / -ive) endings."),
    ("pos:m.ante:f.", "Grammar & Editorial", ": m. ante : f.", "Present-participial adjective showing masculine (-ant) and feminine (-ante) endings."),
    ("marker:dagger", "Grammar & Editorial", "† (Obsolete Dagger)", "Cotgrave's editorial dagger marking archaic, obsolete, or provincial French words already passing out of standard usage by 1673."),
    ("marker:prov", "Grammar & Editorial", "Prov. (Proverb)", "Early modern French or English proverb, adage, or proverbial saying cited with its bilingual equivalent."),
    ("marker:long_s", "Grammar & Editorial", "ſ (Medial Long-s)", "17th-century typographic medial/initial long-s (U+017F), distinct from 'f' and terminal short 's'. Automatically folded to 's' in search."),
    ("marker:blackletter", "Grammar & Editorial", "Blackletter Headword", "Part II (Sherwood English -> French) prints the core English lemma in 17th-century Gothic/Blackletter while surrounding particles (A, An, To, The) stay Roman and French glosses are Italic."),
    ("marker:voyez", "Grammar & Editorial", "Voyez / See / Look", "Internal dictionary cross-reference directing the reader to a cognate, preferred spelling, or primary lemma."),
]

XREF_PATTERNS = [
    re.compile(r"\b(?:See|Look|Voyez)\s+([A-ZÀ-Ý][A-Za-zſÀ-ÿ'’\-]+(?:\s+[A-Za-zſÀ-ÿ'’\-]+){0,2})"),
    re.compile(r"\bas\s+([A-ZÀ-Ý][A-Za-zſÀ-ÿ'’\-]+(?:\s+[A-Za-zſÀ-ÿ'’\-]+){0,2})\."),
    re.compile(r"\bComme\s+([A-ZÀ-Ý][A-Za-zſÀ-ÿ'’\-]+(?:\s+[A-Za-zſÀ-ÿ'’\-]+){0,2})"),
]

LEADING_PARTICLE_RE = re.compile(
    r"^(?:[†*]+\s*)?(?:(?:to\s+be\s+|to\s+become\s+|to\s+make\s+|to\s+|an\s+|a\s+|the\s+|la\s+|le\s+|les\s+|l'|un\s+|une\s+|vn\s+|vne\s+))+",
    re.IGNORECASE,
)


def fold_early_modern(text: str) -> str:
    """Fold 17th-century orthography (ſ->s, æ->ae, œ->oe, accents, u/v, i/j) for search."""
    if not text:
        return ""
    s = (
        text.replace("ſ", "s")
        .replace("ß", "ss")
        .replace("æ", "ae")
        .replace("œ", "oe")
        .replace("Æ", "AE")
        .replace("Œ", "OE")
    )
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = s.lower()
    return s


def alpha_key(text: str) -> str:
    s = fold_early_modern(LEADING_PARTICLE_RE.sub("", (text or "").strip()))
    s = s.replace("j", "i").replace("v", "u")
    return re.sub(r"[^a-z]", "", s)


def modernise_s(text: str) -> str:
    return (text or "").replace("ſ", "s")


def detect_proverb(raw_entry: str, gloss: str) -> bool:
    blob = f"{raw_entry} {gloss}"
    return bool(re.search(r"\bProv\s*\.", blob))


def extract_xrefs(entry: Dict[str, Any]) -> List[str]:
    found: List[str] = []
    seen = set()
    for xr in entry.get("cross_references") or []:
        cleaned = str(xr).strip(" .,;:")
        if cleaned and cleaned.lower() not in seen:
            seen.add(cleaned.lower())
            found.append(cleaned)
    text = f"{entry.get('raw_entry', '')} {entry.get('target_gloss', '')}"
    for pat in XREF_PATTERNS:
        for m in pat.finditer(text):
            cand = m.group(1).strip(" .,;:")
            if len(cand) >= 3 and cand.lower() not in seen and cand.lower() not in {"the", "and", "for", "with"}:
                seen.add(cand.lower())
                found.append(cand)
    return found


def load_all_leaves() -> List[Dict[str, Any]]:
    # Prefer canonical standalone `data/leaves/` when present; otherwise read pipeline `output/`
    use_canonical = DATA_LEAVES_DIR.exists() and any(DATA_LEAVES_DIR.glob("leaf_[0-9][0-9][0-9][0-9].json"))
    leaf_nums = set()
    if use_canonical:
        for p in DATA_LEAVES_DIR.glob("leaf_[0-9][0-9][0-9][0-9].json"):
            leaf_nums.add(int(p.stem.split("_")[1]))
    else:
        for d in (PASS1_LEAVES_DIR, VERIFIED_DIR):
            if d.exists():
                for p in d.glob("leaf_[0-9][0-9][0-9][0-9].json"):
                    leaf_nums.add(int(p.stem.split("_")[1]))

    leaves_out = []
    for num in sorted(leaf_nums):
        if use_canonical:
            src = DATA_LEAVES_DIR / f"leaf_{num:04d}.json"
            data = json.loads(src.read_text(encoding="utf-8"))
            meta_blk = data.get("_meta") or {}
            data["_source_pass"] = meta_blk.get("source_pass", "pass1")
            data["_audit_passed"] = bool(meta_blk.get("audit_passed", True))
            data["_catchword_ok"] = meta_blk.get("catchword_ok")
            data["_source_url"] = meta_blk.get("source_url") or f"{ARCHIVE_BASE_URL}/page/n{num}/mode/1up"
            data["_layout"] = {
                "width": meta_blk.get("width"),
                "height": meta_blk.get("height"),
                "deskew_deg": meta_blk.get("deskew_deg"),
                "frame": meta_blk.get("frame"),
                "vision_col_lines": meta_blk.get("vision_col_lines") or [],
                "vision_col_details": {},
            }
        else:
            vp = VERIFIED_DIR / f"leaf_{num:04d}.json"
            pp = PASS1_LEAVES_DIR / f"leaf_{num:04d}.json"
            src = vp if vp.exists() else pp
            data = json.loads(src.read_text(encoding="utf-8"))
            data["_source_pass"] = "pass2_verified" if src == vp else "pass1"
            data["_source_url"] = f"{ARCHIVE_BASE_URL}/page/n{num}/mode/1up"

            # Attach Stage 1 layout metadata (frame, Vision line counts) if present
            lp = TILES_DIR / f"leaf_{num:04d}" / "layout.json"
            if lp.exists():
                layout = json.loads(lp.read_text(encoding="utf-8"))
                data["_layout"] = {
                    "width": layout.get("width"),
                    "height": layout.get("height"),
                    "deskew_deg": layout.get("applied_deskew_deg"),
                    "frame": layout.get("frame"),
                    "vision_col_lines": [
                        c.get("vision_summary", {}).get("dedup_line_count", 0)
                        for c in layout.get("columns", [])
                    ],
                    "vision_col_details": {
                        int(c["col_index"]): c.get("vision_summary", {}).get("lines", [])
                        for c in layout.get("columns", [])
                    },
                }
            else:
                data["_layout"] = {}

            ap = AUDIT_DIR / f"audit_leaf_{num:04d}.json"
            if ap.exists():
                audit = json.loads(ap.read_text(encoding="utf-8"))
                data["_audit_passed"] = bool(audit.get("passed", True))
                data["_catchword_ok"] = (
                    audit["catchword_check"]["passed"] if audit.get("catchword_check") else None
                )
            else:
                data["_audit_passed"] = True
                data["_catchword_ok"] = None

        leaves_out.append(data)
    return leaves_out


def _line_match_score(entry_raw: str, headword: str, target_gloss: str, vision_line_text: str) -> float:
    """Fuzzy token-prefix similarity matching BOTH headword and italic gloss against an Apple Vision line."""
    vt = fold_early_modern(vision_line_text)
    if not vt:
        return 0.0
    opening = fold_early_modern((entry_raw or "")[:48])
    hw = fold_early_modern(headword or "")
    gloss_open = fold_early_modern((target_gloss or "")[:36])
    v_tokens = [t for t in re.findall(r"[a-z]+", vt) if len(t) >= 2]
    o_tokens = [t for t in re.findall(r"[a-z]+", opening) if len(t) >= 2]
    g_tokens = [t for t in re.findall(r"[a-z]+", gloss_open) if len(t) >= 3]
    if not v_tokens or not o_tokens:
        return 0.0
    hw_tokens = [t for t in re.findall(r"[a-z]+", hw) if len(t) >= 3]
    score = 0.0
    if hw_tokens:
        first_hw = hw_tokens[0]
        if vt.startswith(first_hw[: min(5, len(first_hw))]):
            score += 0.50
        elif first_hw[: min(5, len(first_hw))] in vt[:24]:
            score += 0.30
    # Italic gloss matching is critical for Part II Blackletter lines where Vision reads italic cleanly
    v_set = set(t[:5] for t in v_tokens[:8])
    if g_tokens:
        g_set = set(t[:5] for t in g_tokens[:3])
        if g_set:
            score += 0.45 * (len(v_set & g_set) / float(len(g_set)))
    o_set = set(t[:5] for t in o_tokens[:5])
    if o_set:
        score += 0.35 * (len(v_set & o_set) / float(len(o_set)))
    return min(1.0, score)


def align_column_entry_y_spans(
    col_entries: List[Dict[str, Any]],
    leading_cont: Optional[str],
    vis_lines: List[Dict[str, Any]],
    page_height: int,
    frame: Optional[Dict[str, Any]],
    signature: Optional[str] = None,
    catchword: Optional[str] = None,
    col_index: int = 1,
) -> List[Optional[List[int]]]:
    """
    Compute exact [y0, y1] (0..1000 normalized page coordinates) for every entry in a column
    by monotonically aligning entry openings to Apple Vision deduplicated line anchors.
    """
    n = len(col_entries)
    if n == 0 or not page_height:
        return [None] * n

    # Filter out trailing signature/catchword line on col 3 if present
    lines = list(vis_lines)
    if col_index == 3 and len(lines) > n and (signature or catchword):
        last_txt = fold_early_modern(lines[-1].get("anchor_text", ""))
        sig_f = fold_early_modern(signature or "")
        cw_f = fold_early_modern(catchword or "")
        if (cw_f and cw_f[:4] in last_txt) or (sig_f and len(sig_f) >= 2 and sig_f in last_txt):
            lines = lines[:-1]

    # Fallback purely proportional within frame if Vision lines unavailable
    if len(lines) < 3:
        if not frame:
            return [None] * n
        y_top = frame["y_header_bot"]
        y_bot = frame["y_frame_bot"]
        weights = [max(1.0, len(e.get("raw_entry", "")) / 41.0) for e in col_entries]
        lead_w = max(0.0, len(leading_cont or "") / 41.0)
        tot = lead_w + sum(weights)
        acc = lead_w
        out = []
        for w in weights:
            y0 = int(round(((y_top + (acc / tot) * (y_bot - y_top)) / page_height) * 1000))
            acc += w
            y1 = int(round(((y_top + (acc / tot) * (y_bot - y_top)) / page_height) * 1000))
            out.append([max(0, y0), min(1000, max(y0 + 6, y1))])
        return out

    L = len(lines)
    # Estimate expected starting line index for each entry via character weights
    weights = [max(1.0, len(e.get("raw_entry", "")) / 41.5) for e in col_entries]
    lead_w = max(0.0, len(leading_cont or "") / 41.5)
    tot_w = max(1.0, lead_w + sum(weights))
    exp_starts = []
    acc = lead_w
    for w in weights:
        exp_starts.append((acc / tot_w) * L)
        acc += w

    # Pass 1: Find high-confidence monotonic anchor snaps
    snapped: List[Optional[int]] = [None] * n
    min_allowed = 0 if not leading_cont else max(1, int(round((lead_w / tot_w) * L)) - 1)
    for i, e in enumerate(col_entries):
        exp_i = int(round(exp_starts[i]))
        lo = max(min_allowed, exp_i - 8)
        hi = min(L - 1, exp_i + 8)
        best_j = -1
        best_sc = 0.0
        for j in range(lo, hi + 1):
            sc = _line_match_score(
                e.get("raw_entry", ""),
                e.get("headword_normalised") or e.get("headword_as_printed") or "",
                e.get("target_gloss_modernised") or e.get("target_gloss") or "",
                lines[j].get("anchor_text", ""),
            )
            # Slight proximity tie-breaker toward expected line
            sc_adj = sc - 0.012 * abs(j - exp_i)
            if sc >= 0.40 and sc_adj > best_sc:
                best_sc = sc_adj
                best_j = j
        if best_j >= 0:
            snapped[i] = best_j
            min_allowed = best_j + 1

    # Pass 2: Interpolate any unsnapped entries monotonically between nearest snapped neighbors
    starts: List[int] = [0] * n
    for i in range(n):
        if snapped[i] is not None:
            starts[i] = snapped[i]
            continue
        prev_i = next((k for k in range(i - 1, -1, -1) if snapped[k] is not None), None)
        next_i = next((k for k in range(i + 1, n) if snapped[k] is not None), None)
        if prev_i is not None and next_i is not None:
            span_w = max(0.1, exp_starts[next_i] - exp_starts[prev_i])
            frac = (exp_starts[i] - exp_starts[prev_i]) / span_w
            est = snapped[prev_i] + frac * (snapped[next_i] - snapped[prev_i])
            starts[i] = max(snapped[prev_i] + 1, min(snapped[next_i] - 1, int(round(est))))
        elif prev_i is not None:
            delta = exp_starts[i] - exp_starts[prev_i]
            starts[i] = min(L - 1, max(snapped[prev_i] + 1, int(round(snapped[prev_i] + delta))))
        elif next_i is not None:
            delta = exp_starts[next_i] - exp_starts[i]
            starts[i] = max(0, min(snapped[next_i] - 1, int(round(snapped[next_i] - delta))))
        else:
            starts[i] = max(0, min(L - 1, int(round(exp_starts[i]))))

    # Enforce strict non-decreasing order
    for i in range(1, n):
        if starts[i] < starts[i - 1]:
            starts[i] = starts[i - 1]

    spans: List[Optional[List[int]]] = []
    for i in range(n):
        s_idx = max(0, min(L - 1, starts[i]))
        if i + 1 < n:
            raw_e_idx = max(s_idx, min(L - 1, starts[i + 1] - 1))
        else:
            raw_e_idx = L - 1
        # Clamp end line by actual entry character length so a 1-line entry (e.g. "Addicted. Addonné.")
        # never swallows the next entry's line when an adjacent Blackletter line didn't snap.
        raw_len = len((col_entries[i].get("raw_entry") or "").strip())
        max_lines = 1 if raw_len <= 36 else max(2, int((raw_len + 33) // 34))
        e_idx = min(raw_e_idx, s_idx + max_lines - 1)
        y_px_top = max(0.0, float(lines[s_idx]["page_y_top"]) - 4.0)
        y_px_bot = min(float(page_height), float(lines[e_idx]["page_y_bot"]) + 4.0)
        y0 = int(round((y_px_top / float(page_height)) * 1000.0))
        y1 = int(round((y_px_bot / float(page_height)) * 1000.0))
        spans.append([max(0, y0), min(1000, max(y0 + 5, y1))])
    return spans


def build_canonical_records(raw_leaves: List[Dict[str, Any]]) -> Dict[str, Any]:
    leaves_register: List[Dict[str, Any]] = []
    entries: List[Dict[str, Any]] = []
    cross_refs: List[Dict[str, Any]] = []

    pending_entry: Optional[Dict[str, Any]] = None
    cross_col_stitches = 0
    cross_page_stitches = 0

    for leaf in raw_leaves:
        lnum = int(leaf["leaf_num"])
        layout_type = leaf.get("layout_type", "three_column_dictionary")
        part = leaf.get("part", "french_to_english")
        headers = leaf.get("running_headers") or []
        sig = leaf.get("signature")
        catchword = leaf.get("catchword")
        lmeta = leaf.get("_layout", {})
        vis_cols = lmeta.get("vision_col_lines") or [0, 0, 0]

        rep_cols = []
        leaf_entry_count = 0

        if layout_type != "three_column_dictionary":
            if pending_entry is not None:
                entries.append(pending_entry)
                pending_entry = None
            leaves_register.append({
                "leaf_num": lnum,
                "part": part,
                "layout_type": layout_type,
                "running_headers": headers,
                "signature": sig,
                "catchword": catchword,
                "entry_count": 0,
                "vision_lines": vis_cols,
                "reported_lines": [],
                "source_pass": leaf.get("_source_pass", "pass1"),
                "audit_passed": leaf.get("_audit_passed", True),
                "catchword_ok": leaf.get("_catchword_ok"),
                "frame": lmeta.get("frame"),
                "width": lmeta.get("width"),
                "height": lmeta.get("height"),
                "scan_webp": f"images/leaves/leaf_{lnum:04d}.webp",
                "source_url": leaf.get("_source_url") or f"{ARCHIVE_BASE_URL}/page/n{lnum}/mode/1up",
                "full_text": leaf.get("full_text", ""),
            })
            continue

        for col in sorted(leaf.get("columns", []), key=lambda c: c["col_index"]):
            cidx = int(col["col_index"])
            hdr = col.get("header") or (headers[cidx - 1] if cidx - 1 < len(headers) else "")
            rep_cols.append(int(col.get("printed_line_count") or 0))
            cont = col.get("leading_continuation_text")

            if cont and pending_entry is not None:
                pending_entry["raw_entry"] = join_continuation(pending_entry["raw_entry"], cont)
                pending_entry["target_gloss"] = join_continuation(pending_entry["target_gloss"], cont)
                pending_entry["continued_on_leaf"] = lnum
                pending_entry["continued_on_col"] = cidx
                if pending_entry["leaf_num"] == lnum:
                    cross_col_stitches += 1
                else:
                    cross_page_stitches += 1
                entries.append(pending_entry)
                pending_entry = None
            elif pending_entry is not None:
                entries.append(pending_entry)
                pending_entry = None

            col_entries = col.get("entries", [])
            trailing = bool(col.get("trailing_incomplete_entry", False))
            leaf_entry_count += len(col_entries)

            col_vis_lines = (lmeta.get("vision_col_details") or {}).get(cidx, [])
            col_y_spans = align_column_entry_y_spans(
                col_entries=col_entries,
                leading_cont=cont,
                vis_lines=col_vis_lines,
                page_height=int(lmeta.get("height") or 0),
                frame=lmeta.get("frame"),
                signature=sig,
                catchword=catchword,
                col_index=cidx,
            )

            for seq, ent in enumerate(col_entries, start=1):
                eid = f"L{lnum:04d}-C{cidx}-{seq:03d}"
                y_span = ent.get("y_span") if isinstance(ent.get("y_span"), list) else (
                    col_y_spans[seq - 1] if seq - 1 < len(col_y_spans) else None
                )
                raw_e = (ent.get("raw_entry") or "").strip()
                hw_p = (ent.get("headword_as_printed") or "").strip()
                hw_n = (ent.get("headword_normalised") or modernise_s(hw_p)).strip()
                gloss = (ent.get("target_gloss") or "").strip()
                is_dag = bool(ent.get("is_obsolete_dagger")) or ("†" in raw_e[:6]) or ("†" in hw_p)
                is_sub = bool(ent.get("is_subentry_or_idiom"))
                is_prov = detect_proverb(raw_e, gloss)
                xref_list = extract_xrefs(ent)
                letter_bucket = (alpha_key(hw_n) or alpha_key(hw_p) or "#")[0].upper()

                rec = {
                    "entry_id": eid,
                    "leaf_num": lnum,
                    "col_index": cidx,
                    "seq_in_col": seq,
                    "part": part,
                    "direction": "FR→EN" if part == "french_to_english" else ("EN→FR" if part == "english_to_french" else part),
                    "header": hdr,
                    "letter": letter_bucket,
                    "headword_as_printed": hw_p,
                    "headword_normalised": hw_n,
                    "headword_folded": fold_early_modern(hw_n),
                    "alpha_key": alpha_key(hw_n),
                    "headword_typeface": (ent.get("headword_typeface") or "roman").lower(),
                    "pos_or_gender": ent.get("pos_or_gender"),
                    "is_obsolete_dagger": is_dag,
                    "is_proverb": is_prov,
                    "is_subentry_or_idiom": is_sub,
                    "parent_headword": ent.get("parent_headword"),
                    "raw_entry": raw_e,
                    "raw_modernised": modernise_s(raw_e),
                    "target_gloss": gloss,
                    "target_gloss_modernised": modernise_s(gloss),
                    "cross_references": xref_list,
                    "continued_on_leaf": None,
                    "continued_on_col": None,
                    "y_span": y_span,
                }

                if seq == len(col_entries) and trailing:
                    pending_entry = rec
                else:
                    entries.append(rec)

        leaves_register.append({
            "leaf_num": lnum,
            "part": part,
            "layout_type": layout_type,
            "running_headers": headers,
            "signature": sig,
            "catchword": catchword,
            "entry_count": leaf_entry_count,
            "vision_lines": vis_cols,
            "reported_lines": rep_cols,
            "vision_lines_total": sum(vis_cols),
            "reported_lines_total": sum(rep_cols),
            "source_pass": leaf.get("_source_pass", "pass1"),
            "audit_passed": leaf.get("_audit_passed", True),
            "catchword_ok": leaf.get("_catchword_ok"),
            "frame": lmeta.get("frame"),
            "width": lmeta.get("width"),
            "height": lmeta.get("height"),
            "scan_webp": f"images/leaves/leaf_{lnum:04d}.webp",
            "source_url": leaf.get("_source_url") or f"{ARCHIVE_BASE_URL}/page/n{lnum}/mode/1up",
        })

    if pending_entry is not None:
        entries.append(pending_entry)

    # Index headwords for cross-reference resolution
    hw_lookup: Dict[str, str] = {}
    for e in entries:
        ak = e["alpha_key"]
        if ak and ak not in hw_lookup:
            hw_lookup[ak] = e["entry_id"]

    # Build normalized cross-reference bridge
    xref_id = 0
    xref_targets: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for e in entries:
        for target in e["cross_references"]:
            xref_id += 1
            t_fold = fold_early_modern(target)
            t_key = alpha_key(target)
            resolved_id = hw_lookup.get(t_key)
            xr_rec = {
                "xref_id": xref_id,
                "source_entry_id": e["entry_id"],
                "source_leaf_num": e["leaf_num"],
                "source_headword": e["headword_normalised"] or e["headword_as_printed"],
                "part": e["part"],
                "target_headword": target,
                "target_folded": t_fold,
                "resolved_entry_id": resolved_id,
            }
            cross_refs.append(xr_rec)
            hub_key = t_key or t_fold or target.lower()
            xref_targets[hub_key].append(xr_rec)

    # Build curated historical & lexicographical glossary
    glossary: List[Dict[str, Any]] = []

    # 1. Editorial & grammatical conventions
    part1_count = sum(1 for e in entries if e["part"] == "french_to_english")
    part2_count = sum(1 for e in entries if e["part"] == "english_to_french")
    pos_counts = Counter((e.get("pos_or_gender") or "").strip() for e in entries if e.get("pos_or_gender"))

    for key, cat, label, desc in EDITORIAL_GLOSSARY:
        hits = 0
        if key == "pos:m.":
            hits = sum(v for k, v in pos_counts.items() if k in ("m.", "m"))
        elif key == "pos:f.":
            hits = sum(v for k, v in pos_counts.items() if k in ("f.", "f"))
        elif key == "pos:m.ée:f.":
            hits = sum(v for k, v in pos_counts.items() if "ée" in k)
        elif key == "pos:m.iue:f.":
            hits = sum(v for k, v in pos_counts.items() if "iue" in k or "ive" in k)
        elif key == "pos:m.ante:f.":
            hits = sum(v for k, v in pos_counts.items() if "ante" in k)
        elif key == "marker:dagger":
            hits = sum(1 for e in entries if e["is_obsolete_dagger"])
        elif key == "marker:prov":
            hits = sum(1 for e in entries if e["is_proverb"])
        elif key == "marker:long_s":
            hits = sum(1 for e in entries if "ſ" in e["raw_entry"])
        elif key == "marker:blackletter":
            hits = sum(1 for e in entries if e["headword_typeface"] == "blackletter")
        elif key == "marker:voyez":
            hits = len(cross_refs)
        glossary.append({
            "term_id": key,
            "category": cat,
            "label": label,
            "normalised": modernise_s(label),
            "part": "both",
            "frequency": hits,
            "definition": desc,
            "first_leaf_num": leaves_register[0]["leaf_num"] if leaves_register else None,
            "entry_ids": [],
        })

    # 2. Obsolete (†) terms
    for e in entries:
        if e["is_obsolete_dagger"]:
            glossary.append({
                "term_id": f"obs:{e['entry_id']}",
                "category": "Obsolete (†)",
                "label": e["headword_as_printed"],
                "normalised": e["headword_normalised"],
                "part": e["part"],
                "frequency": 1,
                "definition": e["target_gloss"],
                "first_leaf_num": e["leaf_num"],
                "entry_ids": [e["entry_id"]],
            })

    # 3. 17th-Century Proverbs (Prov.)
    for e in entries:
        if e["is_proverb"]:
            glossary.append({
                "term_id": f"prov:{e['entry_id']}",
                "category": "Proverb (Prov.)",
                "label": e["headword_as_printed"],
                "normalised": e["headword_normalised"],
                "part": e["part"],
                "frequency": 1,
                "definition": e["raw_entry"],
                "first_leaf_num": e["leaf_num"],
                "entry_ids": [e["entry_id"]],
            })

    # 4. Cross-Reference Hubs
    for hub_key, xlist in sorted(xref_targets.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        display_target = xlist[0]["target_headword"]
        glossary.append({
            "term_id": f"xref:{hub_key}",
            "category": "Cross-Reference Target",
            "label": display_target,
            "normalised": modernise_s(display_target),
            "part": xlist[0]["part"],
            "frequency": len(xlist),
            "definition": f"Referenced by {len(xlist)} entr{'y' if len(xlist)==1 else 'ies'}: "
            + ", ".join(x["source_headword"] for x in xlist[:6]),
            "first_leaf_num": xlist[0]["source_leaf_num"],
            "entry_ids": [x["source_entry_id"] for x in xlist],
        })

    # 5. Multi-word Idioms & Sub-entries (sample up to 2,500 most salient or all if smaller)
    for e in entries:
        if e["is_subentry_or_idiom"] and not e["is_proverb"]:
            glossary.append({
                "term_id": f"idiom:{e['entry_id']}",
                "category": "Idiom & Sub-entry",
                "label": e["headword_as_printed"],
                "normalised": e["headword_normalised"],
                "part": e["part"],
                "frequency": 1,
                "definition": f"[Under {e['parent_headword'] or 'headword'}] {e['target_gloss']}",
                "first_leaf_num": e["leaf_num"],
                "entry_ids": [e["entry_id"]],
            })

    stats = {
        "edition": "Randle Cotgrave & Robert Sherwood, A French and English Dictionary (London, 1673)",
        "source_archive": "https://archive.org/details/bim_early-english-books-1641-1700_a-french-and-english-dic_cotgrave-randle_1673",
        "built_at_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "total_leaves_in_edition": 815,
        "leaves_transcribed": len(leaves_register),
        "total_entries": len(entries),
        "part1_fr_en_entries": part1_count,
        "part2_en_fr_entries": part2_count,
        "obsolete_dagger_count": sum(1 for e in entries if e["is_obsolete_dagger"]),
        "proverb_count": sum(1 for e in entries if e["is_proverb"]),
        "subentry_idiom_count": sum(1 for e in entries if e["is_subentry_or_idiom"]),
        "blackletter_entries": sum(1 for e in entries if e["headword_typeface"] == "blackletter"),
        "long_s_entries": sum(1 for e in entries if "ſ" in e["raw_entry"]),
        "cross_references_count": len(cross_refs),
        "glossary_terms_count": len(glossary),
        "cross_column_stitches": cross_col_stitches,
        "cross_page_stitches": cross_page_stitches,
        "audit_passed_leaves": sum(1 for l in leaves_register if l["audit_passed"]),
        "letter_counts": dict(sorted(Counter(e["letter"] for e in entries).items())),
        "typeface_counts": dict(sorted(Counter(e["headword_typeface"] for e in entries).items())),
        "pos_top20": pos_counts.most_common(20),
    }

    return {
        "metadata": stats,
        "leaves": leaves_register,
        "entries": entries,
        "cross_references": cross_refs,
        "glossary": glossary,
    }


def write_sqlite(corpus: Dict[str, Any], db_path: Path) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()

    conn = sqlite3.connect(str(db_path))
    cur = conn.cursor()
    cur.executescript(
        """
        PRAGMA journal_mode = WAL;
        PRAGMA synchronous = NORMAL;

        CREATE TABLE metadata (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );

        CREATE TABLE leaves (
            leaf_num INTEGER PRIMARY KEY,
            part TEXT NOT NULL,
            layout_type TEXT NOT NULL,
            hdr1 TEXT,
            hdr2 TEXT,
            hdr3 TEXT,
            signature TEXT,
            catchword TEXT,
            entry_count INTEGER NOT NULL,
            vision_lines_total INTEGER,
            reported_lines_total INTEGER,
            source_pass TEXT,
            audit_passed INTEGER,
            catchword_ok INTEGER,
            scan_webp TEXT,
            source_url TEXT,
            frame_json TEXT
        );

        CREATE TABLE entries (
            entry_id TEXT PRIMARY KEY,
            leaf_num INTEGER NOT NULL REFERENCES leaves(leaf_num),
            col_index INTEGER NOT NULL,
            seq_in_col INTEGER NOT NULL,
            part TEXT NOT NULL,
            direction TEXT NOT NULL,
            header TEXT,
            letter TEXT,
            headword_as_printed TEXT NOT NULL,
            headword_normalised TEXT NOT NULL,
            headword_folded TEXT NOT NULL,
            alpha_key TEXT NOT NULL,
            headword_typeface TEXT NOT NULL,
            pos_or_gender TEXT,
            is_obsolete_dagger INTEGER NOT NULL,
            is_proverb INTEGER NOT NULL,
            is_subentry_or_idiom INTEGER NOT NULL,
            parent_headword TEXT,
            raw_entry TEXT NOT NULL,
            raw_modernised TEXT NOT NULL,
            target_gloss TEXT NOT NULL,
            target_gloss_modernised TEXT NOT NULL,
            cross_references_json TEXT NOT NULL,
            continued_on_leaf INTEGER,
            continued_on_col INTEGER
        );

        CREATE INDEX idx_entries_leaf_col ON entries(leaf_num, col_index, seq_in_col);
        CREATE INDEX idx_entries_part ON entries(part);
        CREATE INDEX idx_entries_alpha ON entries(alpha_key);
        CREATE INDEX idx_entries_hw_fold ON entries(headword_folded);
        CREATE INDEX idx_entries_letter ON entries(letter);
        CREATE INDEX idx_entries_flags ON entries(is_obsolete_dagger, is_proverb, is_subentry_or_idiom);

        CREATE TABLE cross_references (
            xref_id INTEGER PRIMARY KEY,
            source_entry_id TEXT NOT NULL REFERENCES entries(entry_id),
            source_leaf_num INTEGER NOT NULL,
            source_headword TEXT NOT NULL,
            part TEXT NOT NULL,
            target_headword TEXT NOT NULL,
            target_folded TEXT NOT NULL,
            resolved_entry_id TEXT
        );
        CREATE INDEX idx_xref_source ON cross_references(source_entry_id);
        CREATE INDEX idx_xref_target ON cross_references(target_folded);

        CREATE TABLE glossary_terms (
            term_id TEXT PRIMARY KEY,
            category TEXT NOT NULL,
            label TEXT NOT NULL,
            normalised TEXT NOT NULL,
            part TEXT NOT NULL,
            frequency INTEGER NOT NULL,
            definition TEXT NOT NULL,
            first_leaf_num INTEGER,
            entry_ids_json TEXT NOT NULL
        );
        CREATE INDEX idx_glossary_cat ON glossary_terms(category);

        CREATE VIRTUAL TABLE entries_fts USING fts5(
            entry_id UNINDEXED,
            headword_normalised,
            headword_folded,
            target_gloss_modernised,
            raw_folded,
            tokenize = 'unicode61 remove_diacritics 2'
        );
        """
    )

    for k, v in corpus["metadata"].items():
        cur.execute(
            "INSERT INTO metadata(key, value) VALUES (?, ?)",
            (k, json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else str(v)),
        )

    for l in corpus["leaves"]:
        hdrs = l.get("running_headers") or []
        cur.execute(
            """
            INSERT INTO leaves VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                l["leaf_num"],
                l["part"],
                l["layout_type"],
                hdrs[0] if len(hdrs) > 0 else None,
                hdrs[1] if len(hdrs) > 1 else None,
                hdrs[2] if len(hdrs) > 2 else None,
                l.get("signature"),
                l.get("catchword"),
                l["entry_count"],
                l.get("vision_lines_total"),
                l.get("reported_lines_total"),
                l.get("source_pass"),
                1 if l.get("audit_passed") else 0,
                None if l.get("catchword_ok") is None else (1 if l["catchword_ok"] else 0),
                l.get("scan_webp"),
                l.get("source_url"),
                json.dumps(l.get("frame"), ensure_ascii=False) if l.get("frame") else None,
            ),
        )

    for e in corpus["entries"]:
        cur.execute(
            """
            INSERT INTO entries VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                e["entry_id"],
                e["leaf_num"],
                e["col_index"],
                e["seq_in_col"],
                e["part"],
                e["direction"],
                e["header"],
                e["letter"],
                e["headword_as_printed"],
                e["headword_normalised"],
                e["headword_folded"],
                e["alpha_key"],
                e["headword_typeface"],
                e["pos_or_gender"],
                1 if e["is_obsolete_dagger"] else 0,
                1 if e["is_proverb"] else 0,
                1 if e["is_subentry_or_idiom"] else 0,
                e["parent_headword"],
                e["raw_entry"],
                e["raw_modernised"],
                e["target_gloss"],
                e["target_gloss_modernised"],
                json.dumps(e["cross_references"], ensure_ascii=False),
                e["continued_on_leaf"],
                e["continued_on_col"],
            ),
        )
        cur.execute(
            """
            INSERT INTO entries_fts(entry_id, headword_normalised, headword_folded, target_gloss_modernised, raw_folded)
            VALUES (?,?,?,?,?)
            """,
            (
                e["entry_id"],
                e["headword_normalised"],
                e["headword_folded"],
                e["target_gloss_modernised"],
                fold_early_modern(e["raw_entry"]),
            ),
        )

    for x in corpus["cross_references"]:
        cur.execute(
            "INSERT INTO cross_references VALUES (?,?,?,?,?,?,?,?)",
            (
                x["xref_id"],
                x["source_entry_id"],
                x["source_leaf_num"],
                x["source_headword"],
                x["part"],
                x["target_headword"],
                x["target_folded"],
                x["resolved_entry_id"],
            ),
        )

    for g in corpus["glossary"]:
        cur.execute(
            "INSERT INTO glossary_terms VALUES (?,?,?,?,?,?,?,?,?)",
            (
                g["term_id"],
                g["category"],
                g["label"],
                g["normalised"],
                g["part"],
                g["frequency"],
                g["definition"],
                g["first_leaf_num"],
                json.dumps(g["entry_ids"], ensure_ascii=False),
            ),
        )

    conn.commit()
    cur.execute("VACUUM")
    conn.close()


def write_csv_and_text_exports(corpus: Dict[str, Any], exports_dir: Path) -> None:
    csv_dir = exports_dir / "csv"
    txt_dir = exports_dir / "text"
    csv_dir.mkdir(parents=True, exist_ok=True)
    txt_dir.mkdir(parents=True, exist_ok=True)

    # 1. Entries CSV
    with open(csv_dir / "1673_FR-EN_entries.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow([
            "entry_id", "leaf_num", "col_index", "direction", "header",
            "headword_as_printed", "headword_normalised", "headword_typeface",
            "pos_or_gender", "is_obsolete_dagger", "is_proverb", "is_subentry_or_idiom",
            "parent_headword", "target_gloss", "raw_entry", "cross_references",
            "continued_on_leaf", "continued_on_col",
        ])
        for e in corpus["entries"]:
            w.writerow([
                e["entry_id"], e["leaf_num"], e["col_index"], e["direction"], e["header"],
                e["headword_as_printed"], e["headword_normalised"], e["headword_typeface"],
                e["pos_or_gender"] or "", e["is_obsolete_dagger"], e["is_proverb"],
                e["is_subentry_or_idiom"], e["parent_headword"] or "",
                e["target_gloss"], e["raw_entry"], "; ".join(e["cross_references"]),
                e["continued_on_leaf"] or "", e["continued_on_col"] or "",
            ])

    # 2. Glossary CSV
    with open(csv_dir / "1673_FR-EN_glossary.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["term_id", "category", "label", "normalised", "part", "frequency", "first_leaf_num", "definition"])
        for g in corpus["glossary"]:
            w.writerow([
                g["term_id"], g["category"], g["label"], g["normalised"],
                g["part"], g["frequency"], g["first_leaf_num"] or "", g["definition"],
            ])

    # 3. Cross-References CSV
    with open(csv_dir / "1673_FR-EN_cross_references.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["xref_id", "source_entry_id", "source_leaf_num", "source_headword", "part", "target_headword", "resolved_entry_id"])
        for x in corpus["cross_references"]:
            w.writerow([
                x["xref_id"], x["source_entry_id"], x["source_leaf_num"],
                x["source_headword"], x["part"], x["target_headword"], x["resolved_entry_id"] or "",
            ])

    # 4. Leaves Register CSV
    with open(csv_dir / "1673_FR-EN_leaves_register.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["leaf_num", "part", "layout_type", "running_headers", "signature", "catchword", "entry_count", "vision_lines_total", "reported_lines_total", "source_pass", "audit_passed", "source_url"])
        for l in corpus["leaves"]:
            w.writerow([
                l["leaf_num"], l["part"], l["layout_type"], " | ".join(l["running_headers"]),
                l.get("signature") or "", l.get("catchword") or "", l["entry_count"],
                l.get("vision_lines_total") or "", l.get("reported_lines_total") or "",
                l["source_pass"], l["audit_passed"], l.get("source_url") or "",
            ])

    # 5. Diplomatic plain-text export
    lines = [
        "=" * 80,
        "1673 FR-EN — RANDLE COTGRAVE & ROBERT SHERWOOD",
        "A FRENCH AND ENGLISH DICTIONARY (LONDON, 1673)",
        f"Diplomatic OCR Export ({corpus['metadata']['total_entries']} entries across {corpus['metadata']['leaves_transcribed']} leaves)",
        "=" * 80,
        "",
    ]
    by_leaf = defaultdict(list)
    for e in corpus["entries"]:
        by_leaf[e["leaf_num"]].append(e)
    for l in corpus["leaves"]:
        lnum = l["leaf_num"]
        lines.append("-" * 80)
        lines.append(
            f"LEAF {lnum:04d} | {l['part']} | Headers: {' | '.join(l['running_headers'])}"
            + (f" | Sig: {l['signature']}" if l.get("signature") else "")
            + (f" | Catchword: {l['catchword']}" if l.get("catchword") else "")
        )
        lines.append("-" * 80)
        for e in by_leaf[lnum]:
            lines.append(f"[{e['entry_id']}] {e['raw_entry']}")
        lines.append("")
    (txt_dir / "1673_FR-EN_Diplomatic_Transcript.txt").write_text("\n".join(lines), encoding="utf-8")


PYTHON_GLOSSARY_SOURCE = '''#!/usr/bin/env python3
"""
cotgrave_1673_glossary.py — Portable, zero-dependency Python API & CLI
for Randle Cotgrave & Robert Sherwood's 1673 French & English Dictionary (1673 FR-EN).

Reads `1673_FR-EN.sqlite` (FTS5-backed) with automatic fallback to `1673_FR-EN.json`
located beside this script (or passed via --db / --json).

Library usage:
    from cotgrave_1673_glossary import CotgraveGlossary
    g = CotgraveGlossary()
    print(g.lookup("consistence"))
    print(g.search("barley water"))
    print(g.proverbs())

CLI usage:
    python3 cotgrave_1673_glossary.py lookup consistence
    python3 cotgrave_1673_glossary.py search "barley water"
    python3 cotgrave_1673_glossary.py proverbs
    python3 cotgrave_1673_glossary.py obsolete
    python3 cotgrave_1673_glossary.py xrefs
    python3 cotgrave_1673_glossary.py leaf 154
    python3 cotgrave_1673_glossary.py stats
"""

from __future__ import annotations

import argparse
import difflib
import json
import re
import sqlite3
import unicodedata
from pathlib import Path
from typing import Any, Dict, List, Optional

HERE = Path(__file__).resolve().parent
DEFAULT_DB = HERE / "1673_FR-EN.sqlite"
DEFAULT_JSON = HERE / "1673_FR-EN.json"

_PARTICLE_RE = re.compile(
    r"^(?:[†*]+\\s*)?(?:(?:to\\s+be\\s+|to\\s+become\\s+|to\\s+make\\s+|to\\s+|an\\s+|a\\s+|the\\s+|la\\s+|le\\s+|les\\s+|l'|un\\s+|une\\s+|vn\\s+|vne\\s+))+",
    re.IGNORECASE,
)


def fold_early_modern(text: str) -> str:
    """Fold 17th-century orthography (ſ->s, ß->ss, æ->ae, œ->oe, accents) for tolerant lookup."""
    s = (
        (text or "")
        .replace("ſ", "s")
        .replace("ß", "ss")
        .replace("æ", "ae")
        .replace("œ", "oe")
        .replace("Æ", "AE")
        .replace("Œ", "OE")
    )
    s = unicodedata.normalize("NFKD", s)
    return "".join(ch for ch in s if not unicodedata.combining(ch)).lower()


def alpha_key(text: str) -> str:
    s = fold_early_modern(_PARTICLE_RE.sub("", (text or "").strip()))
    s = s.replace("j", "i").replace("v", "u")
    return re.sub(r"[^a-z]", "", s)


class CotgraveGlossary:
    """Queryable Python interface to the 1673 Cotgrave & Sherwood FR-EN Dictionary."""

    def __init__(self, db_path: Optional[Path | str] = None, json_path: Optional[Path | str] = None) -> None:
        self.db_path = Path(db_path) if db_path else DEFAULT_DB
        self.json_path = Path(json_path) if json_path else DEFAULT_JSON
        self._conn: Optional[sqlite3.Connection] = None
        self._json_data: Optional[Dict[str, Any]] = None

        if self.db_path.exists():
            self._conn = sqlite3.connect(str(self.db_path))
            self._conn.row_factory = sqlite3.Row
        elif self.json_path.exists():
            self._json_data = json.loads(self.json_path.read_text(encoding="utf-8"))
        else:
            raise FileNotFoundError(
                f"Neither {self.db_path} nor {self.json_path} found. Pass db_path= or json_path=."
            )

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def __enter__(self) -> "CotgraveGlossary":
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()

    @staticmethod
    def _row_to_dict(row: sqlite3.Row) -> Dict[str, Any]:
        d = dict(row)
        if "cross_references_json" in d:
            d["cross_references"] = json.loads(d.pop("cross_references_json"))
        for bcol in ("is_obsolete_dagger", "is_proverb", "is_subentry_or_idiom"):
            if bcol in d:
                d[bcol] = bool(d[bcol])
        return d

    def stats(self) -> Dict[str, Any]:
        if self._conn is not None:
            rows = self._conn.execute("SELECT key, value FROM metadata").fetchall()
            out = {}
            for r in rows:
                try:
                    out[r["key"]] = json.loads(r["value"])
                except Exception:
                    out[r["key"]] = r["value"]
            return out
        return dict(self._json_data["metadata"])

    def lookup(
        self,
        word: str,
        direction: str = "both",
        fuzzy: bool = True,
        limit: int = 25,
    ) -> List[Dict[str, Any]]:
        """
        Look up a French or English headword with 17th-century orthographic folding
        (handles ſ/s, u/v, i/j, accents, and optional leading articles).
        direction: "both" | "fr-en" | "en-fr"
        """
        q_fold = fold_early_modern(word.strip())
        q_key = alpha_key(word)
        part_filter = (
            "french_to_english" if direction.lower() in ("fr-en", "fr_en", "part1")
            else ("english_to_french" if direction.lower() in ("en-fr", "en_fr", "part2") else None)
        )

        if self._conn is not None:
            sql = """
                SELECT * FROM entries
                WHERE (alpha_key = ? OR headword_folded = ? OR headword_folded LIKE ? OR alpha_key LIKE ?)
            """
            params: List[Any] = [q_key, q_fold, f"{q_fold}%", f"{q_key}%"]
            if part_filter:
                sql += " AND part = ?"
                params.append(part_filter)
            sql += " ORDER BY (alpha_key = ?) DESC, (headword_folded = ?) DESC, leaf_num, col_index, seq_in_col LIMIT ?"
            params.extend([q_key, q_fold, limit])
            hits = [self._row_to_dict(r) for r in self._conn.execute(sql, params).fetchall()]
            if hits or not fuzzy:
                return hits
            # Fuzzy fallback over alpha_key
            all_keys = self._conn.execute("SELECT DISTINCT alpha_key FROM entries").fetchall()
            close = set(difflib.get_close_matches(q_key, [r[0] for r in all_keys], n=6, cutoff=0.72))
            if not close:
                return []
            placeholders = ",".join("?" for _ in close)
            rows = self._conn.execute(
                f"SELECT * FROM entries WHERE alpha_key IN ({placeholders}) LIMIT ?",
                list(close) + [limit],
            ).fetchall()
            return [self._row_to_dict(r) for r in rows]

        # JSON fallback
        ents = self._json_data["entries"]
        if part_filter:
            ents = [e for e in ents if e["part"] == part_filter]
        exact = [e for e in ents if e["alpha_key"] == q_key or e["headword_folded"] == q_fold]
        prefix = [e for e in ents if e not in exact and (e["headword_folded"].startswith(q_fold) or e["alpha_key"].startswith(q_key))]
        hits = (exact + prefix)[:limit]
        if hits or not fuzzy:
            return hits
        close = set(difflib.get_close_matches(q_key, list({e["alpha_key"] for e in ents}), n=6, cutoff=0.72))
        return [e for e in ents if e["alpha_key"] in close][:limit]

    def search(self, query: str, direction: str = "both", limit: int = 50) -> List[Dict[str, Any]]:
        """Full-text search across headwords, English/French glosses, and raw diplomatic text."""
        q_fold = fold_early_modern(query.strip())
        if not q_fold:
            return []
        part_filter = (
            "french_to_english" if direction.lower() in ("fr-en", "fr_en", "part1")
            else ("english_to_french" if direction.lower() in ("en-fr", "en_fr", "part2") else None)
        )
        if self._conn is not None:
            # Build safe FTS5 token query
            tokens = [re.sub(r"[^a-z0-9]", "", t) for t in q_fold.split()]
            tokens = [t for t in tokens if t]
            if not tokens:
                return []
            fts_q = " AND ".join(f"{t}*" for t in tokens)
            sql = """
                SELECT e.* FROM entries_fts f
                JOIN entries e ON e.entry_id = f.entry_id
                WHERE entries_fts MATCH ?
            """
            params: List[Any] = [fts_q]
            if part_filter:
                sql += " AND e.part = ?"
                params.append(part_filter)
            sql += " ORDER BY bm25(entries_fts, 10.0, 8.0, 4.0, 1.0) LIMIT ?"
            params.append(limit)
            return [self._row_to_dict(r) for r in self._conn.execute(sql, params).fetchall()]

        terms = q_fold.split()
        out = []
        for e in self._json_data["entries"]:
            if part_filter and e["part"] != part_filter:
                continue
            blob = fold_early_modern(e["raw_entry"])
            if all(t in blob for t in terms):
                out.append(e)
                if len(out) >= limit:
                    break
        return out

    def obsolete(self, limit: int = 200) -> List[Dict[str, Any]]:
        if self._conn is not None:
            rows = self._conn.execute(
                "SELECT * FROM entries WHERE is_obsolete_dagger = 1 ORDER BY leaf_num, col_index, seq_in_col LIMIT ?",
                (limit,),
            ).fetchall()
            return [self._row_to_dict(r) for r in rows]
        return [e for e in self._json_data["entries"] if e["is_obsolete_dagger"]][:limit]

    def proverbs(self, limit: int = 200) -> List[Dict[str, Any]]:
        if self._conn is not None:
            rows = self._conn.execute(
                "SELECT * FROM entries WHERE is_proverb = 1 ORDER BY leaf_num, col_index, seq_in_col LIMIT ?",
                (limit,),
            ).fetchall()
            return [self._row_to_dict(r) for r in rows]
        return [e for e in self._json_data["entries"] if e["is_proverb"]][:limit]

    def cross_references(self, word: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]:
        if self._conn is not None:
            if word:
                qf = f"%{fold_early_modern(word)}%"
                rows = self._conn.execute(
                    "SELECT * FROM cross_references WHERE target_folded LIKE ? OR lower(source_headword) LIKE ? LIMIT ?",
                    (qf, qf, limit),
                ).fetchall()
            else:
                rows = self._conn.execute("SELECT * FROM cross_references LIMIT ?", (limit,)).fetchall()
            return [dict(r) for r in rows]
        xrs = self._json_data["cross_references"]
        if word:
            qf = fold_early_modern(word)
            xrs = [x for x in xrs if qf in x["target_folded"] or qf in fold_early_modern(x["source_headword"])]
        return xrs[:limit]

    def leaf(self, leaf_num: int) -> List[Dict[str, Any]]:
        if self._conn is not None:
            rows = self._conn.execute(
                "SELECT * FROM entries WHERE leaf_num = ? ORDER BY col_index, seq_in_col",
                (leaf_num,),
            ).fetchall()
            return [self._row_to_dict(r) for r in rows]
        return [e for e in self._json_data["entries"] if e["leaf_num"] == leaf_num]

    def glossary_terms(self, category: Optional[str] = None) -> List[Dict[str, Any]]:
        if self._conn is not None:
            if category:
                rows = self._conn.execute(
                    "SELECT * FROM glossary_terms WHERE category = ? ORDER BY frequency DESC, label",
                    (category,),
                ).fetchall()
            else:
                rows = self._conn.execute("SELECT * FROM glossary_terms ORDER BY category, frequency DESC, label").fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["entry_ids"] = json.loads(d.pop("entry_ids_json"))
                out.append(d)
            return out
        terms = self._json_data["glossary"]
        if category:
            terms = [t for t in terms if t["category"] == category]
        return terms


def _print_entries(entries: List[Dict[str, Any]], diplomatic: bool = False) -> None:
    if not entries:
        print("No matching entries found.")
        return
    for e in entries:
        flags = []
        if e.get("is_obsolete_dagger"):
            flags.append("†obsolete")
        if e.get("is_proverb"):
            flags.append("Prov.")
        if e.get("headword_typeface") == "blackletter":
            flags.append("Blackletter")
        fstr = f" [{' · '.join(flags)}]" if flags else ""
        text = e["raw_entry"] if diplomatic else (e.get("raw_modernised") or e["raw_entry"].replace("ſ", "s"))
        print(f"[{e['entry_id']} | {e['direction']} | {e['header']}]{fstr}")
        print(f"  {text}")


def main() -> None:
    parser = argparse.ArgumentParser(description="1673 FR-EN Cotgrave & Sherwood Python Glossary CLI")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--json", type=Path, default=DEFAULT_JSON)
    parser.add_argument("--diplomatic", action="store_true", help="Print verbatim 1673 long-s (ſ) instead of modernised s")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_lk = sub.add_parser("lookup", help="Headword lookup (17th-century orthographic folding)")
    p_lk.add_argument("word")
    p_lk.add_argument("--dir", default="both", choices=["both", "fr-en", "en-fr"])
    p_lk.add_argument("--limit", type=int, default=20)

    p_sr = sub.add_parser("search", help="Full-text search across headwords and glosses")
    p_sr.add_argument("query")
    p_sr.add_argument("--dir", default="both", choices=["both", "fr-en", "en-fr"])
    p_sr.add_argument("--limit", type=int, default=30)

    sub.add_parser("proverbs", help="List 17th-century proverbs (Prov.)")
    sub.add_parser("obsolete", help="List Cotgrave dagger-marked obsolete (†) terms")

    p_xr = sub.add_parser("xrefs", help="List cross-references (optionally filtered by word)")
    p_xr.add_argument("word", nargs="?", default=None)

    p_lf = sub.add_parser("leaf", help="Show all entries on a specific leaf number")
    p_lf.add_argument("leaf_num", type=int)

    sub.add_parser("stats", help="Show corpus statistics")

    args = parser.parse_args()
    with CotgraveGlossary(db_path=args.db, json_path=args.json) as g:
        if args.cmd == "lookup":
            _print_entries(g.lookup(args.word, direction=args.dir, limit=args.limit), diplomatic=args.diplomatic)
        elif args.cmd == "search":
            _print_entries(g.search(args.query, direction=args.dir, limit=args.limit), diplomatic=args.diplomatic)
        elif args.cmd == "proverbs":
            _print_entries(g.proverbs(), diplomatic=args.diplomatic)
        elif args.cmd == "obsolete":
            _print_entries(g.obsolete(), diplomatic=args.diplomatic)
        elif args.cmd == "xrefs":
            for x in g.cross_references(args.word):
                res = f" -> {x['resolved_entry_id']}" if x.get("resolved_entry_id") else ""
                print(f"[{x['source_entry_id']}] {x['source_headword']}  ==>  {x['target_headword']}{res}")
        elif args.cmd == "leaf":
            _print_entries(g.leaf(args.leaf_num), diplomatic=args.diplomatic)
        elif args.cmd == "stats":
            print(json.dumps(g.stats(), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
'''


def main() -> None:
    parser = argparse.ArgumentParser(description="Build SQLite FTS5 DB, canonical JSON, Python glossary, CSV & text exports.")
    parser.add_argument("--dist-dir", type=Path, default=DIST_DIR)
    args = parser.parse_args()

    exports_dir = args.dist_dir / "Data exports"
    data_dir = args.dist_dir / "data"
    exports_dir.mkdir(parents=True, exist_ok=True)
    data_dir.mkdir(parents=True, exist_ok=True)

    raw_leaves = load_all_leaves()
    if not raw_leaves:
        raise RuntimeError(f"No transcribed leaf JSON files found in {PASS1_LEAVES_DIR} or {VERIFIED_DIR}")

    corpus = build_canonical_records(raw_leaves)

    # 1. SQLite FTS5 DB
    db_path = exports_dir / "1673_FR-EN.sqlite"
    write_sqlite(corpus, db_path)

    # 2. Canonical JSON
    json_path = exports_dir / "1673_FR-EN.json"
    json_path.write_text(json.dumps(corpus, indent=2, ensure_ascii=False), encoding="utf-8")

    # Mirror lightweight JSONs into dist/data/
    (data_dir / "meta.json").write_text(json.dumps(corpus["metadata"], indent=2, ensure_ascii=False), encoding="utf-8")
    (data_dir / "leaves.json").write_text(json.dumps(corpus["leaves"], indent=2, ensure_ascii=False), encoding="utf-8")
    (data_dir / "glossary.json").write_text(json.dumps(corpus["glossary"], indent=2, ensure_ascii=False), encoding="utf-8")
    (data_dir / "cross_references.json").write_text(json.dumps(corpus["cross_references"], indent=2, ensure_ascii=False), encoding="utf-8")

    # 3. Standalone Python glossary module + CLI
    py_gloss_path = exports_dir / "cotgrave_1673_glossary.py"
    py_gloss_path.write_text(PYTHON_GLOSSARY_SOURCE, encoding="utf-8")
    py_gloss_path.chmod(0o755)

    # 4. Flat CSVs + Diplomatic Plain Text
    write_csv_and_text_exports(corpus, exports_dir)

    summary = {
        "leaves": corpus["metadata"]["leaves_transcribed"],
        "entries": corpus["metadata"]["total_entries"],
        "cross_references": corpus["metadata"]["cross_references_count"],
        "glossary_terms": corpus["metadata"]["glossary_terms_count"],
        "sqlite_kb": round(db_path.stat().st_size / 1024, 1),
        "json_kb": round(json_path.stat().st_size / 1024, 1),
        "python_glossary": str(py_gloss_path),
    }
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
