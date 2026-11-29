#!/usr/bin/env python3
"""
Resumable, Checkpointed Full-Book (815-Leaf) Stage 2-5 Orchestrator for 1673 FR-EN.

Processes leaves 0..814 in batches of 25 leaves:
  1. Stage 2 Pass-1 (`gemini-4-argon-medium`, ThreadPoolExecutor(10), --skip-existing)
  2. Stage 3 Automated 5-Gate Audit + Pass-2 (`gemini-4-argon-low`) on flagged columns
  3. Live Rebuild of SQLite FTS5 DB, Canonical JSON, Python Glossary, 6-sheet `1673 FR-EN.xlsx`,
     and portable Paper HTML app (`dist/`) after every batch so http://127.0.0.1:8673/ updates live.
  4. Writes live telemetry to `work/full_run_progress.json`.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = PROJECT_ROOT / "src"
WORK_DIR = PROJECT_ROOT / "work"
PROGRESS_PATH = WORK_DIR / "full_run_progress.json"


def run_cmd(cmd: List[str], env: Dict[str, str], allow_fail: bool = False) -> int:
    proc = subprocess.run(cmd, env=env)
    if proc.returncode != 0 and not allow_fail:
        raise RuntimeError(f"Command exited {proc.returncode}: {' '.join(cmd)}")
    return proc.returncode


def rebuild_deliverables(py: str, env: Dict[str, str], build_xlsx: bool = True) -> None:
    run_cmd([py, str(SRC_DIR / "build_corpus_data.py")], env)
    if build_xlsx:
        run_cmd([py, str(SRC_DIR / "build_excel_workbook.py")], env)
    run_cmd([py, str(SRC_DIR / "build_portable_app.py")], env)


def main() -> None:
    parser = argparse.ArgumentParser(description="Checkpointed full 815-leaf Stage 2-5 runner.")
    parser.add_argument("--start", type=int, default=0)
    parser.add_argument("--end", type=int, default=814)
    parser.add_argument("--batch-size", type=int, default=25)
    parser.add_argument("--ocr-workers", type=int, default=10)
    parser.add_argument("--audit-workers", type=int, default=6)
    args = parser.parse_args()

    py = sys.executable
    env = dict(os.environ)
    env["PYTHONPATH"] = str(SRC_DIR)

    total_leaves = args.end - args.start + 1
    batches = []
    cur = args.start
    while cur <= args.end:
        b_end = min(args.end, cur + args.batch_size - 1)
        batches.append((cur, b_end))
        cur = b_end + 1

    t_global = time.time()
    batch_logs: List[Dict[str, Any]] = []

    for b_idx, (b_start, b_end) in enumerate(batches, start=1):
        spec = f"{b_start}-{b_end}"
        t0 = time.time()
        print(f"\n================ BATCH {b_idx}/{len(batches)}: leaves {spec} ================", flush=True)

        # Stage 2 (resumable, continue even if 1 column fails so we can retry later)
        rc2 = run_cmd(
            [
                py, str(SRC_DIR / "stage2_transcribe.py"),
                "--leaves", spec,
                "--workers", str(args.ocr_workers),
                "--skip-existing",
            ],
            env,
            allow_fail=True,
        )

        # Stage 3 audit + Pass-2 verification on any flagged columns in this batch (plus boundary leaf b_start-1 for catchword!)
        audit_start = max(args.start, b_start - 1)
        rc3 = run_cmd(
            [
                py, str(SRC_DIR / "stage3_audit.py"),
                "--leaves", f"{audit_start}-{b_end}",
                "--workers", str(args.audit_workers),
                "--verify-flagged",
            ],
            env,
            allow_fail=True,
        )

        # Live rebuild of SQLite, JSON, Python glossary, XLSX (every batch while <200 leaves, then every 4th batch + final for speed), and HTML app
        leaves_done = len(list((PROJECT_ROOT / "output" / "leaves").glob("leaf_[0-9][0-9][0-9][0-9].json")))
        do_xlsx = (leaves_done <= 200) or (b_idx % 4 == 0) or (b_idx == len(batches))
        rebuild_deliverables(py, env, build_xlsx=do_xlsx)

        elapsed_b = round(time.time() - t0, 1)
        elapsed_tot = round(time.time() - t_global, 1)
        entry = {
            "batch": f"{b_idx}/{len(batches)}",
            "leaves": spec,
            "stage2_rc": rc2,
            "stage3_rc": rc3,
            "leaves_done_total": leaves_done,
            "batch_seconds": elapsed_b,
            "elapsed_total_seconds": elapsed_tot,
            "updated_at_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        batch_logs.append(entry)
        PROGRESS_PATH.write_text(
            json.dumps(
                {
                    "status": "running" if b_idx < len(batches) else "finishing",
                    "target_range": f"{args.start}-{args.end}",
                    "leaves_done": leaves_done,
                    "leaves_total": total_leaves,
                    "pct_complete": round((leaves_done / max(1, total_leaves)) * 100.0, 1),
                    "latest_batch": entry,
                    "batches_completed": len(batch_logs),
                    "batches_total": len(batches),
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        print(json.dumps(entry), flush=True)

    # Final retry sweep for any missing leaves/columns + global catchword audit + full rebuild
    print("\n================ FINAL RETRY & GLOBAL AUDIT SWEEP ================", flush=True)
    run_cmd(
        [
            py, str(SRC_DIR / "stage2_transcribe.py"),
            "--leaves", f"{args.start}-{args.end}",
            "--workers", str(args.ocr_workers),
            "--skip-existing",
        ],
        env,
        allow_fail=True,
    )
    run_cmd(
        [
            py, str(SRC_DIR / "stage3_audit.py"),
            "--leaves", f"{args.start}-{args.end}",
            "--workers", str(args.audit_workers),
            "--verify-flagged",
        ],
        env,
        allow_fail=True,
    )
    rebuild_deliverables(py, env, build_xlsx=True)
    run_cmd([py, str(SRC_DIR / "build_share_zip.py")], env)

    leaves_final = len(list((PROJECT_ROOT / "output" / "leaves").glob("leaf_[0-9][0-9][0-9][0-9].json")))
    final_summary = {
        "status": "complete",
        "target_range": f"{args.start}-{args.end}",
        "leaves_done": leaves_final,
        "leaves_total": total_leaves,
        "pct_complete": round((leaves_final / max(1, total_leaves)) * 100.0, 1),
        "elapsed_total_seconds": round(time.time() - t_global, 1),
        "finished_at_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    PROGRESS_PATH.write_text(json.dumps(final_summary, indent=2), encoding="utf-8")
    print(json.dumps(final_summary, indent=2), flush=True)


if __name__ == "__main__":
    main()
