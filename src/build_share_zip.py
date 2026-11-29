#!/usr/bin/env python3
"""
Builds a friend-ready, ultra-clean shareable ZIP archive (`share/1673_FR-EN.zip`)
from `dist/`, improving on the Taronga Hallstrom layout so a non-technical recipient
immediately knows where to click:

  1673 FR-EN/
  ├── 01_OPEN_1673_FR-EN_Dictionary.html   (sorts #1; double-click to open offline)
  ├── 02_1673_FR-EN.xlsx                   (6-sheet Excel workbook right beside it)
  ├── Data exports/                        (SQLite FTS5 DB, Python glossary, JSON, CSV, TXT, XLSX)
  ├── README_FIRST.txt                     (short plain-English Mac & Windows instructions)
  └── _app/                                (assets/, images/, data/, optional run.command/run.bat)

Includes an inline fallback guard inside `01_OPEN_1673_FR-EN_Dictionary.html` so if a
Windows user double-clicks the HTML from inside an unextracted `.zip` preview, the browser
shows a clear, friendly "Extract All first" instruction instead of a broken page.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import zipfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DIST_DIR = PROJECT_ROOT / "dist"
SHARE_DIR = PROJECT_ROOT / "share"

UNZIP_GUARD_HTML = """
  <script>
    window.addEventListener('DOMContentLoaded', function () {
      if (!window.__COTGRAVE_1673__) {
        document.body.innerHTML =
          '<div style="max-width:560px;margin:48px auto;padding:24px 28px;font-family:-apple-system,BlinkMacSystemFont,Segoe UI,Roboto,sans-serif;border:1px solid #d5d0c5;border-radius:12px;background:#faf8f3;color:#111418;line-height:1.55">' +
          '<h1 style="margin:0 0 8px;font-size:20px;color:#7b1f22">Almost there — please unzip this folder first</h1>' +
          '<p style="margin:0 0 12px">It looks like this HTML file was opened from inside a compressed <code>.zip</code> preview (where supporting files inside <code>_app/</code> cannot be read).</p>' +
          '<ol style="margin:0 0 12px;padding-left:20px">' +
          '<li><strong>Windows:</strong> Right-click <code>1673_FR-EN.zip</code> → choose <strong>Extract All…</strong></li>' +
          '<li><strong>Mac:</strong> Double-click <code>1673_FR-EN.zip</code> to unpack the <code>1673 FR-EN</code> folder.</li>' +
          '<li>Open the extracted <code>1673 FR-EN</code> folder and double-click <strong>01_OPEN_1673_FR-EN_Dictionary.html</strong>.</li>' +
          '</ol>' +
          '<p style="margin:0;font-size:13px;color:#5c6570">Keep <code>01_OPEN_1673_FR-EN_Dictionary.html</code> in the same folder as <code>_app/</code>.</p>' +
          '</div>';
      }
    });
  </script>
"""


def rewrite_html_for_app_subdir(html: str) -> str:
    # Point assets/ -> _app/assets/ so the top-level folder stays spotless
    out = html.replace('src="assets/', 'src="_app/assets/')
    out = out.replace('href="assets/', 'href="_app/assets/')
    # Inject unzip-first guard right before </body>
    out = out.replace("</body>", UNZIP_GUARD_HTML + "\n</body>")
    return out


def rewrite_js_for_app_subdir(js_text: str) -> str:
    # Update relative dynamic chunk & image paths inside _app/
    js_text = js_text.replace("'assets/js/chunks/'", "'_app/assets/js/chunks/'")
    return js_text


def rewrite_data_index_for_app_subdir(index_text: str) -> str:
    return index_text.replace('"scan_webp":"images/leaves/', '"scan_webp":"_app/images/leaves/')


def build_share_package(dist_dir: Path = DIST_DIR, share_dir: Path = SHARE_DIR) -> dict:
    staging_root = share_dir / "1673 FR-EN"
    if staging_root.exists():
        shutil.rmtree(staging_root)
    staging_root.mkdir(parents=True, exist_ok=True)

    app_dir = staging_root / "_app"
    app_dir.mkdir(parents=True, exist_ok=True)

    # 1. Copy assets/, images/, data/ into _app/
    for sub in ("assets", "images", "data"):
        src = dist_dir / sub
        if src.exists():
            shutil.copytree(src, app_dir / sub)

    # Update relative paths in _app/assets/js/{app.js, data-index.js}
    app_js = app_dir / "assets" / "js" / "app.js"
    app_js.write_text(rewrite_js_for_app_subdir(app_js.read_text(encoding="utf-8")), encoding="utf-8")

    data_idx = app_dir / "assets" / "js" / "data-index.js"
    data_idx.write_text(rewrite_data_index_for_app_subdir(data_idx.read_text(encoding="utf-8")), encoding="utf-8")

    # 2. Copy optional local server scripts into _app/ (pointing up one level if ever needed)
    for launcher in ("run.command", "run.sh", "run.bat"):
        lp = dist_dir / launcher
        if lp.exists():
            shutil.copy2(lp, app_dir / launcher)

    # 3. Top-level #1 obvious HTML entry point
    raw_html = (dist_dir / "index.html").read_text(encoding="utf-8")
    share_html = rewrite_html_for_app_subdir(raw_html)
    (staging_root / "01_OPEN_1673_FR-EN_Dictionary.html").write_text(share_html, encoding="utf-8")

    # 4. Top-level #2 Excel workbook + full Data exports/ folder
    exports_src = dist_dir / "Data exports"
    exports_dst = staging_root / "Data exports"
    shutil.copytree(
        exports_src,
        exports_dst,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"),
    )

    xlsx_src = exports_src / "1673 FR-EN.xlsx"
    if xlsx_src.exists():
        shutil.copy2(xlsx_src, staging_root / "02_1673_FR-EN.xlsx")

    meta = json.loads((dist_dir / "data" / "meta.json").read_text(encoding="utf-8"))
    readme = f"""================================================================================
1673 FR-EN — COTGRAVE & SHERWOOD FRENCH & ENGLISH DICTIONARY (LONDON, 1673)
================================================================================

HOW TO OPEN (2 STEPS):

  1. UNZIP THIS FOLDER FIRST
     - Mac:     Double-click 1673_FR-EN.zip to extract the "1673 FR-EN" folder.
     - Windows: Right-click 1673_FR-EN.zip -> "Extract All..."

  2. DOUBLE-CLICK:
     -> 01_OPEN_1673_FR-EN_Dictionary.html
        Opens the interactive 1673 Dictionary Explorer right in Chrome, Safari,
        Edge, or Firefox (100% offline, zero installation).
        Includes {meta['total_entries']:,} entries across {meta['leaves_transcribed']} of {meta['total_leaves_in_edition']} leaves,
        instant French/English search, modern s / 1673 long-s (ſ) toggle, and
        zoomable original 1673 page scans.

OTHER FILES INCLUDED:
  -> 02_1673_FR-EN.xlsx     — 6-sheet Excel workbook with cross-sheet jump links
  -> Data exports/          — SQLite FTS5 DB (1673_FR-EN.sqlite), Python glossary
                              (cotgrave_1673_glossary.py), JSON, CSVs & plain text

(Please keep the "_app" folder next to 01_OPEN_1673_FR-EN_Dictionary.html so all
fonts, styles, and 1673 page scans load offline.)
================================================================================
"""
    (staging_root / "README_FIRST.txt").write_text(readme, encoding="utf-8")

    # 5. Zip with clean top-level folder `1673 FR-EN/`
    zip_path = share_dir / "1673_FR-EN.zip"
    if zip_path.exists():
        zip_path.unlink()
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for file_path in sorted(staging_root.rglob("*")):
            if file_path.is_file():
                arcname = file_path.relative_to(share_dir).as_posix()
                zf.write(file_path, arcname)

    return {
        "zip_path": str(zip_path),
        "zip_mb": round(zip_path.stat().st_size / (1024 * 1024), 2),
        "leaves": meta["leaves_transcribed"],
        "entries": meta["total_entries"],
        "top_level_items": sorted(p.name for p in staging_root.iterdir()),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Build friend-ready share/1673_FR-EN.zip.")
    parser.add_argument("--dist-dir", type=Path, default=DIST_DIR)
    parser.add_argument("--share-dir", type=Path, default=SHARE_DIR)
    args = parser.parse_args()
    res = build_share_package(args.dist_dir, args.share_dir)
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
