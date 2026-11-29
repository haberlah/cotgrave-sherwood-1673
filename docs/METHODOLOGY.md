# Digitisation and quality-audit methodology

This document describes the 5-stage pipeline used to transcribe all 815 leaves of the 1673 London edition of Randle Cotgrave and Robert Sherwood's *A French and English Dictionary* from the 800 PPI Internet Archive JPEG2000 microfilm archive.

## Primary source structure

Analysis of all 815 leaves established the exact physical pagination of the 1673 volume:

| Section | Leaves | Layout | Description |
| :--- | :--- | :--- | :--- |
| Front matter and grammar | `0000–0023` | 18 full-page + 6 three-column | Title page, James Howell's preface, grammatical treatises, and 3-column French verb and idiom tables (`0008–0009`, `0011–0014`) |
| Part I: Cotgrave (FR to EN) | `0024–0605` | 582 three-column | French headwords in roman type with English definitions in italic type |
| Part II title and preface | `0606–0609` | 4 full-page | Robert Sherwood's 1672/1673 title page (`0606`), blank verso (`0607`), and reader's preface (`0608–0609`) |
| Part II: Sherwood (EN to FR) | `0610–0807` | 198 three-column | English headwords set in 17th-century blackletter (Gothic) type with French glosses in italic type |
| Back matter and appendix | `0808–0814` | 4 full-page + 3 three-column | Supplementary treatises, blank leaf (`0811`), and 3-column appendix (`0812–0814`) |

## Stage 1: Deterministic column slicing and Apple Vision line anchors

Dense 17th-century folio pages contain 80 to 88 printed lines per column across 3 vertical columns separated by thin rules. Passing a full-page image to a vision-language model causes line skipping and middle-column hallucinations. `src/stage1_slice.py` eliminates that failure mode before transcription starts:

1. **Border masking and deskewing:** Each 800 PPI JPEG2000 scan is rotated according to the Internet Archive `rotations.json` metadata, masked to isolate the paper leaf from dark microfilm margins, and fine-deskewed.
2. **Rule-based 3-column geometry:** Vertical and horizontal projection profiles locate the 2 interior column dividers, outer bounding rules, header divider rule, and footer boundary. Each column is sliced into 3 overlapping vertical bands (`top` 0–38%, `mid` 31–69%, `bot` 62–100%) with a 28-pixel lateral cushion so descenders and wide blackletter capitals are never clipped.
3. **Independent line-count anchors:** A native Swift helper (`src/vision_lines.swift`) runs Apple Vision (`VNRecognizeTextRequest`, accurate level, language correction disabled) over every tile to record deduplicated line coordinates and anchor text.

## Stage 2: Column-level diplomatic transcription

`src/stage2_transcribe.py` transcribes each column from its 3 overlapping high-resolution bands and header strip under a strict JSON schema:

- Preserves diplomatic 1673 spelling, medial long-s (`ſ`), obsolete daggers (`†`), proverb markers (`Prov.`), grammatical gender markers (`: m.`, `: f.`), and headword typeface (`roman`, `blackletter`, `italic`).
- Captures `leading_continuation_text` at the top of a column and `trailing_incomplete_entry` at the bottom so split entries are reconstructed programmatically.
- Records bottom-right signature marks (for example, `S 2`) and catchwords located inside the lower margin of Column 3.

## Stage 3: Automated 5-gate audit and Pass-2 verification

Every transcribed leaf is evaluated by `src/stage3_audit.py` against 5 deterministic gates:

1. **Line-count parity:** Compares reported printed lines against the independent Apple Vision line count (flagging deltas larger than 3 lines).
2. **Alphabetical order and running headers:** Checks headword progression against the 3-letter running header while stripping leading French and English particles (`s'`, `se`, `de`, `to`, `a`, `an`, `the`).
3. **Cross-page catchword continuity:** Verifies that Column 3's catchword matches the opening words of the following leaf.
4. **Zero-placeholder enforcement:** Rejects any occurrence of `[...]`, `[illegible]`, `[unclear]`, `[unreadable]`, or truncation markers.
5. **High-resolution zoom adjudication:** Columns flagged by Gates 1–4 are re-verified in Pass 2 against the original tiles (plus 2x Lanczos unsharp-masked crops where required). Across the full volume, 621 leaves passed all 5 gates on the first pass and 183 leaves received Pass-2 column verification, yielding 0 placeholder hits across all 104,481 entries.

## Stage 4: Stitching, line alignment, and orthographic normalisation

`src/build_corpus_data.py` assembles the verified leaves into a single relational corpus:

- **Continuation stitching:** Joins 516 cross-column wraps and 199 cross-page wraps (`715` continuations in total), recording `continued_on_leaf` and `continued_on_col` provenance.
- **Per-entry scan alignment:** Monotonically aligns each entry's headword and italic gloss tokens against Apple Vision line coordinates, clamped by entry character length, to produce normalised `[y0, y1]` (0–1000) highlight boxes for the interactive scan viewer.
- **Orthographic layers:** Preserves verbatim 1673 text (`raw_entry`, `headword_as_printed`), generates modernised-s display forms (`ſ` to `s` while keeping 1673 spelling intact), and computes folded search keys (`ſ` to `s`, `æ` to `ae`, `œ` to `oe`, diacritic stripping, and historical `i/j` and `u/v` folding).

## Stage 5: Portable deliverables

`src/build_excel_workbook.py`, `src/build_portable_app.py`, and `src/build_release_assets.py` emit all archival exports and the offline Paper Design System browser application. Classic-script sharded chunks (`assets/js/chunks/leaves_XXXX_YYYY.js`) and an inline SVG icon sprite allow the web application to run cleanly over both `file://` and `http://` with zero runtime network dependencies.
