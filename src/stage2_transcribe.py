#!/usr/bin/env python3
"""
Stage 2: Pass-1 Column-by-Column Structured Lexicographical Transcription
using Antigravity CLI (`agy`) in a ThreadPoolExecutor(max_workers=10) pool.

Primary workhorse: gemini-4-argon-medium (--effort medium)
Outputs strict per-column JSON and assembled leaf JSON matching the Cotgrave (1673) schema.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_TILES_DIR = PROJECT_ROOT / "work" / "tiles"
DEFAULT_PASS1_DIR = PROJECT_ROOT / "work" / "pass1"
DEFAULT_OUTPUT_DIR = PROJECT_ROOT / "output" / "leaves"

PRIMARY_MODEL = "gemini-4-argon-medium"
PRIMARY_EFFORT = "medium"


def build_column_prompt(
    leaf_dir: Path,
    layout: Dict[str, Any],
    col_meta: Dict[str, Any],
) -> str:
    leaf_num = layout["leaf_num"]
    col_idx = col_meta["col_index"]
    header_path = leaf_dir / layout["strips"]["header"]["filename"]
    footer_path = leaf_dir / layout["strips"]["footer"]["filename"]
    tile_paths = [leaf_dir / t["filename"] for t in col_meta["tiles"]]

    # Build compact Apple Vision line-count checklist (ONLY for line-coverage verification)
    vs = col_meta.get("vision_summary", {})
    dedup_count = vs.get("dedup_line_count", 0)
    lines = vs.get("lines", [])
    sample_anchors = []
    if lines:
        # Provide first 2, last 2, and every ~10th line index as structural y-anchors
        indices = sorted(set([0, 1, len(lines) - 2, len(lines) - 1] + list(range(0, len(lines), 10))))
        for idx in indices:
            if 0 <= idx < len(lines):
                ln = lines[idx]
                sample_anchors.append(
                    f"  L{ln['col_line_index']:02d} ({'/'.join(ln['tiles'])}): {ln['anchor_text'][:70]}"
                )
    anchors_block = "\n".join(sample_anchors) if sample_anchors else "  (unavailable)"

    part_hint = (
        "Likely Part I (Cotgrave French -> English: Roman headwords, italic English glosses)"
        if leaf_num <= 605
        else "Likely Part II (Sherwood English -> French: Roman particles + Blackletter/Gothic core English headwords, italic French glosses)"
    )

    return f"""You are a scholarly 17th-century historical lexicographer performing 100% verbatim, zero-hallucination OCR and structured extraction for Randle Cotgrave & Robert Sherwood's 1673 *A French and English Dictionary*.

TASK: Transcribe **Leaf {leaf_num:04d}, Column {col_idx} (of 3)** ONLY.
Context hint: {part_hint} (verify directly from the images).

STEP 1 — INSPECT ALL 5 IMAGES IN PARALLEL:
Call your file-reading tool (`read_file` / `view_file`) in parallel on these 5 exact paths:
1. Header strip (3-letter running headers across Col 1 | Col 2 | Col 3): `{header_path}`
2. Column {col_idx} TOP tile (0%..38%): `{tile_paths[0]}`
3. Column {col_idx} MID tile (31%..69%, overlaps TOP & BOT): `{tile_paths[1]}`
4. Column {col_idx} BOT tile (62%..100%): `{tile_paths[2]}`
5. Footer strip (bottom of columns, printer's signature & catchword): `{footer_path}`

APPLE VISION LINE-COUNT CHECKLIST (NOISY MODERN OCR — DO NOT COPY ITS SPELLING! Use ONLY to verify you did not skip any printed line across the TOP/MID/BOT overlaps):
- Expected printed lines in Column {col_idx}: ~{dedup_count} lines.
{anchors_block}

CRITICAL TRANSCRIPTION RULES:
1. **100% Verbatim 17th-Century Orthography**:
   - Strictly distinguish medial long-s (`ſ`) from `f` (`Conſiſtence` vs `Confire`, `ſetling` vs `fetters`, `Prevoſt`, `Promiſcuous`, `Advertiſed`).
   - Preserve exact accents & diacritics (`é`, `è`, `ê`, `ë`, `à`, `ù`, `ç`, `æ`, `œ`), early-modern `u/v` and `i/j` (`Vn`, `iuſte`), daggers (`†` for obsolete words), asterisks (`*`), colons (`:`), semicolons (`;`), parentheses, and abbreviations (`: m.`, `: f.`, `: m. ée : f.`, `Prov.`, `Voyez`, `See`, `Look`).
   - Ignore faint verso bleed-through (mirror-image ghost characters from the reverse side of thin paper).
2. **Headword & Typeface Extraction**:
   - **Part I (French -> English)**: Primary headwords are in ROMAN (`headword_typeface: "roman"`), gender/morphology markers follow in Roman (`pos_or_gender`), and English definitions are in ITALIC (`target_gloss`). Sub-entries, French idioms, proverbs (`Prov.`), and phrases under a headword should be emitted as separate entries with `"is_subentry_or_idiom": true` and `"parent_headword"` set to the main lemma.
   - **Part II (Sherwood English -> French)**: Surrounding particles (`A `, `An `, `To `, `The `) are in Roman while the CORE ENGLISH LEMMA is in 17th-century BLACKLETTER/GOTHIC (`headword_typeface: "blackletter"`). Set `headword_as_printed` to the core Blackletter lemma (or full headword if printed in Roman/Blackletter), `headword_normalised` to its modern `s`-normalised spelling (replacing `ſ` with `s`), and `raw_entry` to the COMPLETE verbatim entry including leading particles and italic French gloss.
3. **Alphabetical & Bilingual Self-Check (ZERO HALLUCINATION, ZERO PLACEHOLDERS)**:
   - Every primary headword MUST fit the alphabetical progression under Column {col_idx}'s 3-letter running header AND agree semantically with its paired bilingual translation.
   - If microfilm ink blotching makes a Blackletter glyph visually dense (e.g. `Promiſcuous` vs `Promiſtuous`, `Promptuary`), verify it against its italic translation (`Promiſcuë.`, `Promptuaire.`) and surrounding alphabetical lemmas.
   - NEVER output `[...]`, `[illegible]`, `[truncated]`, or summaries. Every single printed line and entry in Column {col_idx} must be transcribed completely.
4. **Overlap Deduplication & Column Boundaries**:
   - `TOP`, `MID`, and `BOT` overlap by ~7%. Stitch across the overlap seamlessly so NO entry is duplicated and NO entry or wrapped line is dropped.
   - If the top of Column {col_idx} starts mid-entry (continuing from the previous column/page), put that exact continuation text in `"leading_continuation_text"` (NOT inside `entries`). Otherwise set `"leading_continuation_text": null`.
   - If the very last entry at the bottom of Column {col_idx} breaks off mid-entry / mid-word (to continue at the top of the next column/page), include its printed portion as the last element of `entries` and set `"trailing_incomplete_entry": true` (else `false`).
   - Printer's signature marks (e.g. `S 2`, `Aaaaa 2`) and bottom-right catchwords (e.g. `Mary`, `Advertiſed.`, `To`) at the bottom of Column 3 belong ONLY in `"signature"` and `"catchword"` — NEVER inside `entries`!

OUTPUT FORMAT:
Return ONLY a single valid JSON object (no markdown prose before or after) matching this exact structure:
{{
  "leaf_num": {leaf_num},
  "col_index": {col_idx},
  "part": "french_to_english | english_to_french | front_matter | back_matter",
  "header": "3-letter header directly above Column {col_idx}, e.g. CON",
  "all_three_headers": ["COL1_HDR", "COL2_HDR", "COL3_HDR"],
  "signature": "printer signature mark if visible on this leaf/column footer, else null",
  "catchword": "bottom-right catchword if visible on this leaf/column footer, else null",
  "printed_line_count": 84,
  "leading_continuation_text": "exact continuation text at top of Column {col_idx}, or null",
  "entries": [
    {{
      "raw_entry": "Verbatim diplomatic transcription of the full entry",
      "headword_as_printed": "Headword preserving long-s ſ and 1673 spelling",
      "headword_normalised": "Normalised headword (ſ -> s)",
      "headword_typeface": "roman | blackletter | italic",
      "pos_or_gender": "f. or m. or m. ée : f. or null",
      "is_obsolete_dagger": false,
      "is_subentry_or_idiom": false,
      "parent_headword": null,
      "target_gloss": "Verbatim translation / gloss portion of the entry",
      "cross_references": []
    }}
  ],
  "trailing_incomplete_entry": false
}}
"""


def build_non3col_prompt(leaf_dir: Path, layout: Dict[str, Any]) -> str:
    leaf_num = layout["leaf_num"]
    overview_path = leaf_dir / layout["overview"]["filename"]
    tile_paths = [leaf_dir / t["filename"] for t in layout["columns"][0]["tiles"]]
    return f"""You are a scholarly 17th-century historical lexicographer transcribing non-3-column front/back matter (Title page, Epistle Dedicatory, Preface, Grammatical Tables, or Blank leaf) from Randle Cotgrave & Robert Sherwood's 1673 *A French and English Dictionary*.

TASK: Classify and transcribe **Leaf {leaf_num:04d}**.
Open and inspect ALL 4 images in parallel using your file-reading tool:
1. Full page overview: `{overview_path}`
2. Top band: `{tile_paths[0]}`
3. Mid band: `{tile_paths[1]}`
4. Bot band: `{tile_paths[2]}`

Return ONLY a single valid JSON object (no prose outside JSON):
{{
  "leaf_num": {leaf_num},
  "part": "front_matter | back_matter | blank",
  "page_subtype": "title_page | epistle | grammar | errata | blank | other",
  "running_headers": [],
  "signature": "signature mark if present else null",
  "catchword": "catchword if present else null",
  "full_text": "100% verbatim diplomatic transcription preserving long-s ſ, line breaks, accents, and punctuation (empty string if blank)"
}}
"""


def extract_json_payload(raw_text: str) -> Dict[str, Any]:
    text = raw_text.strip()
    # Strip markdown code fences if present
    fence_match = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, flags=re.DOTALL)
    if fence_match:
        text = fence_match.group(1).strip()
    else:
        first_brace = text.find("{")
        last_brace = text.rfind("}")
        if first_brace != -1 and last_brace != -1 and last_brace > first_brace:
            text = text[first_brace : last_brace + 1]
    return json.loads(text)


def invoke_agy(
    prompt: str,
    add_dir: Path,
    model: str = PRIMARY_MODEL,
    effort: str = PRIMARY_EFFORT,
    timeout_sec: int = 240,
    max_retries: int = 2,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """
    Invoke `agy` CLI and return (parsed_payload, cli_telemetry).
    """
    cmd = [
        "agy",
        "--model", model,
        "--effort", effort,
        "--disable-slash-commands",
        "--dangerously-skip-permissions",
        "--add-dir", str(add_dir),
        "--output-format", "json",
        "--print-timeout", f"{timeout_sec}s",
        "-p", prompt,
    ]
    last_err: Optional[Exception] = None
    for attempt in range(1, max_retries + 2):
        t0 = time.time()
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=timeout_sec + 30,
            )
            elapsed = round(time.time() - t0, 2)
            if proc.returncode != 0:
                raise RuntimeError(f"agy exited {proc.returncode}: {proc.stderr.strip()[:400]}")
            envelope = json.loads(proc.stdout)
            if envelope.get("status") != "SUCCESS":
                raise RuntimeError(f"agy status={envelope.get('status')}: {str(envelope)[:400]}")
            response_text = envelope.get("response", "")
            payload = extract_json_payload(response_text)
            telemetry = {
                "model": model,
                "effort": effort,
                "attempt": attempt,
                "duration_seconds": envelope.get("duration_seconds", elapsed),
                "num_turns": envelope.get("num_turns"),
                "usage": envelope.get("usage"),
                "conversation_id": envelope.get("conversation_id"),
            }
            return payload, telemetry
        except Exception as exc:
            last_err = exc
            if attempt <= max_retries:
                time.sleep(3 * attempt)
    raise RuntimeError(f"agy failed after {max_retries + 1} attempts: {last_err}")


def join_continuation(prev_raw: str, next_cont: str) -> str:
    a = prev_raw.rstrip()
    b = next_cont.lstrip()
    if a.endswith("-") and not a.endswith(" -"):
        return a[:-1] + b
    return a + " " + b


def assemble_leaf(
    leaf_num: int,
    layout: Dict[str, Any],
    col_payloads: List[Dict[str, Any]],
) -> Dict[str, Any]:
    col_payloads = sorted(col_payloads, key=lambda c: c["col_index"])
    parts = [c.get("part") for c in col_payloads if c.get("part")]
    part = max(set(parts), key=parts.count) if parts else "french_to_english"

    headers = []
    for idx, c in enumerate(col_payloads):
        hdr = c.get("header")
        if not hdr and isinstance(c.get("all_three_headers"), list) and len(c["all_three_headers"]) == 3:
            hdr = c["all_three_headers"][idx]
        headers.append(hdr or "")

    # Signature and catchword most reliably live at bottom of col 3 (or whichever column reported them)
    signature = next((c.get("signature") for c in reversed(col_payloads) if c.get("signature")), None)
    catchword = next((c.get("catchword") for c in reversed(col_payloads) if c.get("catchword")), None)

    columns_clean = []
    for c in col_payloads:
        columns_clean.append({
            "col_index": c["col_index"],
            "header": c.get("header") or headers[c["col_index"] - 1],
            "printed_line_count": c.get("printed_line_count"),
            "leading_continuation_text": c.get("leading_continuation_text"),
            "entries": c.get("entries", []),
            "trailing_incomplete_entry": bool(c.get("trailing_incomplete_entry", False)),
        })

    # Stitch intra-leaf cross-column continuations (col1 -> col2, col2 -> col3)
    stitched_continuations = []
    for i in range(len(columns_clean) - 1):
        cur_col = columns_clean[i]
        nxt_col = columns_clean[i + 1]
        cont = nxt_col.get("leading_continuation_text")
        if cont and cur_col["entries"]:
            last_entry = cur_col["entries"][-1]
            merged_raw = join_continuation(last_entry.get("raw_entry", ""), cont)
            merged_gloss = join_continuation(last_entry.get("target_gloss", ""), cont)
            stitched_continuations.append({
                "from_col": cur_col["col_index"],
                "to_col": nxt_col["col_index"],
                "headword_as_printed": last_entry.get("headword_as_printed"),
                "headword_normalised": last_entry.get("headword_normalised"),
                "merged_raw_entry": merged_raw,
                "merged_target_gloss": merged_gloss,
            })

    return {
        "leaf_num": leaf_num,
        "part": part,
        "layout_type": layout["layout_type"],
        "running_headers": headers,
        "signature": signature,
        "catchword": catchword,
        "columns": columns_clean,
        "stitched_continuations": stitched_continuations,
    }


def transcribe_column_task(
    leaf_num: int,
    col_idx: int,
    tiles_dir: Path,
    pass1_dir: Path,
    model: str,
    effort: str,
    timeout_sec: int,
    skip_existing: bool,
) -> Dict[str, Any]:
    leaf_dir = tiles_dir / f"leaf_{leaf_num:04d}"
    layout = json.loads((leaf_dir / "layout.json").read_text(encoding="utf-8"))
    out_path = pass1_dir / f"leaf_{leaf_num:04d}_col{col_idx}.json"
    meta_path = pass1_dir / f"leaf_{leaf_num:04d}_col{col_idx}.meta.json"

    if skip_existing and out_path.exists():
        data = json.loads(out_path.read_text(encoding="utf-8"))
        return {
            "leaf_num": leaf_num,
            "col_index": col_idx,
            "cached": True,
            "entries": len(data.get("entries", [])),
            "duration_seconds": 0.0,
        }

    col_meta = next(c for c in layout["columns"] if c["col_index"] == col_idx)
    prompt = build_column_prompt(leaf_dir, layout, col_meta)
    payload, telemetry = invoke_agy(
        prompt=prompt,
        add_dir=leaf_dir,
        model=model,
        effort=effort,
        timeout_sec=timeout_sec,
    )
    payload["leaf_num"] = leaf_num
    payload["col_index"] = col_idx
    out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    meta_path.write_text(json.dumps(telemetry, indent=2, ensure_ascii=False), encoding="utf-8")
    return {
        "leaf_num": leaf_num,
        "col_index": col_idx,
        "cached": False,
        "entries": len(payload.get("entries", [])),
        "printed_line_count": payload.get("printed_line_count"),
        "header": payload.get("header"),
        "duration_seconds": telemetry["duration_seconds"],
    }


def transcribe_non3col_task(
    leaf_num: int,
    tiles_dir: Path,
    pass1_dir: Path,
    output_dir: Path,
    model: str,
    effort: str,
    timeout_sec: int,
    skip_existing: bool,
) -> Dict[str, Any]:
    leaf_dir = tiles_dir / f"leaf_{leaf_num:04d}"
    layout = json.loads((leaf_dir / "layout.json").read_text(encoding="utf-8"))
    out_path = output_dir / f"leaf_{leaf_num:04d}.json"
    meta_path = pass1_dir / f"leaf_{leaf_num:04d}_non3col.meta.json"

    if skip_existing and out_path.exists():
        return {"leaf_num": leaf_num, "col_index": 0, "cached": True, "duration_seconds": 0.0}

    prompt = build_non3col_prompt(leaf_dir, layout)
    payload, telemetry = invoke_agy(
        prompt=prompt,
        add_dir=leaf_dir,
        model=model,
        effort=effort,
        timeout_sec=timeout_sec,
    )
    payload["leaf_num"] = leaf_num
    payload["layout_type"] = layout["layout_type"]
    out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    meta_path.write_text(json.dumps(telemetry, indent=2, ensure_ascii=False), encoding="utf-8")
    return {
        "leaf_num": leaf_num,
        "col_index": 0,
        "cached": False,
        "part": payload.get("part"),
        "duration_seconds": telemetry["duration_seconds"],
    }


def parse_leaf_spec(spec: str) -> List[int]:
    leaves: List[int] = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            leaves.extend(range(int(a), int(b) + 1))
        else:
            leaves.append(int(part))
    return sorted(set(leaves))


def main() -> None:
    parser = argparse.ArgumentParser(description="Stage 2: Pass-1 Cotgrave 1673 OCR via agy worker pool.")
    parser.add_argument("--leaves", required=True, help="Leaf numbers or ranges, e.g. 154,612,746 or 0-814")
    parser.add_argument("--cols", default="1,2,3", help="Columns to transcribe (default: 1,2,3)")
    parser.add_argument("--tiles-dir", type=Path, default=DEFAULT_TILES_DIR)
    parser.add_argument("--pass1-dir", type=Path, default=DEFAULT_PASS1_DIR)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--model", default=PRIMARY_MODEL)
    parser.add_argument("--effort", default=PRIMARY_EFFORT)
    parser.add_argument("--workers", type=int, default=10)
    parser.add_argument("--timeout", type=int, default=240)
    parser.add_argument("--skip-existing", action="store_true")
    args = parser.parse_args()

    leaves = parse_leaf_spec(args.leaves)
    target_cols = [int(x) for x in args.cols.split(",") if x.strip()]
    args.pass1_dir.mkdir(parents=True, exist_ok=True)
    args.output_dir.mkdir(parents=True, exist_ok=True)

    # Queue tasks
    tasks: List[Tuple[str, int, int]] = []
    three_col_leaves: List[int] = []
    for leaf in leaves:
        layout_path = args.tiles_dir / f"leaf_{leaf:04d}" / "layout.json"
        if not layout_path.exists():
            print(f"ERROR: Missing Stage 1 layout for leaf {leaf:04d}: {layout_path}", file=sys.stderr)
            continue
        layout = json.loads(layout_path.read_text(encoding="utf-8"))
        if layout["layout_type"] == "three_column_dictionary":
            three_col_leaves.append(leaf)
            for c in target_cols:
                tasks.append(("col", leaf, c))
        else:
            tasks.append(("non3col", leaf, 0))

    t0 = time.time()
    failures = []
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futs = {}
        for kind, leaf, col_idx in tasks:
            if kind == "col":
                fut = pool.submit(
                    transcribe_column_task,
                    leaf, col_idx, args.tiles_dir, args.pass1_dir,
                    args.model, args.effort, args.timeout, args.skip_existing,
                )
            else:
                fut = pool.submit(
                    transcribe_non3col_task,
                    leaf, args.tiles_dir, args.pass1_dir, args.output_dir,
                    args.model, args.effort, args.timeout, args.skip_existing,
                )
            futs[fut] = (kind, leaf, col_idx)

        for fut in as_completed(futs):
            kind, leaf, col_idx = futs[fut]
            try:
                res = fut.result()
                print(json.dumps(res), flush=True)
            except Exception as exc:
                err = {"kind": kind, "leaf_num": leaf, "col_index": col_idx, "error": str(exc)}
                failures.append(err)
                print(json.dumps(err), file=sys.stderr, flush=True)

    # Assemble complete 3-column leaves where all 3 column JSONs exist
    assembled = 0
    for leaf in three_col_leaves:
        col_files = [args.pass1_dir / f"leaf_{leaf:04d}_col{c}.json" for c in (1, 2, 3)]
        if all(p.exists() for p in col_files):
            layout = json.loads((args.tiles_dir / f"leaf_{leaf:04d}" / "layout.json").read_text(encoding="utf-8"))
            col_payloads = [json.loads(p.read_text(encoding="utf-8")) for p in col_files]
            leaf_obj = assemble_leaf(leaf, layout, col_payloads)
            (args.output_dir / f"leaf_{leaf:04d}.json").write_text(
                json.dumps(leaf_obj, indent=2, ensure_ascii=False), encoding="utf-8"
            )
            assembled += 1

    print(
        f"Stage 2 finished {len(tasks) - len(failures)}/{len(tasks)} tasks, "
        f"assembled {assembled} leaves in {time.time() - t0:.1f}s (failures={len(failures)})"
    )
    if failures:
        sys.exit(1)


if __name__ == "__main__":
    main()
