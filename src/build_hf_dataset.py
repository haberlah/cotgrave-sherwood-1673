#!/usr/bin/env python3
"""
Build the Hugging Face Datasets Parquet staging directory (`hf_dataset/`) with
multi-config YAML Dataset Card (`README.md`) and optionally publish to Hugging Face Hub.

Usage:
  .venv/bin/python src/build_hf_dataset.py
  HF_TOKEN="<write-token>" .venv/bin/python src/build_hf_dataset.py --upload
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List

import pyarrow as pa
import pyarrow.parquet as pq

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CORPUS_JSON = PROJECT_ROOT / "dist" / "Data exports" / "1673_FR-EN.json"
HF_DIR = PROJECT_ROOT / "hf_dataset"
HF_DATA_DIR = HF_DIR / "data"

DATASET_CARD = r"""---
license: cc0-1.0
language:
  - fr
  - en
pretty_name: "Cotgrave & Sherwood (1673) French and English Dictionary"
task_categories:
  - translation
  - text-retrieval
  - feature-extraction
tags:
  - historical-dictionary
  - lexicography
  - early-modern-french
  - early-modern-english
  - cotgrave
  - sherwood
  - "1673"
  - blackletter
  - digital-humanities
  - shakespeare
size_categories:
  - 100K<n<1M
configs:
  - config_name: entries
    default: true
    data_files:
      - split: train
        path: data/entries.parquet
  - config_name: leaves
    data_files:
      - split: train
        path: data/leaves.parquet
  - config_name: cross_references
    data_files:
      - split: train
        path: data/cross_references.parquet
  - config_name: glossary
    data_files:
      - split: train
        path: data/glossary.parquet
---

# Cotgrave & Sherwood (1673): A French and English Dictionary

Complete machine-readable diplomatic transcription of the 1673 London edition of Randle Cotgrave and Robert Sherwood's *A French and English Dictionary* (edited by James Howell), covering all 815 leaves and 104,481 bilingual entries across both halves of the dictionary.

- **Live Web Explorer (zero install):** <https://haberlah.github.io/cotgrave-sherwood-1673/>
- **Permanent Archival Record (Zenodo DOI):** <https://doi.org/10.5281/zenodo.24669044>
- **Source Code and Per-Leaf Canonical JSONs:** <https://github.com/haberlah/cotgrave-sherwood-1673>
- **Primary 800 PPI Microfilm Source:** [Internet Archive (`bim_early-english-books-1641-1700_a-french-and-english-dic_cotgrave-randle_1673`)](https://archive.org/details/bim_early-english-books-1641-1700_a-french-and-english-dic_cotgrave-randle_1673)

## Dataset structure

The dataset exposes 4 Parquet configurations loadable directly with `datasets.load_dataset`:

| Config | Rows | Description |
| :--- | ---: | :--- |
| `entries` *(default)* | 104,481 | All bilingual dictionary entries: Part I Cotgrave FR to EN (`66,033`), Part II Sherwood EN to FR in 17th-century blackletter (`37,437`), and grammar/appendix tables (`1,011`). Includes diplomatic `1673 ſ` text, modernised-s text, folded search keys, typeface, POS/gender, obsolete dagger (`†`), proverb (`Prov.`), stitched continuations, and aligned scan `y_span`. |
| `leaves` | 815 | Physical leaf register (`leaf_0000` to `leaf_0814`) with running headers, gathering signatures, catchwords, Apple Vision line counts, Pass-2 audit status, and direct per-leaf Internet Archive scan URLs. |
| `cross_references` | 13,813 | Directed internal dictionary cross-references (`See`, `Look`, `Voyez`, `as`, `Comme`) with resolved target entry IDs. |
| `glossary` | 43,448 | Curated lexical index of grammar markers, obsolete terms (`†`), proverbs (`Prov.`), cross-reference hubs, and idiomatic sub-entries. |

## Quick start (Python)

```python
from datasets import load_dataset

# Load all 104,481 entries (default config)
entries = load_dataset("{repo_id}", split="train")
print(entries[0])

# Load the 815-leaf provenance register with Internet Archive scan links
leaves = load_dataset("{repo_id}", "leaves", split="train")

# Filter Part II Sherwood blackletter entries
blackletter = entries.filter(lambda r: r["headword_typeface"] == "blackletter")
```

## Quality assurance and editorial conventions

- **Zero placeholder tokens:** Verified 0 `[...]`, `[illegible]`, or `[unclear]` strings across all 104,481 entries.
- **5-gate audit + Pass-2 verification:** Every column was checked against independent Apple Vision line counts, running headers, alphabetical order, and cross-page catchwords; 621 leaves passed all 5 gates outright and 183 flagged leaves underwent Pass-2 verification.
- **Orthographic preservation:** `raw_entry`, `headword_as_printed`, and `target_gloss` retain verbatim 1673 spelling including medial long-s (`ſ`); `raw_modernised`, `headword_normalised`, and `target_gloss_modernised` modernise `ſ` to `s` while keeping 1673 orthography intact.
- **Continuations stitched:** 516 cross-column wraps and 199 cross-page wraps (`715` total) are joined and linked via `continued_on_leaf` and `continued_on_col`.

## Citation and licence

Dedicated to the public domain under **CC0 1.0 Universal**. The underlying 1673 London edition is in the public domain worldwide.

```bibtex
@dataset{haberlah_2026_cotgrave_sherwood_1673,
  author       = {Haberlah, David},
  title        = {{Cotgrave \& Sherwood (1673) French and English Dictionary: Complete Digitised Corpus and Offline Explorer}},
  year         = 2026,
  version      = {1.0.0},
  publisher    = {Zenodo},
  doi          = {10.5281/zenodo.24669044},
  url          = {https://doi.org/10.5281/zenodo.24669044}
}
```
"""


def write_parquet(rows: List[Dict[str, Any]], out_path: Path) -> Dict[str, Any]:
    table = pa.Table.from_pylist(rows)
    pq.write_table(table, out_path, compression="zstd")
    return {
        "file": out_path.name,
        "rows": table.num_rows,
        "cols": table.num_columns,
        "size_mb": round(out_path.stat().st_size / (1024 * 1024), 2),
    }


def build_parquet_suite(repo_id: str) -> Dict[str, Any]:
    corpus = json.loads(CORPUS_JSON.read_text(encoding="utf-8"))
    HF_DATA_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Entries (clean consistent schema for Parquet)
    entry_rows = []
    for e in corpus["entries"]:
        ys = e.get("y_span")
        entry_rows.append({
            "entry_id": e["entry_id"],
            "leaf_num": int(e["leaf_num"]),
            "col_index": int(e["col_index"]),
            "seq_in_col": int(e["seq_in_col"]),
            "part": e["part"],
            "direction": e["direction"],
            "header": e.get("header") or "",
            "letter": e.get("letter") or "",
            "headword_as_printed": e["headword_as_printed"],
            "headword_normalised": e["headword_normalised"],
            "headword_folded": e["headword_folded"],
            "alpha_key": e["alpha_key"],
            "headword_typeface": e["headword_typeface"],
            "pos_or_gender": e.get("pos_or_gender") or "",
            "is_obsolete_dagger": bool(e["is_obsolete_dagger"]),
            "is_proverb": bool(e["is_proverb"]),
            "is_subentry_or_idiom": bool(e["is_subentry_or_idiom"]),
            "parent_headword": e.get("parent_headword") or "",
            "raw_entry": e["raw_entry"],
            "raw_modernised": e["raw_modernised"],
            "target_gloss": e["target_gloss"],
            "target_gloss_modernised": e["target_gloss_modernised"],
            "cross_references": list(e.get("cross_references") or []),
            "continued_on_leaf": e.get("continued_on_leaf"),
            "continued_on_col": e.get("continued_on_col"),
            "y_span_start": int(ys[0]) if isinstance(ys, list) and len(ys) == 2 else None,
            "y_span_end": int(ys[1]) if isinstance(ys, list) and len(ys) == 2 else None,
        })

    # 2. Leaves
    leaf_rows = []
    for l in corpus["leaves"]:
        leaf_rows.append({
            "leaf_num": int(l["leaf_num"]),
            "part": l["part"],
            "layout_type": l["layout_type"],
            "running_headers": list(l.get("running_headers") or []),
            "signature": l.get("signature") or "",
            "catchword": l.get("catchword") or "",
            "entry_count": int(l["entry_count"]),
            "vision_lines_total": l.get("vision_lines_total"),
            "reported_lines_total": l.get("reported_lines_total"),
            "source_pass": l.get("source_pass") or "pass1",
            "audit_passed": bool(l.get("audit_passed", True)),
            "catchword_ok": l.get("catchword_ok"),
            "source_url": l.get("source_url") or "",
        })

    # 3. Cross-references
    xref_rows = []
    for x in corpus["cross_references"]:
        xref_rows.append({
            "xref_id": int(x["xref_id"]),
            "source_entry_id": x["source_entry_id"],
            "source_leaf_num": int(x["source_leaf_num"]),
            "source_headword": x["source_headword"],
            "part": x["part"],
            "target_headword": x["target_headword"],
            "target_folded": x["target_folded"],
            "resolved_entry_id": x.get("resolved_entry_id") or "",
        })

    # 4. Glossary
    gloss_rows = []
    for g in corpus["glossary"]:
        gloss_rows.append({
            "term_id": g["term_id"],
            "category": g["category"],
            "label": g["label"],
            "normalised": g["normalised"],
            "part": g["part"],
            "frequency": int(g["frequency"]),
            "definition": g["definition"],
            "first_leaf_num": g.get("first_leaf_num"),
            "entry_ids": list(g.get("entry_ids") or []),
        })

    stats = [
        write_parquet(entry_rows, HF_DATA_DIR / "entries.parquet"),
        write_parquet(leaf_rows, HF_DATA_DIR / "leaves.parquet"),
        write_parquet(xref_rows, HF_DATA_DIR / "cross_references.parquet"),
        write_parquet(gloss_rows, HF_DATA_DIR / "glossary.parquet"),
    ]

    (HF_DIR / "README.md").write_text(DATASET_CARD.replace("{repo_id}", repo_id), encoding="utf-8")
    return {"hf_dir": str(HF_DIR), "repo_id": repo_id, "tables": stats}


def main() -> None:
    parser = argparse.ArgumentParser(description="Build and optionally upload Hugging Face Parquet dataset.")
    parser.add_argument("--repo-name", default="cotgrave-sherwood-1673")
    parser.add_argument("--upload", action="store_true", help="Upload staged hf_dataset/ to Hugging Face Hub using HF_TOKEN")
    args = parser.parse_args()

    token = os.environ.get("HF_TOKEN", "").strip()
    repo_id = f"haberlah/{args.repo_name}"

    if args.upload:
        if not token:
            sys.exit("Error: set HF_TOKEN with write scope (https://huggingface.co/settings/tokens/new?tokenType=write).")
        from huggingface_hub import HfApi
        api = HfApi(token=token)
        who = api.whoami()
        username = who["name"]
        repo_id = f"{username}/{args.repo_name}"
        res = build_parquet_suite(repo_id)
        api.create_repo(repo_id=repo_id, repo_type="dataset", exist_ok=True, private=False)
        api.upload_folder(
            folder_path=str(HF_DIR),
            repo_id=repo_id,
            repo_type="dataset",
            commit_message="Initial release: Cotgrave & Sherwood (1673) 815-leaf bilingual dictionary corpus (v1.0.0)",
        )
        res["uploaded"] = True
        res["url"] = f"https://huggingface.co/datasets/{repo_id}"
        print(json.dumps(res, indent=2))
    else:
        res = build_parquet_suite(repo_id)
        print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
