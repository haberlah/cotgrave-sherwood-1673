"""Integrity and regression checks for the 1673 Cotgrave & Sherwood corpus."""

from __future__ import annotations

import json
import re
import sqlite3
import subprocess
import unittest
from pathlib import Path

from vendor_paper import verify_theme_wcag

PROJECT_ROOT = Path(__file__).resolve().parent.parent
LEAVES_DIR = PROJECT_ROOT / "data" / "leaves"
VENDOR_PAPER_DIR = PROJECT_ROOT / "web" / "vendor" / "paper"
DIST_DIR = PROJECT_ROOT / "dist"
EXPORTS_DIR = DIST_DIR / "Data exports"

PLACEHOLDER_RE = re.compile(
    r"\[\s*(?:\.\.\.|…|illegible|unclear|unreadable|missing|truncated)\s*\]",
    re.IGNORECASE,
)


class TestCanonicalLeaves(unittest.TestCase):
    def test_all_815_leaves_present_and_clean(self) -> None:
        files = sorted(LEAVES_DIR.glob("leaf_[0-9][0-9][0-9][0-9].json"))
        self.assertEqual(len(files), 815, f"Expected 815 leaf files, found {len(files)}")
        nums = [int(p.stem.split("_")[1]) for p in files]
        self.assertEqual(nums, list(range(815)))

        total_entries = 0
        placeholder_hits = []
        for p in files:
            data = json.loads(p.read_text(encoding="utf-8"))
            self.assertIn("_meta", data, f"Missing _meta in {p.name}")
            self.assertTrue(
                str(data["_meta"].get("source_url", "")).startswith("https://archive.org/details/"),
                f"Missing Archive.org source_url in {p.name}",
            )
            for col in data.get("columns") or []:
                for ent in col.get("entries") or []:
                    total_entries += 1
                    raw = ent.get("raw_entry") or ""
                    if PLACEHOLDER_RE.search(raw):
                        placeholder_hits.append((p.name, raw[:80]))

        self.assertGreater(total_entries, 100000)
        self.assertEqual(placeholder_hits, [], f"Found placeholder tokens: {placeholder_hits[:5]}")

    def test_vendored_paper_manifest_and_wcag(self) -> None:
        import hashlib

        manifest = json.loads((VENDOR_PAPER_DIR / "manifest.json").read_text(encoding="utf-8"))
        self.assertTrue(manifest.get("files"))
        for rel, expected in manifest["files"].items():
            target = VENDOR_PAPER_DIR / rel
            self.assertTrue(target.exists(), f"Missing vendored file: {rel}")
            actual = hashlib.sha256(target.read_bytes()).hexdigest()
            self.assertEqual(actual, expected, f"SHA-256 mismatch on {rel}")

        checks = verify_theme_wcag()
        self.assertEqual(len(checks), 20)
        self.assertGreaterEqual(min(r["ratio"] for r in checks), 4.5)


class TestBuiltDeliverables(unittest.TestCase):
    def test_sqlite_fts_and_cli_if_built(self) -> None:
        db_path = EXPORTS_DIR / "1673_FR-EN.sqlite"
        if not db_path.exists():
            self.skipTest("dist/ not built yet; run `make build-fast` first")

        conn = sqlite3.connect(str(db_path))
        try:
            e_cnt = conn.execute("SELECT COUNT(*) FROM entries").fetchone()[0]
            fts_cnt = conn.execute("SELECT COUNT(*) FROM entries_fts").fetchone()[0]
            l_cnt = conn.execute("SELECT COUNT(*) FROM leaves").fetchone()[0]
            url_cnt = conn.execute(
                "SELECT COUNT(*) FROM leaves WHERE source_url LIKE 'https://archive.org/details/%'"
            ).fetchone()[0]
            cons_hits = conn.execute(
                "SELECT COUNT(*) FROM entries_fts WHERE entries_fts MATCH 'Consonance'"
            ).fetchone()[0]
        finally:
            conn.close()

        self.assertEqual(l_cnt, 815)
        self.assertEqual(url_cnt, 815)
        self.assertEqual(e_cnt, fts_cnt)
        self.assertGreaterEqual(cons_hits, 1)

        cli = EXPORTS_DIR / "cotgrave_1673_glossary.py"
        res = subprocess.run(
            ["python3", str(cli), "lookup", "Consonance"],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertIn("Consonance", res.stdout)


if __name__ == "__main__":
    unittest.main()
