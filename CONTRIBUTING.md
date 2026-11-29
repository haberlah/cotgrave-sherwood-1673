# Contributing corrections

The canonical transcription lives in 815 individual leaf files under `data/leaves/leaf_0000.json` through `data/leaves/leaf_0814.json`. Every derived export (SQLite FTS5, JSON, Excel, CSV, plain text, and the offline browser app) is built deterministically from those files.

## Correcting an OCR reading

1. Locate the entry's leaf and column identifier (for example, `L0154-C1-019` refers to `data/leaves/leaf_0154.json`, Column 1, entry 19).
2. Verify the printed reading against the 800 PPI primary scan using the leaf's Internet Archive link recorded in `_meta.source_url` (for example, <https://archive.org/details/bim_early-english-books-1641-1700_a-french-and-english-dic_cotgrave-randle_1673/page/n154/mode/1up>).
3. Edit the affected entry in `data/leaves/leaf_XXXX.json` while preserving 1673 diplomatic orthography in `raw_entry`, `headword_as_printed`, and `target_gloss` (including medial long-s `ſ` and original spelling). Keep modernised `s` in `headword_normalised`.
4. Do not insert editorial placeholders such as `[...]`, `[illegible]`, or `[unclear]`.
5. Run local verification before opening a pull request:

```bash
make build-fast
make verify
```

Pull requests are checked automatically by GitHub Actions against all 815 leaf files, zero-placeholder rules, SQLite FTS5 indexing, Python CLI lookups, and JavaScript syntax checks.
