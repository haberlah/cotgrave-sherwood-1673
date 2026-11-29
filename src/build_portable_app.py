#!/usr/bin/env python3
"""
Portable HTML App & Distribution Packager for `1673 FR-EN`
(Randle Cotgrave & Robert Sherwood, A French and English Dictionary, 1673).

Modeled on Taronga Hallstrom's serverless `file://` distribution pattern and styled
exclusively with the vendored Paper Design System (Archival Rubric Carmine theme).

Generates inside `dist/`:
  - Open_1673_FR-EN_(HTML_Browser).html   (double-click entry point, zero install)
  - index.html                            (standard web entry point)
  - README_FIRST.txt                      (plain-text guide for macOS/Windows/Linux)
  - run.command / run.sh / run.bat        (optional local Python HTTP launcher)
  - images/leaves/leaf_XXXX.webp          (1400px offline WebP page overviews)
  - assets/paper/                         (vendored Paper CSS, JS, Inter & IBM Plex Mono fonts, icons)
  - assets/css/theme-1673.css             (WCAG 2.2 AA verified 6-token Rubric Carmine theme)
  - assets/css/app.css
  - assets/js/data-index.js               (compact columnar search index for instant 120k-row search)
  - assets/js/chunks/leaves_XXXX_YYYY.js  (sharded classic-script detail chunks, zero file:// CORS)
  - assets/js/scan.js & app.js
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List

from PIL import Image

from vendor_paper import vendor_paper

PROJECT_ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = PROJECT_ROOT / "web"
TILES_DIR = PROJECT_ROOT / "work" / "tiles"
DIST_DIR = PROJECT_ROOT / "dist"
EXPORTS_DIR = DIST_DIR / "Data exports"

CHUNK_SPAN = 100
WEBP_WIDTH = 1400
WEBP_QUALITY = 80


def build_webp_overviews(leaves: List[Dict[str, Any]], dist_dir: Path) -> Dict[str, Any]:
    out_dir = dist_dir / "images" / "leaves"
    out_dir.mkdir(parents=True, exist_ok=True)
    built = 0
    total_bytes = 0
    for l in leaves:
        lnum = int(l["leaf_num"])
        src_jpg = TILES_DIR / f"leaf_{lnum:04d}" / "overview.jpg"
        dst_webp = out_dir / f"leaf_{lnum:04d}.webp"
        if src_jpg.exists():
            with Image.open(src_jpg) as im:
                im = im.convert("L")
                w, h = im.size
                if w > WEBP_WIDTH:
                    im = im.resize((WEBP_WIDTH, int(round(h * WEBP_WIDTH / float(w)))), Image.Resampling.LANCZOS)
                im.save(dst_webp, format="WEBP", quality=WEBP_QUALITY, method=5)
            built += 1
            total_bytes += dst_webp.stat().st_size
        elif dst_webp.exists():
            built += 1
            total_bytes += dst_webp.stat().st_size
    return {"webp_leaves": built, "total_kb": round(total_bytes / 1024, 1)}


def build_data_bundles(corpus: Dict[str, Any], dist_dir: Path) -> Dict[str, Any]:
    js_dir = dist_dir / "assets" / "js"
    chunks_dir = js_dir / "chunks"
    chunks_dir.mkdir(parents=True, exist_ok=True)
    for stale in chunks_dir.glob("leaves_*.js"):
        stale.unlink()

    part_code_map = {"french_to_english": 0, "english_to_french": 1}
    tf_code_map = {"roman": 0, "blackletter": 1, "italic": 2}

    compact_rows = []
    chunks_map: Dict[str, Dict[str, Any]] = defaultdict(dict)

    for e in corpus["entries"]:
        lnum = int(e["leaf_num"])
        c_start = (lnum // CHUNK_SPAN) * CHUNK_SPAN
        c_end = c_start + CHUNK_SPAN - 1
        chunk_file = f"leaves_{c_start:04d}_{c_end:04d}.js"

        flags = (
            (1 if e["is_obsolete_dagger"] else 0)
            | (2 if e["is_proverb"] else 0)
            | (4 if e["is_subentry_or_idiom"] else 0)
            | (8 if e.get("continued_on_leaf") else 0)
        )
        gloss = e["target_gloss"] or ""
        gloss_short = gloss if len(gloss) <= 180 else (gloss[:177] + "…")
        gloss_fold = e["target_gloss_modernised"].lower()

        compact_rows.append([
            e["entry_id"],
            lnum,
            int(e["col_index"]),
            part_code_map.get(e["part"], 0),
            e["header"],
            e["letter"],
            e["headword_as_printed"],
            e["headword_normalised"],
            e["headword_folded"],
            tf_code_map.get(e["headword_typeface"], 0),
            e.get("pos_or_gender") or "",
            flags,
            e.get("parent_headword") or "",
            gloss_short,
            gloss_fold,
            len(e.get("cross_references") or []),
            chunk_file,
            e.get("y_span"),
        ])

        chunks_map[chunk_file][e["entry_id"]] = {
            "raw_entry": e["raw_entry"],
            "target_gloss": e["target_gloss"],
            "cross_references": e.get("cross_references") or [],
            "continued_on_leaf": e.get("continued_on_leaf"),
            "continued_on_col": e.get("continued_on_col"),
        }

    # Write sharded classic-script chunks
    for cfile, payload in sorted(chunks_map.items()):
        cjson = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        code = f"(window.__COTGRAVE_CHUNKS__=window.__COTGRAVE_CHUNKS__||{{}})[{json.dumps(cfile)}]={cjson};\n"
        (chunks_dir / cfile).write_text(code, encoding="utf-8")

    # Write compact main index
    index_obj = {
        "meta": corpus["metadata"],
        "leaves": corpus["leaves"],
        "glossary": corpus["glossary"],
        "rows": compact_rows,
    }
    index_json = json.dumps(index_obj, ensure_ascii=False, separators=(",", ":"))
    index_path = js_dir / "data-index.js"
    index_path.write_text(
        "// Auto-generated portable dataset for 1673 FR-EN (file:// & http:// safe)\n"
        f"window.__COTGRAVE_1673__={index_json};\n",
        encoding="utf-8",
    )

    return {
        "index_kb": round(index_path.stat().st_size / 1024, 1),
        "chunks_count": len(chunks_map),
        "rows_indexed": len(compact_rows),
    }


def extract_inline_svg_sprite(icons_svg_path: Path) -> str:
    raw = icons_svg_path.read_text(encoding="utf-8").strip()
    # Wrap symbols inside a hidden inline <svg> so <use href="#icon-id"> works over file://
    inner = re.sub(r"^<svg[^>]*>", "", raw, count=1)
    inner = re.sub(r"</svg>\s*$", "", inner, count=1)
    return f'<svg xmlns="http://www.w3.org/2000/svg" style="display:none" aria-hidden="true">{inner}</svg>'


def render_html(meta: Dict[str, Any], inline_sprite: str) -> str:
    entries_n = f"{meta['total_entries']:,}"
    leaves_n = f"{meta['leaves_transcribed']:,} / {meta['total_leaves_in_edition']}"
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <meta name="color-scheme" content="light dark" />
  <title>1673 FR-EN — Cotgrave &amp; Sherwood French &amp; English Dictionary</title>
  <script src="assets/paper/paper-mode.js" data-storage-key="cotgrave-1673-mode"></script>
  <link rel="stylesheet" href="assets/paper/paper.css" />
  <link rel="stylesheet" href="assets/css/theme-1673.css" />
  <link rel="stylesheet" href="assets/css/app.css" />
  <script src="assets/paper/paper.js" defer></script>
</head>
<body>
  {inline_sprite}

  <div class="pp-app">
    <header class="pp-topbar">
      <div class="pp-topbar__brand">
        <h1 class="pp-topbar__title">
          <svg class="pp-icon pp-brand-glyph" aria-hidden="true"><use href="#library"></use></svg>
          <span>1673 FR-EN</span>
        </h1>
        <paper-tabs>
          <div class="pp-tabs" role="tablist" aria-label="Dictionary sections">
            <button class="pp-tabs__tab" type="button" role="tab" id="tab-dictionary" aria-controls="panel-dictionary" aria-selected="true">Dictionary</button>
            <button class="pp-tabs__tab" type="button" role="tab" id="tab-facsimile" aria-controls="panel-facsimile">Leaves &amp; Facsimile</button>
            <button class="pp-tabs__tab" type="button" role="tab" id="tab-glossary" aria-controls="panel-glossary">Glossary &amp; Cross-Refs</button>
            <button class="pp-tabs__tab" type="button" role="tab" id="tab-stats" aria-controls="panel-stats">Statistics &amp; QA</button>
          </div>
        </paper-tabs>
      </div>

      <div class="pp-topbar__actions">
        <span class="pp-topbar__status c1673-mono">{entries_n} entries · {leaves_n} leaves</span>
        <button class="pp-icon-button" id="settingsButton" type="button" title="Settings (,)" aria-label="Open settings">
          <svg class="pp-icon" aria-hidden="true"><use href="#settings"></use></svg>
        </button>
      </div>
    </header>

    <main class="pp-app__main">
      <!-- TAB 1: DICTIONARY WORKBENCH -->
      <section class="c1673-view-panel" role="tabpanel" id="panel-dictionary" aria-labelledby="tab-dictionary">
        <paper-split class="pp-split c1673-split" pane="end" min="360" max="760" default="520" min-second="420" storage-key="cotgrave-1673-split">
          <div class="c1673-left-col">
            <div class="c1673-browse-head">
              <label class="pp-search">
                <span class="pp-sr-only">Search 1673 French and English headwords and definitions</span>
                <svg class="pp-search__icon" aria-hidden="true"><use href="#search"></use></svg>
                <input class="pp-search__input" id="global-search" type="search" placeholder="Search French or English headwords and glosses…" autocomplete="off" />
                <kbd class="pp-search__kbd" aria-hidden="true">/</kbd>
              </label>

              <div class="c1673-toolbar">
                <div class="pp-segmented" role="group" aria-label="Dictionary half">
                  <button class="pp-segmented__item" type="button" data-part-filter="all" aria-pressed="true">Both Halves</button>
                  <button class="pp-segmented__item" type="button" data-part-filter="french_to_english" aria-pressed="false">Part I · FR→EN</button>
                  <button class="pp-segmented__item" type="button" data-part-filter="english_to_french" aria-pressed="false">Part II · EN→FR</button>
                </div>
                <button class="pp-filter-chip" id="chip-blackletter" type="button" aria-pressed="false">Blackletter</button>
                <button class="pp-filter-chip" id="chip-obsolete" type="button" aria-pressed="false">Obsolete †</button>
                <button class="pp-filter-chip" id="chip-proverb" type="button" aria-pressed="false">Proverbs</button>
                <button class="pp-filter-chip" id="chip-subentry" type="button" aria-pressed="false">Idioms</button>
                <button class="pp-filter-chip" id="chip-xref" type="button" aria-pressed="false">Cross-Refs</button>
                <span class="pp-filter-chip" id="active-leaf-chip" hidden>
                  <span class="pp-filter-chip__toggle chip-lbl">Leaf</span>
                  <button class="pp-filter-chip__remove" id="clear-leaf-chip" type="button" aria-label="Clear leaf filter">×</button>
                </span>
              </div>
            </div>

            <div class="c1673-az-bar" id="az-bar" role="group" aria-label="Jump by initial letter"></div>

            <div class="c1673-results-meta">
              <span class="c1673-mono" id="results-count">Loading…</span>
              <span>Click any row to inspect 1673 scan · <kbd>↑</kbd>/<kbd>↓</kbd> navigate</span>
            </div>

            <div class="c1673-table-wrap" tabindex="0" role="region" aria-labelledby="dict-table-caption">
              <table class="pp-table pp-table--compact c1673-table" id="dict-table">
                <caption id="dict-table-caption" class="pp-sr-only">1673 Cotgrave and Sherwood French and English dictionary entries</caption>
                <colgroup>
                  <col class="col-hw" />
                  <col class="col-gloss" />
                  <col class="col-dir col-hide-narrow" />
                  <col class="col-pos col-hide-narrow" />
                  <col class="col-leaf" />
                </colgroup>
                <thead>
                  <tr>
                    <th scope="col" data-sort-col="headword">
                      <button type="button" class="pp-table__sort" commandfor="dict-table" command="--sort">Headword</button>
                    </th>
                    <th scope="col">Gloss / Translation</th>
                    <th scope="col" class="col-hide-narrow" data-sort-col="dir">
                      <button type="button" class="pp-table__sort" commandfor="dict-table" command="--sort">Dir</button>
                    </th>
                    <th scope="col" class="pp-table__num col-hide-narrow">POS</th>
                    <th scope="col" class="pp-table__num" data-sort-col="leaf" aria-sort="ascending">
                      <button type="button" class="pp-table__sort" commandfor="dict-table" command="--sort">Leaf</button>
                    </th>
                  </tr>
                </thead>
                <tbody id="dict-tbody"></tbody>
              </table>
            </div>

            <div class="c1673-pager">
              <span class="c1673-mono" id="pager-info"></span>
              <div style="display:flex;gap:6px">
                <button class="pp-button pp-button--sm" id="pager-prev" type="button">Previous</button>
                <button class="pp-button pp-button--sm" id="pager-next" type="button">Next</button>
              </div>
            </div>
          </div>

          <div class="pp-split__resizer" role="separator" aria-label="Resize entry inspector"></div>

          <aside class="c1673-inspector" aria-label="Selected entry inspector and facsimile">
            <div class="c1673-inspector-head" id="inspector-head"></div>
            <div class="c1673-inspector-scan" id="inspector-scan"></div>
          </aside>
        </paper-split>
      </section>

      <!-- TAB 2: LEAVES & FACSIMILE -->
      <section class="c1673-view-panel" role="tabpanel" id="panel-facsimile" aria-labelledby="tab-facsimile" hidden>
        <div class="c1673-leaf-bar">
          <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
            <button class="pp-button pp-button--sm" id="leaf-prev" type="button">← Prev Leaf</button>
            <select class="pp-select pp-select--sm" id="leaf-select" aria-label="Select dictionary leaf"></select>
            <button class="pp-button pp-button--sm" id="leaf-next" type="button">Next Leaf →</button>
          </div>
          <div id="leaf-meta" style="display:flex;align-items:center;gap:6px;flex-wrap:wrap"></div>
        </div>
        <paper-split class="pp-split c1673-split" min="380" max="820" default="520" storage-key="cotgrave-1673-fac-split">
          <section class="pp-pane" style="display:flex;flex-direction:column;padding:12px;background:var(--paper-bg)">
            <div id="leaf-scan-wrap" style="flex:1 1 auto;display:flex;flex-direction:column;min-height:0"></div>
          </section>
          <div class="pp-split__resizer" role="separator" aria-label="Resize facsimile and transcript"></div>
          <section class="pp-pane" id="leaf-cols-wrap" aria-label="Three-column leaf transcription">
            <div class="c1673-leaf-cols"></div>
          </section>
        </paper-split>
      </section>

      <!-- TAB 3: GLOSSARY & CROSS-REFERENCES -->
      <section class="c1673-view-panel" role="tabpanel" id="panel-glossary" aria-labelledby="tab-glossary" hidden>
        <div class="pp-pane pp-pane--padded" style="flex:1 1 auto">
          <div class="pp-page-header">
            <div class="pp-page-header__main">
              <h1 class="pp-page-header__title">Glossary, Obsolete Terms, Proverbs &amp; Cross-References</h1>
              <p class="pp-page-header__meta">Editorial conventions, Cotgrave's obsolete dagger (†) register, 17th-century proverbs (Prov.), idioms, and cross-reference hubs.</p>
            </div>
            <div class="pp-page-header__actions">
              <label class="pp-search" style="min-width:240px">
                <span class="pp-sr-only">Filter glossary terms</span>
                <svg class="pp-search__icon" aria-hidden="true"><use href="#search"></use></svg>
                <input class="pp-search__input" id="glossary-search" type="search" placeholder="Filter glossary…" />
              </label>
            </div>
          </div>

          <div class="pp-filter-bar" style="margin:12px 0">
            <div class="pp-filter-bar__chips" id="glossary-cats"></div>
          </div>

          <div class="pp-table-scroll" tabindex="0" role="region" aria-labelledby="glossary-caption" style="max-height:calc(100dvh - 280px);border:1px solid var(--paper-line);border-radius:var(--paper-radius-md);background:var(--paper-surface)">
            <table class="pp-table">
              <caption id="glossary-caption" class="pp-sr-only">Historical glossary and cross-references</caption>
              <thead>
                <tr>
                  <th scope="col">Category</th>
                  <th scope="col">Term (1673)</th>
                  <th scope="col" class="pp-table__num">Count</th>
                  <th scope="col">Definition / Context</th>
                  <th scope="col">Source</th>
                </tr>
              </thead>
              <tbody id="glossary-tbody"></tbody>
            </table>
          </div>
        </div>
      </section>

      <!-- TAB 4: STATISTICS & QA -->
      <section class="c1673-view-panel" role="tabpanel" id="panel-stats" aria-labelledby="tab-stats" hidden>
        <div class="pp-pane pp-pane--padded" style="flex:1 1 auto">
          <div class="pp-page-header">
            <div class="pp-page-header__main">
              <h1 class="pp-page-header__title">Corpus Statistics &amp; OCR Quality Assurance</h1>
              <p class="pp-page-header__meta">Randle Cotgrave &amp; Robert Sherwood (London, 1673) · 800 PPI Microfilm Scans · Vision-LLM Pipeline Audit</p>
            </div>
          </div>

          <div class="c1673-kpi-grid" id="stats-kpis" style="margin-top:16px"></div>

          <section class="pp-section" aria-labelledby="sec-letters">
            <div class="pp-section-header">
              <h2 class="pp-section-header__title" id="sec-letters">Entries by Initial Letter</h2>
            </div>
            <div class="pp-card" id="stats-letters"></div>
          </section>

          <section class="pp-section" aria-labelledby="sec-leaves">
            <div class="pp-section-header">
              <h2 class="pp-section-header__title" id="sec-leaves">Digitized Leaf Register &amp; Apple Vision Line-Count Audit</h2>
            </div>
            <div class="pp-table-scroll" tabindex="0" role="region" aria-labelledby="sec-leaves" style="border:1px solid var(--paper-line);border-radius:var(--paper-radius-md);background:var(--paper-surface)">
              <table class="pp-table">
                <thead>
                  <tr>
                    <th scope="col" class="pp-table__num">Leaf</th>
                    <th scope="col">Part</th>
                    <th scope="col">Headers</th>
                    <th scope="col">Signature</th>
                    <th scope="col">Catchword</th>
                    <th scope="col" class="pp-table__num">Entries</th>
                    <th scope="col" class="pp-table__num">Vision Lines</th>
                    <th scope="col" class="pp-table__num">OCR Lines (Δ)</th>
                    <th scope="col">QA Status</th>
                    <th scope="col">Action</th>
                  </tr>
                </thead>
                <tbody id="stats-leaves-tbody"></tbody>
              </table>
            </div>
          </section>
        </div>
      </section>
    </main>

    <footer class="pp-app__footer c1673-footer">
      <span><strong>1673 FR-EN</strong> · Randle Cotgrave &amp; Robert Sherwood, <em>A French and English Dictionary</em> (London, 1673)</span>
      <span class="c1673-mono">{entries_n} entries · {leaves_n} leaves · Offline Paper Portable Bundle</span>
    </footer>
  </div>

  <!-- Visually hidden polite live region for sort/filter status announcements -->
  <div id="sr-status" class="pp-sr-only" role="status" aria-live="polite" aria-atomic="true"></div>

  <!-- Settings slide-out side sheet (native Paper .pp-sheet pattern) -->
  <dialog class="pp-sheet" id="settingsDialog" closedby="any" aria-labelledby="settingsTitle">
    <header class="pp-sheet__header">
      <div>
        <div class="pp-overline">Configuration</div>
        <h2 class="pp-sheet__title" id="settingsTitle">Settings</h2>
      </div>
      <form method="dialog">
        <button class="pp-icon-button pp-icon-button--compact" value="close" aria-label="Close settings" autofocus>
          <svg class="pp-icon" aria-hidden="true"><use href="#x"></use></svg>
        </button>
      </form>
    </header>
    <div class="pp-sheet__body c1673-sheet-body">
      <section class="pp-card" aria-labelledby="appearanceHeading">
        <div class="pp-card__header">
          <h3 class="pp-overline" id="appearanceHeading">Appearance</h3>
        </div>
        <div class="pp-card__body">
          <p class="c1673-set-card-desc" id="appearanceDesc">Choose a theme, or follow your system setting automatically.</p>
          <paper-theme-switch>
            <div class="pp-segmented pp-segmented--fill c1673-mode-seg" role="group" aria-labelledby="appearanceHeading" aria-describedby="appearanceDesc">
              <button class="pp-segmented__item" data-mode="light" type="button" aria-pressed="false">
                <svg class="pp-icon" aria-hidden="true"><use href="#sun"></use></svg>Light
              </button>
              <button class="pp-segmented__item" data-mode="dark" type="button" aria-pressed="false">
                <svg class="pp-icon" aria-hidden="true"><use href="#moon"></use></svg>Dark
              </button>
              <button class="pp-segmented__item" data-mode="system" type="button" aria-pressed="true">
                <svg class="pp-icon" aria-hidden="true"><use href="#monitor"></use></svg>System
              </button>
            </div>
          </paper-theme-switch>
        </div>
      </section>

      <section class="pp-card" aria-labelledby="orthographyHeading">
        <div class="pp-card__header">
          <h3 class="pp-overline" id="orthographyHeading">Orthography &amp; Facsimile</h3>
        </div>
        <div class="pp-card__body">
          <div class="pp-setting">
            <div class="pp-setting__main">
              <span class="pp-setting__label" id="modernSLabel">Modernise long-s (ſ → s)</span>
              <span class="pp-setting__text">Display modern "s" by default while preserving 1673 spelling. Turn off for verbatim diplomatic long-s (shortcut: D).</span>
            </div>
            <div class="pp-setting__control">
              <input class="pp-switch" id="setting-modern-s" type="checkbox" role="switch" checked aria-labelledby="modernSLabel" />
            </div>
          </div>
          <div class="pp-setting">
            <div class="pp-setting__main">
              <span class="pp-setting__label" id="autoFocusLabel">Auto-focus scan on entry</span>
              <span class="pp-setting__text">Zoom the facsimile directly to the selected entry's column and row position.</span>
            </div>
            <div class="pp-setting__control">
              <input class="pp-switch" id="setting-autofocus-scan" type="checkbox" role="switch" checked aria-labelledby="autoFocusLabel" />
            </div>
          </div>
        </div>
      </section>

      <section class="pp-card" aria-labelledby="shortcutsHeading">
        <div class="pp-card__header">
          <h3 class="pp-overline" id="shortcutsHeading">Keyboard Shortcuts</h3>
        </div>
        <div class="pp-card__body">
          <dl class="pp-kv">
            <div><dt>Focus search</dt><dd><kbd>/</kbd> or <kbd>⌘K</kbd></dd></div>
            <div><dt>Navigate rows</dt><dd><kbd>↑</kbd> / <kbd>↓</kbd></dd></div>
            <div><dt>Toggle Modern s / 1673 ſ</dt><dd><kbd>D</kbd></dd></div>
            <div><dt>Step leaves (Facsimile)</dt><dd><kbd>←</kbd> / <kbd>→</kbd></dd></div>
            <div><dt>Open settings</dt><dd><kbd>,</kbd></dd></div>
            <div><dt>Close / clear</dt><dd><kbd>Esc</kbd></dd></div>
          </dl>
        </div>
      </section>

      <section class="pp-card" aria-labelledby="exportsHeading">
        <div class="pp-card__header">
          <h3 class="pp-overline" id="exportsHeading">Edition &amp; Bundled Exports</h3>
        </div>
        <div class="pp-card__body">
          <dl class="pp-kv">
            <div><dt>Edition</dt><dd>Randle Cotgrave &amp; Robert Sherwood (London, 1673)</dd></div>
            <div><dt>Workbook</dt><dd><code>Data exports/1673 FR-EN.xlsx</code></dd></div>
            <div><dt>Database</dt><dd><code>Data exports/1673_FR-EN.sqlite</code> (FTS5)</dd></div>
            <div><dt>Python API</dt><dd><code>Data exports/cotgrave_1673_glossary.py</code></dd></div>
            <div><dt>JSON Corpus</dt><dd><code>Data exports/1673_FR-EN.json</code></dd></div>
          </dl>
        </div>
      </section>
    </div>
  </dialog>

  <!-- Fullscreen Facsimile Lightbox -->
  <dialog class="pp-dialog pp-dialog--media" id="scan-lightbox" closedby="any" aria-labelledby="lightbox-caption">
    <form method="dialog" class="pp-dialog__media">
      <button class="pp-icon-button pp-dialog__close" value="close" aria-label="Close scan lightbox">
        <svg class="pp-icon" aria-hidden="true"><use href="#x"></use></svg>
      </button>
      <img id="lightbox-img" class="c1673-lightbox-img" src="" alt="Full 1673 leaf facsimile" />
      <p id="lightbox-caption" class="pp-dialog__caption"></p>
    </form>
  </dialog>

  <paper-toast-region class="pp-toasts" aria-label="Notifications"></paper-toast-region>

  <script src="assets/js/data-index.js"></script>
  <script src="assets/js/scan.js"></script>
  <script src="assets/js/app.js"></script>
</body>
</html>
"""


def write_launchers_and_readme(meta: Dict[str, Any], dist_dir: Path) -> None:
    readme = f"""================================================================================
1673 FR-EN — RANDLE COTGRAVE & ROBERT SHERWOOD (LONDON, 1673)
A FRENCH AND ENGLISH DICTIONARY — PORTABLE ARCHIVAL EXPLORER & DATA BUNDLE
================================================================================

HOW TO OPEN THIS ARCHIVE (CHOOSE ANY OPTION):

OPTION 1: PURE HTML IN YOUR WEB BROWSER (RECOMMENDED — ZERO INSTALLATION)
  -> Double-click:  Open_1673_FR-EN_(HTML_Browser).html
     (or index.html)
  Opens immediately offline in Chrome, Edge, Safari, or Firefox over file://.
  - {meta['total_entries']:,} transcribed entries across {meta['leaves_transcribed']} of {meta['total_leaves_in_edition']} leaves
  - Early-modern orthographic search folding (long-s ſ->s, u/v, i/j, accents)
  - Diplomatic (1673 ſ) vs Modernised (s) live toggle
  - Interactive pan/zoom 1673 facsimile viewer with 3-column overlays
  - Styled with the Paper Design System (Light, Dark & System modes)

OPTION 2: EXCEL WORKBOOK, SQLITE DB, PYTHON GLOSSARY & JSON
  -> Open folder:   Data exports/
     - 1673 FR-EN.xlsx                (6-worksheet archival Excel workbook with hyperlinks)
     - 1673_FR-EN.sqlite              (SQLite 3 database with FTS5 full-text search)
     - 1673_FR-EN.json                (Complete canonical JSON corpus)
     - cotgrave_1673_glossary.py      (Zero-dependency Python library & CLI)
     - csv/                           (4 flat UTF-8 CSV tables)
     - text/                          (Plain-text diplomatic OCR transcript)

OPTION 3: OPTIONAL LOCAL HTTP LAUNCHER (PORT 8673)
  -> macOS:   double-click run.command
  -> Windows: double-click run.bat
  -> Linux:   ./run.sh

Keep `assets/`, `images/`, `data/`, and `Data exports/` in the same folder as the
HTML files so all relative paths continue to work offline.
================================================================================
"""
    (dist_dir / "README_FIRST.txt").write_text(readme, encoding="utf-8")

    run_cmd = """#!/bin/bash
cd "$(dirname "$0")"
PORT=8673
(sleep 1 && open "http://127.0.0.1:${PORT}/index.html") &
python3 -m http.server "${PORT}" --bind 127.0.0.1
"""
    (dist_dir / "run.command").write_text(run_cmd, encoding="utf-8")
    (dist_dir / "run.command").chmod(0o755)

    run_sh = """#!/bin/sh
cd "$(dirname "$0")"
PORT=8673
python3 -m http.server "${PORT}" --bind 127.0.0.1
"""
    (dist_dir / "run.sh").write_text(run_sh, encoding="utf-8")
    (dist_dir / "run.sh").chmod(0o755)

    run_bat = """@echo off
cd /d "%~dp0"
start "" "http://127.0.0.1:8673/index.html"
python -m http.server 8673 --bind 127.0.0.1
"""
    (dist_dir / "run.bat").write_text(run_bat, encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Build portable Paper-styled 1673 FR-EN HTML distribution.")
    parser.add_argument("--dist-dir", type=Path, default=DIST_DIR)
    args = parser.parse_args()

    # 1. Ensure Paper Design System is vendored & theme verified
    paper_res = vendor_paper(
        target_dir=args.dist_dir / "assets" / "paper",
        theme_out=args.dist_dir / "assets" / "css" / "theme-1673.css",
    )

    # 2. Load canonical corpus
    corpus_path = args.dist_dir / "Data exports" / "1673_FR-EN.json"
    corpus = json.loads(corpus_path.read_text(encoding="utf-8"))

    # 3. Copy app CSS & JS
    css_out = args.dist_dir / "assets" / "css"
    js_out = args.dist_dir / "assets" / "js"
    css_out.mkdir(parents=True, exist_ok=True)
    js_out.mkdir(parents=True, exist_ok=True)
    shutil.copy2(WEB_DIR / "css" / "app.css", css_out / "app.css")
    shutil.copy2(WEB_DIR / "js" / "scan.js", js_out / "scan.js")
    shutil.copy2(WEB_DIR / "js" / "app.js", js_out / "app.js")

    # 4. Build WebP page overviews & classic-script sharded data bundles
    webp_res = build_webp_overviews(corpus["leaves"], args.dist_dir)
    bundle_res = build_data_bundles(corpus, args.dist_dir)

    # 5. Render HTML with inlined Paper Lucide SVG sprite (file:// safe)
    sprite = extract_inline_svg_sprite(args.dist_dir / "assets" / "paper" / "icons.svg")
    html = render_html(corpus["metadata"], sprite)
    (args.dist_dir / "index.html").write_text(html, encoding="utf-8")
    (args.dist_dir / "Open_1673_FR-EN_(HTML_Browser).html").write_text(html, encoding="utf-8")

    # 6. Write README & portable launchers
    write_launchers_and_readme(corpus["metadata"], args.dist_dir)

    print(json.dumps({
        "paper": paper_res,
        "webp": webp_res,
        "bundle": bundle_res,
        "html_entrypoints": [
            str(args.dist_dir / "Open_1673_FR-EN_(HTML_Browser).html"),
            str(args.dist_dir / "index.html"),
        ],
    }, indent=2))


if __name__ == "__main__":
    main()
