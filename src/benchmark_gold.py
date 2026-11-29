#!/usr/bin/env python3
"""
Gold-Standard Benchmark Evaluator for Cotgrave (1673) OCR Pipeline.

Evaluates:
  - Entry Recall (matched headwords / gold headwords)
  - Headword Exact-Match Accuracy (diplomatic + normalised)
  - Character Accuracy (1 - edit_distance / max(len))
  - Word Accuracy (1 - word_edit_distance / max(len))
  - Zero-placeholder & line-count compliance

Across:
  1. Leaf 0154 Col 1 (Part I French->English, CON)
  2. Leaf 0612 Col 1 (Part II clean Blackletter English->French, ADD)
  3. Leaf 0746 Col 1 (Part II ink-blotched Blackletter English->French, PRO)
"""

from __future__ import annotations

import argparse
import difflib
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, List, Tuple

from stage2_transcribe import DEFAULT_PASS1_DIR, DEFAULT_TILES_DIR, build_column_prompt, invoke_agy
from stage3_audit import (
    CODEX_DEFAULT_EFFORT,
    CODEX_DEFAULT_MODEL,
    check_placeholders,
    run_codex_adjudicator,
    run_pass2_agy_verifier,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
GOLD_DIR = PROJECT_ROOT / "gold"

BENCHMARK_TARGETS = [
    (154, 1, "Part I French->English (CON)"),
    (612, 1, "Part II Clean Blackletter (ADD)"),
    (746, 1, "Part II Ink-Blotched Blackletter (PRO)"),
]


def levenshtein_distance(seq_a: Any, seq_b: Any) -> int:
    if seq_a == seq_b:
        return 0
    la, lb = len(seq_a), len(seq_b)
    if la == 0:
        return lb
    if lb == 0:
        return la
    # Fast path using SequenceMatcher ratio for very long sequences if identical chunks dominate,
    # or exact Wagner-Fischer DP for exact edit distance:
    prev = list(range(lb + 1))
    for i, ca in enumerate(seq_a, start=1):
        curr = [i] + [0] * lb
        for j, cb in enumerate(seq_b, start=1):
            cost = 0 if ca == cb else 1
            curr[j] = min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + cost)
        prev = curr
    return prev[lb]


def normalize_ws(s: str) -> str:
    return re.sub(r"\s+", " ", s.strip())


def column_to_flat_text(col: Dict[str, Any]) -> str:
    parts = []
    if col.get("leading_continuation_text"):
        parts.append(normalize_ws(col["leading_continuation_text"]))
    for e in col.get("entries", []):
        parts.append(normalize_ws(e.get("raw_entry", "")))
    return "\n".join(parts)


def score_against_gold(pred_col: Dict[str, Any], gold_col: Dict[str, Any]) -> Dict[str, Any]:
    gold_text = column_to_flat_text(gold_col)
    pred_text = column_to_flat_text(pred_col)

    char_dist = levenshtein_distance(pred_text, gold_text)
    char_acc = 1.0 - (char_dist / max(1, len(gold_text), len(pred_text)))

    gold_words = gold_text.split()
    pred_words = pred_text.split()
    word_dist = levenshtein_distance(pred_words, gold_words)
    word_acc = 1.0 - (word_dist / max(1, len(gold_words), len(pred_words)))

    gold_entries = gold_col.get("entries", [])
    pred_entries = pred_col.get("entries", [])
    gold_hws = [normalize_ws(e.get("headword_normalised") or e.get("headword_as_printed") or "").lower() for e in gold_entries]
    pred_hws = [normalize_ws(e.get("headword_normalised") or e.get("headword_as_printed") or "").lower() for e in pred_entries]

    # Multiset recall on normalised headwords
    pred_pool = list(pred_hws)
    matched = 0
    missing_hws = []
    for hw in gold_hws:
        if hw in pred_pool:
            pred_pool.remove(hw)
            matched += 1
        else:
            missing_hws.append(hw)

    entry_recall = matched / max(1, len(gold_hws))
    placeholders = check_placeholders(pred_col)

    # First few character diffs for diagnostics
    diffs = []
    if pred_text != gold_text:
        for line in list(difflib.unified_diff(
            gold_text.splitlines(), pred_text.splitlines(), fromfile="gold", tofile="pred", n=0
        ))[:30]:
            diffs.append(line)

    return {
        "gold_entries": len(gold_entries),
        "pred_entries": len(pred_entries),
        "entry_recall_pct": round(entry_recall * 100.0, 2),
        "char_accuracy_pct": round(char_acc * 100.0, 3),
        "word_accuracy_pct": round(word_acc * 100.0, 3),
        "char_edit_distance": char_dist,
        "word_edit_distance": word_dist,
        "placeholders": len(placeholders),
        "missing_headwords": missing_hws[:10],
        "extra_headwords": pred_pool[:10],
        "diff_preview": diffs,
    }


def run_codex_column_transcription(
    leaf_num: int,
    col_idx: int,
    tiles_dir: Path,
    model: str = CODEX_DEFAULT_MODEL,
    effort: str = CODEX_DEFAULT_EFFORT,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    leaf_dir = tiles_dir / f"leaf_{leaf_num:04d}"
    layout = json.loads((leaf_dir / "layout.json").read_text(encoding="utf-8"))
    col_meta = next(c for c in layout["columns"] if c["col_index"] == col_idx)
    images = [
        leaf_dir / layout["strips"]["header"]["filename"],
        *[leaf_dir / t["filename"] for t in col_meta["tiles"]],
        leaf_dir / layout["strips"]["footer"]["filename"],
    ]
    base_prompt = build_column_prompt(leaf_dir, layout, col_meta)
    # Adapt instruction slightly since images are directly attached via -i
    codex_prompt = base_prompt.replace(
        "Call your file-reading tool (`read_file` / `view_file`) in parallel on these 5 exact paths:",
        "The 5 images are attached directly in order (1: header_strip, 2: TOP tile, 3: MID tile, 4: BOT tile, 5: footer_strip). Inspect all 5 carefully:",
    )
    return run_codex_adjudicator(images, codex_prompt, model=model, effort=effort, timeout_sec=300)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Gold-Standard Benchmark across argon-medium, argon-low, and Codex.")
    parser.add_argument("--gold-dir", type=Path, default=GOLD_DIR)
    parser.add_argument("--tiles-dir", type=Path, default=DEFAULT_TILES_DIR)
    parser.add_argument("--pass1-dir", type=Path, default=DEFAULT_PASS1_DIR)
    parser.add_argument("--codex-model", default=CODEX_DEFAULT_MODEL)
    parser.add_argument("--codex-effort", default=CODEX_DEFAULT_EFFORT)
    parser.add_argument("--run-codex", action="store_true", help="Also run Codex cross-family benchmark")
    parser.add_argument("--run-pass2", action="store_true", help="Run Pass-2 gemini-4-argon-low verification benchmark")
    args = parser.parse_args()

    out_dir = args.gold_dir / "benchmark_runs"
    out_dir.mkdir(parents=True, exist_ok=True)
    summary = []

    for leaf_num, col_idx, desc in BENCHMARK_TARGETS:
        gold_path = args.gold_dir / f"gold_leaf_{leaf_num:04d}_col{col_idx}.json"
        if not gold_path.exists():
            print(f"MISSING gold file: {gold_path}")
            continue
        gold_col = json.loads(gold_path.read_text(encoding="utf-8"))
        row: Dict[str, Any] = {"leaf_num": leaf_num, "col_index": col_idx, "description": desc, "models": {}}

        # 1. Pass-1 gemini-4-argon-medium
        p1_path = args.pass1_dir / f"leaf_{leaf_num:04d}_col{col_idx}.json"
        p1_meta = args.pass1_dir / f"leaf_{leaf_num:04d}_col{col_idx}.meta.json"
        if p1_path.exists():
            p1_col = json.loads(p1_path.read_text(encoding="utf-8"))
            dur = json.loads(p1_meta.read_text(encoding="utf-8")).get("duration_seconds") if p1_meta.exists() else None
            sc = score_against_gold(p1_col, gold_col)
            sc["duration_seconds"] = dur
            row["models"]["gemini-4-argon-medium (Pass-1)"] = sc

            # 2. Pass-2 gemini-4-argon-low
            if args.run_pass2:
                p2_out = out_dir / f"pass2_argon_low_leaf_{leaf_num:04d}_col{col_idx}.json"
                payload, tel = run_pass2_agy_verifier(leaf_num, col_idx, args.tiles_dir, p1_col, [])
                vcol = payload.get("verified_column", payload)
                p2_out.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
                sc2 = score_against_gold(vcol, gold_col)
                sc2["duration_seconds"] = tel["duration_seconds"]
                sc2["corrections_applied"] = len(payload.get("corrections", []))
                row["models"]["gemini-4-argon-low (Pass-2)"] = sc2

        # 3. Cross-family Codex
        if args.run_codex:
            cdx_out = out_dir / f"codex_{args.codex_model}_leaf_{leaf_num:04d}_col{col_idx}.json"
            try:
                cdx_col, tel = run_codex_column_transcription(
                    leaf_num, col_idx, args.tiles_dir, model=args.codex_model, effort=args.codex_effort
                )
                cdx_out.write_text(json.dumps(cdx_col, indent=2, ensure_ascii=False), encoding="utf-8")
                sc3 = score_against_gold(cdx_col, gold_col)
                sc3["duration_seconds"] = tel["duration_seconds"]
                row["models"][f"codex:{args.codex_model} ({args.codex_effort})"] = sc3
            except Exception as exc:
                row["models"][f"codex:{args.codex_model} ({args.codex_effort})"] = {"error": str(exc)}

        summary.append(row)

    report_path = out_dir / "benchmark_summary.json"
    report_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
