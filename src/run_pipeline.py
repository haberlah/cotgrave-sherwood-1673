#!/usr/bin/env python3
"""
End-to-End Orchestrator for Randle Cotgrave & Robert Sherwood's 1673
A French and English Dictionary (815 leaves).

Runs:
  Stage 1: OpenCV 3-column deskew + 1:1 overlapping tile slicing + Apple Vision line anchoring
  Stage 2: Pass-1 column-by-column structured transcription (`gemini-4-argon-medium`, ThreadPoolExecutor(10))
  Stage 3: Automated 5-gate audit + Pass-2 1:1 re-verification (`gemini-4-argon-low`) on flagged columns
  Stage 4: Cross-page continuation stitching & final corpus JSONL export
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

from stage2_transcribe import join_continuation, parse_leaf_spec

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = PROJECT_ROOT / "src"


def run_step(cmd: List[str], label: str) -> None:
    print(f"\n=== {label} ===", flush=True)
    print("CMD:", " ".join(cmd), flush=True)
    t0 = time.time()
    proc = subprocess.run(cmd)
    if proc.returncode != 0:
        raise RuntimeError(f"{label} failed with exit code {proc.returncode}")
    print(f"=== {label} completed in {time.time() - t0:.1f}s ===", flush=True)


def export_corpus(
    leaves: List[int],
    output_dir: Path,
    verified_dir: Path,
    export_dir: Path,
) -> Dict[str, Any]:
    """
    Merge verified leaves (falling back to Pass-1 where verified not needed),
    stitch cross-page continuations (leaf[n].col3[-1] + leaf[n+1].col1.leading_continuation_text),
    and write:
      - cotgrave_1673_leaves.jsonl (one JSON object per leaf)
      - cotgrave_1673_entries.jsonl (one JSON object per stitched dictionary entry)
    """
    export_dir.mkdir(parents=True, exist_ok=True)
    leaves_jsonl = export_dir / "cotgrave_1673_leaves.jsonl"
    entries_jsonl = export_dir / "cotgrave_1673_entries.jsonl"

    loaded: List[Dict[str, Any]] = []
    for leaf in leaves:
        vp = verified_dir / f"leaf_{leaf:04d}.json"
        pp = output_dir / f"leaf_{leaf:04d}.json"
        src = vp if vp.exists() else pp
        if src.exists():
            obj = json.loads(src.read_text(encoding="utf-8"))
            obj["_source_pass"] = "pass2_verified" if src == vp else "pass1"
            loaded.append(obj)

    total_entries = 0
    cross_col_stitches = 0
    cross_page_stitches = 0

    with open(leaves_jsonl, "w", encoding="utf-8") as lf, open(entries_jsonl, "w", encoding="utf-8") as ef:
        pending_entry: Dict[str, Any] | None = None

        for leaf_obj in loaded:
            lf.write(json.dumps(leaf_obj, ensure_ascii=False) + "\n")
            if leaf_obj.get("layout_type") != "three_column_dictionary":
                if pending_entry is not None:
                    ef.write(json.dumps(pending_entry, ensure_ascii=False) + "\n")
                    total_entries += 1
                    pending_entry = None
                continue

            leaf_num = leaf_obj["leaf_num"]
            part = leaf_obj.get("part")
            for col in leaf_obj.get("columns", []):
                cidx = col["col_index"]
                cont = col.get("leading_continuation_text")
                if cont and pending_entry is not None:
                    pending_entry["raw_entry"] = join_continuation(pending_entry.get("raw_entry", ""), cont)
                    pending_entry["target_gloss"] = join_continuation(pending_entry.get("target_gloss", ""), cont)
                    pending_entry["continued_on"] = {"leaf_num": leaf_num, "col_index": cidx}
                    if pending_entry["leaf_num"] == leaf_num:
                        cross_col_stitches += 1
                    else:
                        cross_page_stitches += 1
                    ef.write(json.dumps(pending_entry, ensure_ascii=False) + "\n")
                    total_entries += 1
                    pending_entry = None
                elif pending_entry is not None:
                    ef.write(json.dumps(pending_entry, ensure_ascii=False) + "\n")
                    total_entries += 1
                    pending_entry = None

                entries = col.get("entries", [])
                trailing = bool(col.get("trailing_incomplete_entry", False))
                for idx, ent in enumerate(entries):
                    rec = {
                        "leaf_num": leaf_num,
                        "col_index": cidx,
                        "header": col.get("header"),
                        "part": part,
                        **ent,
                    }
                    if idx == len(entries) - 1 and trailing:
                        pending_entry = rec
                    else:
                        ef.write(json.dumps(rec, ensure_ascii=False) + "\n")
                        total_entries += 1

        if pending_entry is not None:
            ef.write(json.dumps(pending_entry, ensure_ascii=False) + "\n")
            total_entries += 1

    stats = {
        "leaves_exported": len(loaded),
        "total_entries": total_entries,
        "cross_column_stitches": cross_col_stitches,
        "cross_page_stitches": cross_page_stitches,
        "leaves_jsonl": str(leaves_jsonl),
        "entries_jsonl": str(entries_jsonl),
    }
    (export_dir / "export_summary.json").write_text(json.dumps(stats, indent=2), encoding="utf-8")
    return stats


def main() -> None:
    parser = argparse.ArgumentParser(description="Run full Cotgrave 1673 OCR pipeline.")
    parser.add_argument("--leaves", required=True, help="Leaf range, e.g. 0-814 or 154,612,746")
    parser.add_argument("--slice-workers", type=int, default=4)
    parser.add_argument("--ocr-workers", type=int, default=10)
    parser.add_argument("--audit-workers", type=int, default=6)
    parser.add_argument("--skip-stage1", action="store_true")
    parser.add_argument("--skip-existing", action="store_true", default=True)
    parser.add_argument("--verify-all", action="store_true")
    args = parser.parse_args()

    py = sys.executable
    if not args.skip_stage1:
        run_step(
            [py, str(SRC_DIR / "stage1_slice.py"), "--leaves", args.leaves, "--workers", str(args.slice_workers)],
            "Stage 1: OpenCV Slicing & Apple Vision Line Anchors",
        )

    cmd2 = [
        py, str(SRC_DIR / "stage2_transcribe.py"),
        "--leaves", args.leaves,
        "--workers", str(args.ocr_workers),
    ]
    if args.skip_existing:
        cmd2.append("--skip-existing")
    run_step(cmd2, "Stage 2: Pass-1 Structured Transcription (gemini-4-argon-medium)")

    cmd3 = [
        py, str(SRC_DIR / "stage3_audit.py"),
        "--leaves", args.leaves,
        "--workers", str(args.audit_workers),
        "--verify-all" if args.verify_all else "--verify-flagged",
    ]
    run_step(cmd3, "Stage 3: Automated Quality-Gate Audit & Pass-2 Verification")

    leaves = parse_leaf_spec(args.leaves)
    stats = export_corpus(
        leaves=leaves,
        output_dir=PROJECT_ROOT / "output" / "leaves",
        verified_dir=PROJECT_ROOT / "output" / "verified",
        export_dir=PROJECT_ROOT / "output" / "corpus",
    )
    print("\n=== Stage 4: Corpus Export ===", flush=True)
    print(json.dumps(stats, indent=2), flush=True)

    run_step(
        [py, str(SRC_DIR / "build_corpus_data.py")],
        "Stage 5a: Build SQLite FTS5 DB, Canonical JSON & Python Glossary",
    )
    run_step(
        [py, str(SRC_DIR / "build_excel_workbook.py")],
        "Stage 5b: Generate 6-Sheet 1673 FR-EN.xlsx Workbook",
    )
    run_step(
        [py, str(SRC_DIR / "build_portable_app.py")],
        "Stage 5c: Build Portable Paper HTML App & WebP Facsimiles",
    )


if __name__ == "__main__":
    main()
