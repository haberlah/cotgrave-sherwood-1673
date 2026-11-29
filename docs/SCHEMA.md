# Corpus schema reference

All structured exports (`1673_FR-EN.sqlite`, `1673_FR-EN.json`, `csv/*.csv`, and `data/leaves/leaf_XXXX.json`) share a consistent relational model.

## SQLite database (`1673_FR-EN.sqlite`)

### `leaves` (815 rows)

| Column | Type | Description |
| :--- | :--- | :--- |
| `leaf_num` | `INTEGER PRIMARY KEY` | 0-indexed physical leaf number (`0` to `814`) matching the Internet Archive JP2 archive |
| `part` | `TEXT` | Section identifier (`front_matter`, `french_to_english`, `english_to_french`, `back_matter`, `blank`) |
| `layout_type` | `TEXT` | `three_column_dictionary` or `non_3col` |
| `hdr1`, `hdr2`, `hdr3` | `TEXT` | Running 3-letter headers for Columns 1, 2, and 3 |
| `signature` | `TEXT` | Printed gathering signature (for example, `S 2`, `Aaaaa 2`) |
| `catchword` | `TEXT` | Bottom-right catchword linking to the next leaf |
| `entry_count` | `INTEGER` | Total dictionary entries starting on this leaf |
| `vision_lines_total` | `INTEGER` | Total deduplicated printed lines detected by Apple Vision |
| `reported_lines_total` | `INTEGER` | Total printed lines reported by Stage 2/3 transcription |
| `source_pass` | `TEXT` | `pass1` or `pass2_verified` |
| `audit_passed` | `INTEGER` | `1` if all 5 automated audit gates passed without flags, else `0` |
| `catchword_ok` | `INTEGER` | `1` if catchword matched next leaf, `0` if flagged, `NULL` where absent |
| `scan_webp` | `TEXT` | Relative path to the 1400 px greyscale WebP scan (`images/leaves/leaf_XXXX.webp`) |
| `source_url` | `TEXT` | Direct Internet Archive leaf URL (`.../page/n<leaf_num>/mode/1up`) |
| `frame_json` | `TEXT` | JSON geometry of the printed frame and column rules |

### `entries` (104,481 rows)

| Column | Type | Description |
| :--- | :--- | :--- |
| `entry_id` | `TEXT PRIMARY KEY` | Stable identifier in `LXXXX-CY-ZZZ` format (leaf, column, sequence in column) |
| `leaf_num`, `col_index`, `seq_in_col` | `INTEGER` | Physical location within the 1673 edition |
| `part`, `direction` | `TEXT` | `french_to_english` (`FR→EN`) or `english_to_french` (`EN→FR`) |
| `header`, `letter` | `TEXT` | Column running header and normalised A–Z bucket |
| `headword_as_printed` | `TEXT` | Diplomatic 1673 headword (retains medial `ſ` and original orthography) |
| `headword_normalised` | `TEXT` | Modernised-s headword (`ſ` replaced with `s`; 1673 spelling otherwise unchanged) |
| `headword_folded` | `TEXT` | Lowercase, diacritic-stripped, ligature-folded search form |
| `alpha_key` | `TEXT` | Particle-stripped, `i/j` and `u/v` folded alphabetical sort and cross-reference key |
| `headword_typeface` | `TEXT` | `roman`, `blackletter`, or `italic` |
| `pos_or_gender` | `TEXT` | Grammatical or gender marker (`m.`, `f.`, `m. ée: f.`, etc.) |
| `is_obsolete_dagger` | `INTEGER` | `1` if marked with Cotgrave's obsolete dagger (`†`) |
| `is_proverb` | `INTEGER` | `1` if containing a `Prov.` proverb entry |
| `is_subentry_or_idiom` | `INTEGER` | `1` if an indented sub-entry, collocation, or idiom |
| `parent_headword` | `TEXT` | Parent lemma for sub-entries where applicable |
| `raw_entry` | `TEXT` | Full diplomatic 1673 entry text (with cross-column/cross-page wraps stitched) |
| `raw_modernised` | `TEXT` | Full entry text with `ſ` modernised to `s` |
| `target_gloss` | `TEXT` | Diplomatic translation or definition |
| `target_gloss_modernised` | `TEXT` | Translation or definition with `ſ` modernised to `s` |
| `cross_references_json` | `TEXT` | JSON array of extracted `See` / `Look` / `Voyez` / `as` / `Comme` targets |
| `continued_on_leaf`, `continued_on_col` | `INTEGER` | Continuation target leaf and column if stitched across a break |

### `entries_fts` (FTS5 virtual table)

Full-text index (`unicode61 remove_diacritics 2`) indexing `headword_normalised`, `headword_folded`, `target_gloss_modernised`, and `raw_folded`, keyed by unindexed `entry_id`.

### `cross_references` (13,813 rows) and `glossary_terms` (43,448 rows)

- `cross_references` stores each directed internal reference (`source_entry_id`, `target_headword`, `target_folded`, `resolved_entry_id`).
- `glossary_terms` aggregates grammatical conventions, obsolete (`†`) terms, proverbs (`Prov.`), cross-reference hubs, and idiomatic sub-entries with frequencies and source `entry_ids_json`.

## Canonical leaf files (`data/leaves/leaf_XXXX.json`)

Each leaf file in `data/leaves/` is self-contained and human-diffable:

- Top-level keys: `leaf_num`, `part`, `layout_type`, `running_headers`, `signature`, `catchword`, `columns` (or `full_text` for non-3-column pages), and `_meta`.
- `_meta` stores `source_pass`, `audit_passed`, `catchword_ok`, `source_url`, `width`, `height`, `deskew_deg`, `frame`, and `vision_col_lines`.
- Each entry inside `columns[*].entries` includes pre-aligned `y_span` (`[y0, y1]` in 0–1000 normalised page coordinates) so the offline browser app can be rebuilt without the raw 800 PPI tile cache.
