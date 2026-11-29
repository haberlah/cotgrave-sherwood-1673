#!/usr/bin/env python3
"""
Stage 3: Automated Quality-Gate Auditor, Pass-2 1:1 Re-Verifier (`gemini-4-argon-low`),
2x Lanczos + Unsharp-Mask Zoom Patch Generator, and Cross-Family Codex Adjudicator
(`gpt-6-astra` / `gpt-6-luna`).
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np

from stage2_transcribe import (
    DEFAULT_OUTPUT_DIR,
    DEFAULT_PASS1_DIR,
    DEFAULT_TILES_DIR,
    assemble_leaf,
    extract_json_payload,
    invoke_agy,
    parse_leaf_spec,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_AUDIT_DIR = PROJECT_ROOT / "work" / "audit"
DEFAULT_VERIFIED_DIR = PROJECT_ROOT / "output" / "verified"

VERIFIER_MODEL = "gemini-4-argon-low"
VERIFIER_EFFORT = "low"
CODEX_DEFAULT_MODEL = "gpt-6-astra"
CODEX_DEFAULT_EFFORT = "high"

PLACEHOLDER_PATTERNS = [
    re.compile(r"\[\s*\.\.\.\s*\]", re.IGNORECASE),
    re.compile(r"\[\s*illegible\b[^\]]*\]", re.IGNORECASE),
    re.compile(r"\[\s*truncated\b[^\]]*\]", re.IGNORECASE),
    re.compile(r"\[\s*summary\b[^\]]*\]", re.IGNORECASE),
    re.compile(r"\[\s*unclear\b[^\]]*\]", re.IGNORECASE),
    re.compile(r"\[\s*omitted\b[^\]]*\]", re.IGNORECASE),
    re.compile(r"\?\?\?"),
]

# Leading particles & French reflexive/prepositional clitics in Cotgrave & Sherwood
LEADING_PARTICLES_RE = re.compile(
    r"^(?:[†*¶]+\s*)?(?:(?:s'|se\s+|d'|de\s+la\s+|de\s+|du\s+|des\s+|à\s+la\s+|à\s+|a\s+la\s+|en\s+|il\s+|on\s+|faire\s+|estre\s+|être\s+|avoir\s+|to\s+be\s+|to\s+become\s+|to\s+make\s+|to\s+|an\s+|a\s+|the\s+|la\s+|le\s+|les\s+|l'|un\s+|une\s+|vn\s+|vne\s+))+",
    re.IGNORECASE,
)


def normalize_early_modern(text: str) -> str:
    """Normalize 17th-century orthography for alphabetical & catchword checks."""
    s = text.replace("ſ", "s").replace("æ", "ae").replace("œ", "oe").replace("Æ", "AE").replace("Œ", "OE")
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = s.lower()
    # Early modern I/J and U/V interchangeability
    s = s.replace("j", "i").replace("v", "u")
    s = re.sub(r"[^a-z]", "", s)
    return s


def first_token_norm(text: Optional[str]) -> str:
    if not text:
        return ""
    cleaned = re.sub(r"^[†*\s(\[\"']+", "", text.strip())
    m = re.match(r"([A-Za-zſÀ-ÿæœÆŒ'-]+)", cleaned)
    return normalize_early_modern(m.group(1)) if m else ""


def check_placeholders(obj: Any, path: str = "") -> List[Dict[str, str]]:
    hits: List[Dict[str, str]] = []
    if isinstance(obj, str):
        for pat in PLACEHOLDER_PATTERNS:
            m = pat.search(obj)
            if m:
                hits.append({"path": path, "match": m.group(0), "snippet": obj[:120]})
    elif isinstance(obj, list):
        for i, item in enumerate(obj):
            hits.extend(check_placeholders(item, f"{path}[{i}]"))
    elif isinstance(obj, dict):
        for k, v in obj.items():
            hits.extend(check_placeholders(v, f"{path}.{k}" if path else k))
    return hits


def check_column_alphabetical(col: Dict[str, Any], header: str) -> List[Dict[str, Any]]:
    """
    Check primary headwords against the column's 3-letter running header and monotonicity.
    """
    issues: List[Dict[str, Any]] = []
    hdr_norm = normalize_early_modern(header)
    if len(hdr_norm) < 2:
        return issues

    hdr_first = hdr_norm[0]
    hdr_prefix2 = hdr_norm[:2]
    prev_key = ""
    prev_hw = ""

    for idx, entry in enumerate(col.get("entries", [])):
        if entry.get("is_subentry_or_idiom"):
            continue
        hw = entry.get("headword_normalised") or entry.get("headword_as_printed") or ""
        # Strip leading particles for alphabetical key
        stripped = LEADING_PARTICLES_RE.sub("", hw.strip())
        key = normalize_early_modern(stripped) or normalize_early_modern(hw)
        if not key:
            issues.append({
                "type": "empty_headword",
                "entry_index": idx,
                "raw_entry": entry.get("raw_entry", "")[:80],
            })
            continue

        # Check first letter against column header (allow 1-letter boundary transition e.g. CON -> D)
        # Skip multi-word idioms/phrases starting with common words ("Bien ...", "Grand ...", "Tout ...")
        is_phrase = (" " in stripped.strip()) and len(stripped.strip().split()) >= 3
        if not is_phrase and key[0] != hdr_first:
            if abs(ord(key[0]) - ord(hdr_first)) > 1:
                issues.append({
                    "type": "header_letter_mismatch",
                    "entry_index": idx,
                    "header": header,
                    "headword": hw,
                    "norm_key": key,
                    "raw_entry": entry.get("raw_entry", "")[:90],
                })

        # Monotonicity check: flag big backwards jumps in first letter only (catches Blackletter capital misreads)
        if not is_phrase and prev_key and key[0] < prev_key[0] and (ord(prev_key[0]) - ord(key[0])) > 1:
            issues.append({
                "type": "alphabetical_regression",
                "entry_index": idx,
                "prev_headword": prev_hw,
                "headword": hw,
            })
        if not is_phrase:
            prev_key = key
            prev_hw = hw

    return issues


def audit_leaf(
    leaf_num: int,
    leaf_data: Dict[str, Any],
    layout: Dict[str, Any],
    next_leaf_data: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    report: Dict[str, Any] = {
        "leaf_num": leaf_num,
        "layout_type": leaf_data.get("layout_type", layout.get("layout_type")),
        "passed": True,
        "column_audits": [],
        "catchword_check": None,
        "placeholder_hits": [],
    }

    # Gate 4: Zero Placeholder Gate
    ph_hits = check_placeholders(leaf_data)
    if ph_hits:
        report["placeholder_hits"] = ph_hits
        report["passed"] = False

    if report["layout_type"] != "three_column_dictionary":
        return report

    layout_cols = {c["col_index"]: c for c in layout.get("columns", [])}
    headers = leaf_data.get("running_headers", ["", "", ""])

    for col in leaf_data.get("columns", []):
        cidx = col["col_index"]
        lcol = layout_cols.get(cidx, {})
        vision_lines = lcol.get("vision_summary", {}).get("dedup_line_count", 0)
        reported_lines = col.get("printed_line_count")
        entries = col.get("entries", [])
        # Estimate printed lines from total character length (~40-44 chars per narrow 1673 column line)
        total_chars = len(col.get("leading_continuation_text") or "") + sum(
            len(e.get("raw_entry", "")) for e in entries
        )
        est_lines_from_chars = round(total_chars / 41.5, 1)

        col_issues: List[Dict[str, Any]] = []

        # Gate 1: Line-Count / Y-Span Invariant
        if vision_lines > 0 and reported_lines is not None:
            diff = abs(int(reported_lines) - int(vision_lines))
            if diff > 3:
                col_issues.append({
                    "gate": "line_count_invariant",
                    "vision_lines": vision_lines,
                    "reported_lines": reported_lines,
                    "est_lines_from_chars": est_lines_from_chars,
                    "delta": int(reported_lines) - int(vision_lines),
                })
        elif vision_lines > 0:
            # Fallback if printed_line_count was omitted
            if abs(est_lines_from_chars - vision_lines) > 12:
                col_issues.append({
                    "gate": "line_count_chars_heuristic",
                    "vision_lines": vision_lines,
                    "est_lines_from_chars": est_lines_from_chars,
                })

        if len(entries) < 5 and vision_lines > 30:
            col_issues.append({
                "gate": "suspiciously_few_entries",
                "entries": len(entries),
                "vision_lines": vision_lines,
            })

        # Gate 2: Alphabetical Monotonicity & Header Prefix
        hdr = col.get("header") or (headers[cidx - 1] if cidx - 1 < len(headers) else "")
        alpha_issues = check_column_alphabetical(col, hdr)
        for ai in alpha_issues:
            ai["gate"] = "alphabetical_monotonicity"
            col_issues.append(ai)

        # Gate 4b: Column-level placeholder check
        col_ph = check_placeholders(col)
        for ph in col_ph:
            ph["gate"] = "zero_placeholder"
            col_issues.append(ph)

        col_passed = len(col_issues) == 0
        if not col_passed:
            report["passed"] = False

        report["column_audits"].append({
            "col_index": cidx,
            "header": hdr,
            "entries_count": len(entries),
            "vision_lines": vision_lines,
            "reported_lines": reported_lines,
            "est_lines_from_chars": est_lines_from_chars,
            "passed": col_passed,
            "issues": col_issues,
        })

    # Gate 3: Catchword Continuity Check (against next leaf if available)
    if next_leaf_data is not None and next_leaf_data.get("layout_type") == "three_column_dictionary":
        cw = leaf_data.get("catchword")
        next_col1 = next_leaf_data.get("columns", [{}])[0]
        next_opening = next_col1.get("leading_continuation_text") or (
            next_col1.get("entries", [{}])[0].get("raw_entry", "") if next_col1.get("entries") else ""
        )
        cw_norm = first_token_norm(cw)
        open_norm = first_token_norm(next_opening)
        cw_ok = bool(cw_norm and open_norm and (cw_norm == open_norm or open_norm.startswith(cw_norm) or cw_norm.startswith(open_norm)))
        report["catchword_check"] = {
            "catchword": cw,
            "next_leaf_opening": next_opening[:60],
            "catchword_norm": cw_norm,
            "opening_norm": open_norm,
            "passed": cw_ok,
        }
        if not cw_ok:
            report["passed"] = False

    return report


def make_zoom_patch(
    tile_path: Path,
    y_frac_start: float,
    y_frac_end: float,
    out_path: Path,
    scale_factor: float = 2.0,
) -> Path:
    """
    Crop a focused band from a 1:1 tile, apply 2x Lanczos upscaling + unsharp mask
    for resolving heavily ink-blotched microfilm Blackletter words.
    """
    img = cv2.imread(str(tile_path), cv2.IMREAD_GRAYSCALE)
    if img is None:
        raise FileNotFoundError(f"Cannot read tile: {tile_path}")
    h, w = img.shape[:2]
    y0 = max(0, int(round(h * y_frac_start)))
    y1 = min(h, int(round(h * y_frac_end)))
    crop = img[y0:y1, :]
    up = cv2.resize(crop, (int(w * scale_factor), int((y1 - y0) * scale_factor)), interpolation=cv2.INTER_LANCZOS4)
    # Unsharp mask: sharpen ink strokes without amplifying background grain excessively
    blur = cv2.GaussianBlur(up, (0, 0), sigmaX=1.8)
    sharp = cv2.addWeighted(up, 1.55, blur, -0.55, 0)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out_path), sharp, [int(cv2.IMWRITE_JPEG_QUALITY), 95])
    return out_path


def run_pass2_agy_verifier(
    leaf_num: int,
    col_idx: int,
    tiles_dir: Path,
    draft_col: Dict[str, Any],
    audit_issues: List[Dict[str, Any]],
    model: str = VERIFIER_MODEL,
    effort: str = VERIFIER_EFFORT,
    timeout_sec: int = 240,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """
    Pass-2 1:1 audit using `gemini-4-argon-low` (or custom model) comparing Pass-1 draft JSON
    against the 3 native-resolution column tiles.
    """
    leaf_dir = tiles_dir / f"leaf_{leaf_num:04d}"
    layout = json.loads((leaf_dir / "layout.json").read_text(encoding="utf-8"))
    col_meta = next(c for c in layout["columns"] if c["col_index"] == col_idx)
    header_path = leaf_dir / layout["strips"]["header"]["filename"]
    footer_path = leaf_dir / layout["strips"]["footer"]["filename"]
    tile_paths = [leaf_dir / t["filename"] for t in col_meta["tiles"]]

    issues_str = json.dumps(audit_issues, indent=2, ensure_ascii=False) if audit_issues else "Routine 100% character verification pass."
    draft_str = json.dumps(draft_col, indent=2, ensure_ascii=False)

    prompt = f"""You are a Pass-2 Scholarly Quality-Control Auditor for the 1673 Cotgrave & Sherwood *French and English Dictionary*.

TASK: Audit and correct the Pass-1 draft JSON for **Leaf {leaf_num:04d}, Column {col_idx}** against the 1:1 native-resolution images.

STEP 1 — OPEN ALL 5 IMAGES IN PARALLEL (`read_file` / `view_file`):
1. Header strip: `{header_path}`
2. Col {col_idx} TOP tile: `{tile_paths[0]}`
3. Col {col_idx} MID tile: `{tile_paths[1]}`
4. Col {col_idx} BOT tile: `{tile_paths[2]}`
5. Footer strip: `{footer_path}`

AUTOMATED QUALITY-GATE FINDINGS TO RESOLVE:
{issues_str}

AUDIT CHECKLIST:
1. Verify EVERY printed line from top of TOP tile through bottom of BOT tile — zero dropped lines, zero duplicated entries across tile overlaps.
2. Verify every medial long-s (`ſ`) vs `f`, every accent (`é`, `è`, `ê`, `ë`, `à`, `ù`, `ç`), every dagger (`†`), punctuation (`:`, `;`, `.`), and Blackletter lemma spelling against its italic bilingual translation and alphabetical neighbors.
3. Confirm `leading_continuation_text`, `trailing_incomplete_entry`, `signature`, `catchword`, and `printed_line_count`.
4. Zero placeholders (`[...]`, `[illegible]`, etc.) allowed.

PASS-1 DRAFT JSON:
```json
{draft_str}
```

OUTPUT FORMAT:
Return ONLY a single valid JSON object with two keys:
{{
  "corrections": [
    {{"entry_index": 0, "field": "raw_entry", "before": "...", "after": "...", "reason": "..."}}
  ],
  "verified_column": {{ ... exact same schema as PASS-1 DRAFT JSON ... }}
}}
"""
    return invoke_agy(prompt=prompt, add_dir=leaf_dir, model=model, effort=effort, timeout_sec=timeout_sec)


def run_codex_adjudicator(
    image_paths: List[Path],
    prompt: str,
    model: str = CODEX_DEFAULT_MODEL,
    effort: str = CODEX_DEFAULT_EFFORT,
    timeout_sec: int = 240,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """
    Independent cross-family auditor via Codex CLI (`gpt-6-astra` high or `gpt-6-luna` xhigh).
    """
    out_file = image_paths[0].parent / f".codex_last_{int(time.time()*1000)}.txt"
    cmd = [
        "codex",
        "exec",
        "-m", model,
        "-c", f'model_reasoning_effort="{effort}"',
        "--skip-git-repo-check",
        "-o", str(out_file),
    ]
    for img in image_paths:
        cmd.extend(["-i", str(img)])
    cmd.append("-")

    t0 = time.time()
    proc = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=timeout_sec)
    elapsed = round(time.time() - t0, 2)
    raw_text = ""
    if out_file.exists():
        raw_text = out_file.read_text(encoding="utf-8")
        out_file.unlink(missing_ok=True)
    else:
        raw_text = proc.stdout

    if proc.returncode != 0 and not raw_text.strip():
        raise RuntimeError(f"codex exited {proc.returncode}: {proc.stderr.strip()[:400]}")

    payload = extract_json_payload(raw_text)
    telemetry = {
        "engine": "codex",
        "model": model,
        "effort": effort,
        "duration_seconds": elapsed,
        "returncode": proc.returncode,
    }
    return payload, telemetry


def adjudicate_blotch_patch(
    tile_path: Path,
    y_frac_start: float,
    y_frac_end: float,
    question: str,
    codex_model: str = CODEX_DEFAULT_MODEL,
    codex_effort: str = CODEX_DEFAULT_EFFORT,
) -> Dict[str, Any]:
    """
    Crop a 2x Lanczos + unsharp-masked patch and query `gemini-4-argon-medium` and
    Codex (`gpt-6-astra` / `gpt-6-luna`) in parallel to resolve heavily blotched microfilm glyphs.
    """
    patch_path = tile_path.parent / f"zoom_{tile_path.stem}_{int(y_frac_start*100)}_{int(y_frac_end*100)}.jpg"
    make_zoom_patch(tile_path, y_frac_start, y_frac_end, patch_path, scale_factor=2.0)

    agy_prompt = f"""Inspect the 2x Lanczos-upscaled, unsharp-masked 17th-century dictionary scan at `{patch_path}` using your file-reading tool.
Resolve the exact verbatim 1673 spelling (preserving long-s `ſ`, Blackletter lemmas, and italic translations) for:
{question}
Return ONLY JSON: {{"lines": ["..."], "resolved_entries": [{{"headword_as_printed": "...", "headword_normalised": "...", "target_gloss": "...", "confidence": 0.99}}], "notes": "..."}}"""

    codex_prompt = f"""Inspect the attached 2x Lanczos-upscaled, unsharp-masked 17th-century dictionary scan.
Resolve the exact verbatim 1673 spelling (preserving long-s `ſ`, Blackletter lemmas, and italic translations) for:
{question}
Return ONLY JSON: {{"lines": ["..."], "resolved_entries": [{{"headword_as_printed": "...", "headword_normalised": "...", "target_gloss": "...", "confidence": 0.99}}], "notes": "..."}}"""

    results: Dict[str, Any] = {"patch_path": str(patch_path)}
    with ThreadPoolExecutor(max_workers=2) as pool:
        f_agy = pool.submit(invoke_agy, agy_prompt, patch_path.parent, "gemini-4-argon-medium", "medium", 180, 1)
        f_cdx = pool.submit(run_codex_adjudicator, [patch_path], codex_prompt, codex_model, codex_effort, 180)
        try:
            p_agy, t_agy = f_agy.result()
            results["agy"] = {"payload": p_agy, "telemetry": t_agy}
        except Exception as exc:
            results["agy"] = {"error": str(exc)}
        try:
            p_cdx, t_cdx = f_cdx.result()
            results["codex"] = {"payload": p_cdx, "telemetry": t_cdx}
        except Exception as exc:
            results["codex"] = {"error": str(exc)}
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="Stage 3: Quality-Gate Auditor & Pass-2 Re-Verifier.")
    parser.add_argument("--leaves", required=True, help="Leaf numbers or ranges, e.g. 154,612,746")
    parser.add_argument("--tiles-dir", type=Path, default=DEFAULT_TILES_DIR)
    parser.add_argument("--pass1-dir", type=Path, default=DEFAULT_PASS1_DIR)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--audit-dir", type=Path, default=DEFAULT_AUDIT_DIR)
    parser.add_argument("--verified-dir", type=Path, default=DEFAULT_VERIFIED_DIR)
    parser.add_argument("--verify-flagged", action="store_true", help="Automatically run Pass-2 verifier on flagged columns")
    parser.add_argument("--verify-all", action="store_true", help="Run Pass-2 verifier on ALL columns of selected leaves")
    parser.add_argument("--verifier-model", default=VERIFIER_MODEL)
    parser.add_argument("--verifier-effort", default=VERIFIER_EFFORT)
    parser.add_argument("--workers", type=int, default=6)
    args = parser.parse_args()

    leaves = parse_leaf_spec(args.leaves)
    args.audit_dir.mkdir(parents=True, exist_ok=True)
    args.verified_dir.mkdir(parents=True, exist_ok=True)

    # Load all leaf JSONs first so we can check cross-page catchwords where adjacent leaves exist
    loaded_leaves: Dict[int, Dict[str, Any]] = {}
    for leaf in leaves:
        p = args.output_dir / f"leaf_{leaf:04d}.json"
        if p.exists():
            loaded_leaves[leaf] = json.loads(p.read_text(encoding="utf-8"))

    reports = []
    cols_to_verify: List[Tuple[int, int, List[Dict[str, Any]]]] = []

    for leaf in leaves:
        if leaf not in loaded_leaves:
            print(f"SKIP leaf {leaf:04d}: no Pass-1 leaf JSON at {args.output_dir}", file=sys.stderr)
            continue
        layout_path = args.tiles_dir / f"leaf_{leaf:04d}" / "layout.json"
        layout = json.loads(layout_path.read_text(encoding="utf-8"))
        next_data = loaded_leaves.get(leaf + 1)
        if next_data is None:
            cand_next = args.output_dir / f"leaf_{leaf+1:04d}.json"
            if cand_next.exists():
                next_data = json.loads(cand_next.read_text(encoding="utf-8"))

        rep = audit_leaf(leaf, loaded_leaves[leaf], layout, next_leaf_data=next_data)
        reports.append(rep)
        (args.audit_dir / f"audit_leaf_{leaf:04d}.json").write_text(
            json.dumps(rep, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        print(json.dumps({
            "leaf_num": leaf,
            "passed": rep["passed"],
            "col_summary": [
                {
                    "col": ca["col_index"],
                    "entries": ca["entries_count"],
                    "vision_lines": ca["vision_lines"],
                    "reported_lines": ca["reported_lines"],
                    "issues": len(ca["issues"]),
                }
                for ca in rep["column_audits"]
            ],
            "catchword_ok": rep["catchword_check"]["passed"] if rep["catchword_check"] else None,
            "placeholders": len(rep["placeholder_hits"]),
        }), flush=True)

        if rep["layout_type"] == "three_column_dictionary":
            for ca in rep["column_audits"]:
                if args.verify_all or (args.verify_flagged and not ca["passed"]):
                    cols_to_verify.append((leaf, ca["col_index"], ca["issues"]))

    if cols_to_verify:
        print(f"Running Pass-2 verifier ({args.verifier_model}/{args.verifier_effort}) on {len(cols_to_verify)} columns...", flush=True)
        updated_leaves = set()
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            futs = {}
            for leaf, cidx, issues in cols_to_verify:
                draft_path = args.pass1_dir / f"leaf_{leaf:04d}_col{cidx}.json"
                draft_col = json.loads(draft_path.read_text(encoding="utf-8"))
                fut = pool.submit(
                    run_pass2_agy_verifier,
                    leaf, cidx, args.tiles_dir, draft_col, issues,
                    args.verifier_model, args.verifier_effort,
                )
                futs[fut] = (leaf, cidx)

            for fut in as_completed(futs):
                leaf, cidx = futs[fut]
                try:
                    payload, telemetry = fut.result()
                    vcol = payload.get("verified_column", payload)
                    vcol["leaf_num"] = leaf
                    vcol["col_index"] = cidx
                    corrections = payload.get("corrections", [])
                    vpath = args.verified_dir / f"leaf_{leaf:04d}_col{cidx}_verified.json"
                    vpath.write_text(json.dumps(vcol, indent=2, ensure_ascii=False), encoding="utf-8")
                    (args.audit_dir / f"pass2_leaf_{leaf:04d}_col{cidx}.json").write_text(
                        json.dumps({"corrections": corrections, "telemetry": telemetry}, indent=2, ensure_ascii=False),
                        encoding="utf-8",
                    )
                    updated_leaves.add(leaf)
                    print(json.dumps({
                        "pass2": True,
                        "leaf_num": leaf,
                        "col_index": cidx,
                        "corrections_count": len(corrections),
                        "duration_seconds": telemetry["duration_seconds"],
                    }), flush=True)
                except Exception as exc:
                    print(json.dumps({"pass2_error": str(exc), "leaf_num": leaf, "col_index": cidx}), file=sys.stderr, flush=True)

        # Re-assemble verified leaves
        for leaf in sorted(updated_leaves):
            layout = json.loads((args.tiles_dir / f"leaf_{leaf:04d}" / "layout.json").read_text(encoding="utf-8"))
            col_payloads = []
            for c in (1, 2, 3):
                vp = args.verified_dir / f"leaf_{leaf:04d}_col{c}_verified.json"
                pp = args.pass1_dir / f"leaf_{leaf:04d}_col{c}.json"
                src = vp if vp.exists() else pp
                if src.exists():
                    col_payloads.append(json.loads(src.read_text(encoding="utf-8")))
            if len(col_payloads) == 3:
                leaf_obj = assemble_leaf(leaf, layout, col_payloads)
                (args.verified_dir / f"leaf_{leaf:04d}.json").write_text(
                    json.dumps(leaf_obj, indent=2, ensure_ascii=False), encoding="utf-8"
                )


if __name__ == "__main__":
    main()
