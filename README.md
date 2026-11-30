# Cotgrave & Sherwood (1673): A French and English Dictionary

[![Live Explorer](https://img.shields.io/badge/live%20explorer-haberlah.github.io-9c2b2e)](https://haberlah.github.io/cotgrave-sherwood-1673/)
[![Zenodo DOI 10.5281/zenodo.24669044](https://zenodo.org/badge/DOI/10.5281/zenodo.24669044.svg)](https://doi.org/10.5281/zenodo.24669044)
[![Hugging Face Datasets](https://img.shields.io/badge/Hugging%20Face-dataset-ffd21e)](https://huggingface.co/datasets/haberlah/cotgrave-sherwood-1673)
[![CI](https://github.com/haberlah/cotgrave-sherwood-1673/actions/workflows/ci.yml/badge.svg)](https://github.com/haberlah/cotgrave-sherwood-1673/actions/workflows/ci.yml)
[![Entries](https://img.shields.io/badge/entries-104%2C481-9c2b2e)](docs/SCHEMA.md)
[![Leaves](https://img.shields.io/badge/leaves-815%20%2F%20815-2f6f4e)](docs/METHODOLOGY.md)
[![Code Licence: MIT](https://img.shields.io/badge/code-MIT-3b5998)](LICENSE)
[![Corpus Licence: CC0 1.0](https://img.shields.io/badge/corpus-CC0%201.0-4a5568)](LICENSE)

Complete machine-readable diplomatic transcription, structured database suite, and offline browser explorer for the 1673 London edition of Randle Cotgrave and Robert Sherwood's *A French and English Dictionary* (edited by James Howell). All 815 leaves and 104,481 bilingual entries have been transcribed from the 800 PPI Internet Archive microfilm scans, audited across 5 automated quality gates with 0 placeholder tokens, and archived permanently on [Zenodo (`10.5281/zenodo.24669044`)](https://doi.org/10.5281/zenodo.24669044) for offline research on macOS, Windows, and Linux.

**Try it now in your browser:** <https://haberlah.github.io/cotgrave-sherwood-1673/>

![1673 FR-EN offline explorer showing Part I Cotgrave entry Consonance alongside the highlighted 1673 column scan](docs/screenshots/hero-light.png)

## Quick start

Browse directly online at <https://haberlah.github.io/cotgrave-sherwood-1673/>, or download any archival package from the permanent [Zenodo dataset record (`10.5281/zenodo.24669044`)](https://doi.org/10.5281/zenodo.24669044) (all assets include SHA-256 verification digests in [`SHA256SUMS.txt`](https://zenodo.org/records/24669044/files/SHA256SUMS.txt?download=1)):

### Browse offline in any web browser (no installation)

1. Download [`cotgrave-sherwood-1673-offline-app-v1.0.0.zip`](https://zenodo.org/records/24669044/files/cotgrave-sherwood-1673-offline-app-v1.0.0.zip?download=1) (387.9 MB) from Zenodo.
2. Unzip the archive on macOS or Windows.
3. Double-click `01_OPEN_1673_FR-EN_Dictionary.html` inside the extracted `1673 FR-EN` folder.

The application runs locally over `file://` or `http://` with zero runtime network requests, bundled Paper Design System typography, instant search across all 104,481 entries, a live toggle between modernised `s` and verbatim 1673 long-s (`ſ`), zoomable 1400 px greyscale page scans with entry-level highlight boxes, and direct per-leaf links to the primary 800 PPI scans on the Internet Archive.

### Load in Python via Hugging Face Datasets

The tabular corpus is also mirrored as 4 Zstd Parquet tables (`entries`, `leaves`, `cross_references`, `glossary`) at <https://huggingface.co/datasets/haberlah/cotgrave-sherwood-1673>:

```python
from datasets import load_dataset

entries = load_dataset("haberlah/cotgrave-sherwood-1673", split="train")
leaves = load_dataset("haberlah/cotgrave-sherwood-1673", "leaves", split="train")
```

### Query from Python or SQLite

Download [`cotgrave-sherwood-1673-sqlite-v1.0.0.zip`](https://zenodo.org/records/24669044/files/cotgrave-sherwood-1673-sqlite-v1.0.0.zip?download=1) (24.9 MB), unzip it, and query directly with the bundled zero-dependency Python CLI or standard `sqlite3`:

```bash
# Headword lookup (modernised s by default; pass --diplomatic for verbatim 1673 ſ)
python3 cotgrave_1673_glossary.py lookup Consonance
python3 cotgrave_1673_glossary.py search "Addicted" --limit 5

# Direct SQLite FTS5 query
sqlite3 1673_FR-EN.sqlite \
  "SELECT e.entry_id, e.direction, e.headword_normalised, e.target_gloss_modernised
   FROM entries_fts f JOIN entries e ON e.entry_id = f.entry_id
   WHERE entries_fts MATCH 'Consonance' LIMIT 5;"
```

### Open in Excel

Download [`cotgrave-sherwood-1673-workbook-v1.0.0.xlsx`](https://zenodo.org/records/24669044/files/cotgrave-sherwood-1673-workbook-v1.0.0.xlsx?download=1) (16.3 MB) for a 6-worksheet workbook with executive summaries, full Part I and Part II tables (both modernised `s` and diplomatic `1673 ſ` columns), a curated glossary sheet, a relational cross-reference bridge table for PivotTables, and a leaf provenance register with clickable Internet Archive scan links.

## Corpus statistics

| Metric | Measured count | Notes |
| :--- | ---: | :--- |
| Physical leaves transcribed | 815 / 815 | 100% coverage (`leaf_0000` to `leaf_0814`) |
| Total dictionary entries | 104,481 | 0 placeholder or `[illegible]` tokens |
| Part I: Cotgrave (French to English) | 66,033 | Leaves `0024–0605` (roman headwords, italic glosses) |
| Part II: Sherwood (English to French) | 37,437 | Leaves `0610–0807` (17th-century blackletter headwords) |
| Front-matter grammar and back-matter appendix | 1,011 | 3-column grammatical tables (`0008–0014`, `0812–0814`) |
| Blackletter headword entries | 37,229 | Tagged individually (`headword_typeface = "blackletter"`) |
| Entries containing medial long-s (`ſ`) | 72,930 | Preserved verbatim and modernised for display/search |
| Obsolete dagger (`†`) terms | 4,565 | Cotgrave's explicit archaism marker |
| Proverbs (`Prov.`) | 3,404 | Bilingual 17th-century proverbs and adages |
| Sub-entries and idioms | 28,584 | Linked to parent headwords where indented |
| Stitched continuations | 715 | 516 cross-column wraps and 199 cross-page wraps |
| Internal cross-references | 13,813 | `See`, `Look`, `Voyez`, `as`, and `Comme` links |
| Curated glossary records | 43,448 | Grammar markers, obsolete terms, proverbs, hubs, idioms |
| First-pass 5-gate audit pass rate | 621 / 815 | Remaining 183 flagged leaves received Pass-2 column verification |

## Available distribution formats

All large binary archives are preserved permanently on [Zenodo (`10.5281/zenodo.24669044`)](https://doi.org/10.5281/zenodo.24669044) so `git clone` stays fast (7.4 MB compressed) without Git LFS quota limits.

| Archive (Zenodo `v1.0.0`) | Compressed size | Uncompressed | Contents |
| :--- | ---: | ---: | :--- |
| [`cotgrave-sherwood-1673-offline-app-v1.0.0.zip`](https://zenodo.org/records/24669044/files/cotgrave-sherwood-1673-offline-app-v1.0.0.zip?download=1) | 387.9 MB | ~652 MB | Offline Paper HTML app, all 815 WebP scans, Excel workbook, SQLite DB, JSON, CSVs, text, Python CLI |
| [`cotgrave-sherwood-1673-sqlite-v1.0.0.zip`](https://zenodo.org/records/24669044/files/cotgrave-sherwood-1673-sqlite-v1.0.0.zip?download=1) | 24.9 MB | 93.0 MB | `1673_FR-EN.sqlite` (FTS5 indexed) and `cotgrave_1673_glossary.py` |
| [`cotgrave-sherwood-1673-workbook-v1.0.0.xlsx`](https://zenodo.org/records/24669044/files/cotgrave-sherwood-1673-workbook-v1.0.0.xlsx?download=1) | 16.3 MB | 16.3 MB | 6-worksheet `1673 FR-EN.xlsx` with Excel Tables and cross-sheet jump links |
| [`cotgrave-sherwood-1673-json-v1.0.0.json.gz`](https://zenodo.org/records/24669044/files/cotgrave-sherwood-1673-json-v1.0.0.json.gz?download=1) | 11.5 MB | 131.6 MB | Complete canonical `1673_FR-EN.json` corpus |
| [`cotgrave-sherwood-1673-csv-text-v1.0.0.zip`](https://zenodo.org/records/24669044/files/cotgrave-sherwood-1673-csv-text-v1.0.0.zip?download=1) | 9.3 MB | 37.2 MB | 4 UTF-8 CSV tables, plain-text diplomatic transcript, and Python CLI |
| [`SHA256SUMS.txt`](https://zenodo.org/records/24669044/files/SHA256SUMS.txt?download=1) | < 1 KB | < 1 KB | SHA-256 verification checksums for all release assets |

## Editorial conventions and typography

- **Modernised `s` by default with live diplomatic toggle:** All displays default to modernised `s` (`ſ` replaced with `s`, retaining authentic 1673 spelling such as *accorder*, *bloude*, and *scholler*). Pressing `D` in the browser app (or passing `--diplomatic` to the Python CLI, or inspecting the `Diplomatic (1673 ſ)` column in Excel) switches immediately to verbatim 1673 orthography.
- **Early modern search folding:** Search automatically folds `ſ` to `s`, `æ` to `ae`, `œ` to `oe`, diacritics, and historical `i/j` and `u/v` alternations so modern spellings locate 17th-century lemmas.
- **Exact entry highlighting:** Clicking any entry focuses the corresponding 1673 column scan and draws a Rubric Carmine bounding box over the entry's aligned vertical span (`y_span`).
- **Part II blackletter preservation:** Sherwood's English-to-French half distinguishes 17th-century Gothic/blackletter headwords from roman articles (`A`, `An`, `To`, `The`) and italic French glosses.

![Part II Sherwood English-to-French blackletter entry highlighted in dark mode](docs/screenshots/part2-blackletter-dark.png)

## Digitisation pipeline and quality assurance

All 815 leaves were processed through a 5-stage deterministic pipeline documented in [docs/METHODOLOGY.md](docs/METHODOLOGY.md) and defined structurally in [docs/SCHEMA.md](docs/SCHEMA.md):

1. **Stage 1 (`src/stage1_slice.py`, `src/vision_lines.swift`):** Border masking, deskewing, OpenCV 3-column rule detection, 3 overlapping vertical bands per column, and native Apple Vision (`VNRecognizeTextRequest`) deduplicated line-count anchors.
2. **Stage 2 (`src/stage2_transcribe.py`):** Column-level structured JSON transcription capturing diplomatic text, headword typeface, gender markers, running headers, signatures, catchwords, and cross-break continuations.
3. **Stage 3 (`src/stage3_audit.py`):** Automated 5-gate verification (Apple Vision line-count parity, alphabetical progression, cross-page catchword continuity, zero-placeholder enforcement, and Pass-2 re-verification with 2x Lanczos crops on flagged columns).
4. **Stage 4 (`src/build_corpus_data.py`):** Cross-column and cross-page continuation stitching, monotonic entry-to-line `y_span` alignment, cross-reference resolution, and FTS5 indexing.
5. **Stage 5 (`src/build_excel_workbook.py`, `src/build_portable_app.py`, `src/build_release_assets.py`):** Deterministic packaging of all archival formats and the WCAG 2.2 AA verified Paper Design System web application (minimum contrast ratio 5.17:1 across 20 checked token pairs in light and dark modes).

## Primary archival source

The transcription derives from the 800 PPI Early English Books Online microfilm digitisation hosted by the Internet Archive:

- **Edition:** Randle Cotgrave and Robert Sherwood, *A French and English Dictionary … with another in English and French*, edited by James Howell (London: Printed for Anthony Dolle, and are to be sold by Thomas Williams, at the Golden Ball in Hosier-Lane, 1673).
- **Internet Archive item:** <https://archive.org/details/bim_early-english-books-1641-1700_a-french-and-english-dic_cotgrave-randle_1673>
- **Source JP2 archive verified MD5:** `dfcebbc6d389c50c2739494aeaebb0a7` (`4,908,642,618` bytes).
- **Leaf-level deep links:** Every leaf record (`leaf_0000` to `leaf_0814`) links directly to `.../page/n<leaf_num>/mode/1up` in the SQLite `leaves` table, Excel register, JSON exports, and browser inspector.

## Reproducing the build locally

This repository commits the 815 canonical self-contained leaf files (`data/leaves/leaf_0000.json` to `data/leaves/leaf_0814.json`), the vendored Paper Design System snapshot (`web/vendor/paper/`), and all builder scripts. To regenerate SQLite, JSON, CSVs, diplomatic text, Python CLI, Excel workbook, and the offline HTML app from scratch:

```bash
git clone https://github.com/haberlah/cotgrave-sherwood-1673.git
cd cotgrave-sherwood-1673
python3 -m pip install Pillow openpyxl
make build
make verify
make serve
```

Then open <http://127.0.0.1:8673/> in your browser. To skip the 6-sheet Excel build during rapid iteration, run `make build-fast`.

## Contributing corrections

Because all 815 leaves are stored as individual, human-diffable JSON files in `data/leaves/`, any misread letter or punctuation mark can be fixed with a small pull request checked automatically by CI. See [CONTRIBUTING.md](CONTRIBUTING.md) for the workflow and orthographic rules, and [SECURITY.md](SECURITY.md) for security verification details.

## Citation and licence

GitHub exposes ready-to-copy APA and BibTeX entries via [CITATION.cff](CITATION.cff), referencing the permanent Zenodo DOI [`10.5281/zenodo.24669044`](https://doi.org/10.5281/zenodo.24669044).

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

- **Code (`src/`, `web/`, `tests/`, `Makefile`):** MIT License ([LICENSE](LICENSE))
- **1673 transcription and structured corpus (`data/leaves/` and derived exports):** CC0 1.0 Universal (Public Domain Dedication)
- **Vendored UI and font assets (`web/vendor/paper/`):** Paper Design System (MIT), Lucide icons (ISC), Inter and IBM Plex Mono (SIL OFL 1.1)
