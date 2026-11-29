#!/usr/bin/env python3
"""
Build the complete versioned GitHub Release asset suite for `cotgrave-sherwood-1673`
inside `release/` with SHA-256 checksums (`SHA256SUMS.txt`):

  1. cotgrave-sherwood-1673-offline-app-<ver>.zip   (full offline Paper HTML app + 815 scans + exports)
  2. cotgrave-sherwood-1673-sqlite-<ver>.zip        (1673_FR-EN.sqlite + cotgrave_1673_glossary.py)
  3. cotgrave-sherwood-1673-json-<ver>.json.gz      (canonical structured JSON corpus)
  4. cotgrave-sherwood-1673-workbook-<ver>.xlsx     (6-sheet Excel workbook)
  5. cotgrave-sherwood-1673-csv-text-<ver>.zip      (4 UTF-8 CSVs + diplomatic text + Python CLI)
  6. SHA256SUMS.txt
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import shutil
import zipfile
from pathlib import Path
from typing import Dict, List

from build_share_zip import build_share_package

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DIST_DIR = PROJECT_ROOT / "dist"
EXPORTS_DIR = DIST_DIR / "Data exports"
RELEASE_DIR = PROJECT_ROOT / "release"
SHARE_DIR = PROJECT_ROOT / "share"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def build_release_assets(version: str = "v1.0.0") -> Dict[str, object]:
    RELEASE_DIR.mkdir(parents=True, exist_ok=True)
    for old in RELEASE_DIR.iterdir():
        if old.is_file():
            old.unlink()

    prefix = "cotgrave-sherwood-1673"
    created: List[Path] = []

    # 1. Full offline HTML app bundle
    pkg = build_share_package(DIST_DIR, SHARE_DIR)
    app_zip_dst = RELEASE_DIR / f"{prefix}-offline-app-{version}.zip"
    shutil.copy2(Path(pkg["zip_path"]), app_zip_dst)
    created.append(app_zip_dst)

    # 2. SQLite FTS5 + Python Glossary API/CLI
    sqlite_zip = RELEASE_DIR / f"{prefix}-sqlite-{version}.zip"
    with zipfile.ZipFile(sqlite_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        zf.write(EXPORTS_DIR / "1673_FR-EN.sqlite", "1673_FR-EN.sqlite")
        zf.write(EXPORTS_DIR / "cotgrave_1673_glossary.py", "cotgrave_1673_glossary.py")
    created.append(sqlite_zip)

    # 3. Canonical JSON (.json.gz)
    json_gz = RELEASE_DIR / f"{prefix}-json-{version}.json.gz"
    with open(EXPORTS_DIR / "1673_FR-EN.json", "rb") as fin, gzip.open(json_gz, "wb", compresslevel=6) as fout:
        shutil.copyfileobj(fin, fout, length=1024 * 1024)
    created.append(json_gz)

    # 4. 6-sheet Excel workbook
    xlsx_dst = RELEASE_DIR / f"{prefix}-workbook-{version}.xlsx"
    shutil.copy2(EXPORTS_DIR / "1673 FR-EN.xlsx", xlsx_dst)
    created.append(xlsx_dst)

    # 5. CSVs + Diplomatic plain text + Python CLI
    csv_zip = RELEASE_DIR / f"{prefix}-csv-text-{version}.zip"
    with zipfile.ZipFile(csv_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for p in sorted((EXPORTS_DIR / "csv").glob("*.csv")):
            zf.write(p, f"csv/{p.name}")
        for p in sorted((EXPORTS_DIR / "text").glob("*.txt")):
            zf.write(p, f"text/{p.name}")
        zf.write(EXPORTS_DIR / "cotgrave_1673_glossary.py", "cotgrave_1673_glossary.py")
    created.append(csv_zip)

    # 6. SHA256SUMS.txt
    lines = []
    manifest = []
    for p in created:
        digest = sha256_file(p)
        lines.append(f"{digest}  {p.name}")
        manifest.append({
            "name": p.name,
            "size_mb": round(p.stat().st_size / (1024 * 1024), 2),
            "sha256": digest,
        })
    sums_path = RELEASE_DIR / "SHA256SUMS.txt"
    sums_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    return {
        "version": version,
        "release_dir": str(RELEASE_DIR),
        "assets": manifest,
        "checksums": str(sums_path),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Build versioned GitHub Release assets with SHA-256 checksums.")
    parser.add_argument("--version", default="v1.0.0")
    args = parser.parse_args()
    res = build_release_assets(args.version)
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
