#!/usr/bin/env python3
"""
Copy and verify the vendored Paper Design System into dist/assets/paper/ with
SHA-256 manifest verification, and emit the WCAG 2.2 AA verified Archival Rubric
Carmine 6-token app theme (dist/assets/css/theme-1673.css).

Defaults to the in-repo vendored snapshot at `web/vendor/paper/`; set the
`PAPER_REPO` environment variable to refresh directly from a local Paper checkout.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Tuple

PROJECT_ROOT = Path(__file__).resolve().parent.parent
IN_REPO_VENDOR = PROJECT_ROOT / "web" / "vendor" / "paper"
PAPER_REPO = Path(os.environ["PAPER_REPO"]) if os.environ.get("PAPER_REPO") else None
DIST_ROOT = PROJECT_ROOT / "dist"
PAPER_VENDOR_DIR = DIST_ROOT / "assets" / "paper"
THEME_OUT = DIST_ROOT / "assets" / "css" / "theme-1673.css"

WEB_FILES = (
    "paper.css",
    "paper.tokens.css",
    "paper-mode.js",
    "paper.js",
    "icons.svg",
    "LICENSE-lucide.txt",
    "fonts/inter-latin-wght-normal.woff2",
    "fonts/ibm-plex-mono-latin-500-normal.woff2",
    "fonts/ibm-plex-mono-latin-600-normal.woff2",
    "fonts/LICENSE-inter.txt",
    "fonts/LICENSE-ibm-plex-mono.txt",
)

# Paper base surfaces (from paper/docs/tokens.md) for WCAG 2.2 AA verification
PAPER_SURFACES = {
    "light": {
        "bg": "#f7f7f8",
        "surface": "#ffffff",
        "surface-2": "#f1f2f4",
        "surface-3": "#e8eaed",
        "text": "#111418",
        "text-dim": "#5c6570",
    },
    "dark": {
        "bg": "#0e1012",
        "surface": "#15181b",
        "surface-2": "#1c2024",
        "surface-3": "#252a30",
        "text": "#eef1f4",
        "text-dim": "#9aa3ac",
    },
}

# 1673 FR-EN Archival Rubric Carmine theme — strictly 6 tokens per mode (Paper Principle #3)
RUBRIC_THEME = {
    "light": {
        "accent": "#9c2b2e",
        "accent-ink": "#ffffff",
        "accent-soft": "#f9eded",
        "accent-line": "#e4bfc0",
        "accent-dim": "#7b1f22",
        "focus-ring": "#9c2b2e",
    },
    "dark": {
        "accent": "#e07a7d",
        "accent-ink": "#0e1012",
        "accent-soft": "#2c191b",
        "accent-line": "#5f3235",
        "accent-dim": "#efa4a6",
        "focus-ring": "#efa4a6",
    },
}


def hex_to_srgb(h: str) -> Tuple[float, float, float]:
    h = h.lstrip("#")
    return tuple(int(h[i : i + 2], 16) / 255.0 for i in (0, 2, 4))


def rel_luminance(h: str) -> float:
    r, g, b = hex_to_srgb(h)
    def lin(c: float) -> float:
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


def contrast_ratio(c1: str, c2: str) -> float:
    l1, l2 = rel_luminance(c1), rel_luminance(c2)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def verify_theme_wcag() -> List[Dict[str, object]]:
    """Verify every permitted pair from paper/docs/theming.md >= 4.5:1 in both modes."""
    results = []
    failures = []
    for mode in ("light", "dark"):
        t = RUBRIC_THEME[mode]
        s = PAPER_SURFACES[mode]
        pairs = [
            ("accent", t["accent"], "surface", s["surface"]),
            ("accent-ink", t["accent-ink"], "accent", t["accent"]),
            ("accent-ink", t["accent-ink"], "accent-dim", t["accent-dim"]),
            ("accent-dim", t["accent-dim"], "bg", s["bg"]),
            ("accent-dim", t["accent-dim"], "surface", s["surface"]),
            ("accent-dim", t["accent-dim"], "surface-2", s["surface-2"]),
            ("accent-dim", t["accent-dim"], "surface-3", s["surface-3"]),
            ("accent-dim", t["accent-dim"], "accent-soft", t["accent-soft"]),
            ("text", s["text"], "accent-soft", t["accent-soft"]),
            ("text-dim", s["text-dim"], "accent-soft", t["accent-soft"]),
        ]
        for fg_name, fg_hex, bg_name, bg_hex in pairs:
            ratio = round(contrast_ratio(fg_hex, bg_hex), 2)
            ok = ratio >= 4.5
            row = {
                "mode": mode,
                "pair": f"{fg_name} on {bg_name}",
                "fg": fg_hex,
                "bg": bg_hex,
                "ratio": ratio,
                "pass_aa": ok,
            }
            results.append(row)
            if not ok:
                failures.append(row)
    if failures:
        raise RuntimeError(f"WCAG 2.2 AA contrast failures: {json.dumps(failures, indent=2)}")
    return results


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def vendor_paper(target_dir: Path = PAPER_VENDOR_DIR, theme_out: Path = THEME_OUT) -> Dict[str, object]:
    target_dir.mkdir(parents=True, exist_ok=True)
    hashes: Dict[str, str] = {}

    if PAPER_REPO is not None and (PAPER_REPO / "dist").is_dir():
        dist_src = PAPER_REPO / "dist"
        commit = "unknown"
        try:
            commit = subprocess.check_output(
                ["git", "-C", str(PAPER_REPO), "rev-parse", "HEAD"], text=True
            ).strip()
        except Exception:
            pass
        pkg = json.loads((PAPER_REPO / "package.json").read_text(encoding="utf-8"))
        for rel in WEB_FILES:
            src = dist_src / rel
            dst = target_dir / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            hashes[rel] = sha256(dst)
        lic_src = PAPER_REPO / "LICENSE"
        if lic_src.exists():
            lic_dst = target_dir / "LICENSE"
            shutil.copy2(lic_src, lic_dst)
            hashes["LICENSE"] = sha256(lic_dst)
        manifest = {
            "package": pkg.get("name", "paper"),
            "version": pkg.get("version", "0.0.0"),
            "commit": commit,
            "files": hashes,
        }
        (target_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    else:
        if not IN_REPO_VENDOR.is_dir():
            raise FileNotFoundError(
                f"Vendored Paper snapshot not found at {IN_REPO_VENDOR}. Set PAPER_REPO to refresh."
            )
        src_manifest = json.loads((IN_REPO_VENDOR / "manifest.json").read_text(encoding="utf-8"))
        expected_hashes = src_manifest.get("files", {})
        for rel, exp_hash in expected_hashes.items():
            src = IN_REPO_VENDOR / rel
            if not src.exists():
                raise FileNotFoundError(f"Missing vendored Paper file: {src}")
            actual = sha256(src)
            if actual != exp_hash:
                raise RuntimeError(f"SHA-256 mismatch for {rel}: expected {exp_hash}, got {actual}")
            dst = target_dir / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            hashes[rel] = actual
        shutil.copy2(IN_REPO_VENDOR / "manifest.json", target_dir / "manifest.json")
        manifest = src_manifest
        commit = str(manifest.get("commit", "unknown"))

    wcag_checks = verify_theme_wcag()

    lt = RUBRIC_THEME["light"]
    dk = RUBRIC_THEME["dark"]
    theme_css = f"""/* App theme "1673-fr-en" (Archival Rubric Carmine) for Paper Design System.
   Unlayered so it overrides Paper's token layer. Load immediately after paper.css.
   Sets strictly the 6 app-theme tokens per mode; all 20 permitted pairs verified >= 4.5:1 WCAG 2.2 AA. */
:root {{
  --paper-accent: {lt['accent']};
  --paper-accent-ink: {lt['accent-ink']};
  --paper-accent-soft: {lt['accent-soft']};
  --paper-accent-line: {lt['accent-line']};
  --paper-accent-dim: {lt['accent-dim']};
  --paper-focus-ring: {lt['focus-ring']};
}}

:root[data-mode="dark"] {{
  --paper-accent: {dk['accent']};
  --paper-accent-ink: {dk['accent-ink']};
  --paper-accent-soft: {dk['accent-soft']};
  --paper-accent-line: {dk['accent-line']};
  --paper-accent-dim: {dk['accent-dim']};
  --paper-focus-ring: {dk['focus-ring']};
}}

@media (prefers-color-scheme: dark) {{
  :root:not([data-mode="light"]):not([data-mode="dark"]) {{
    --paper-accent: {dk['accent']};
    --paper-accent-ink: {dk['accent-ink']};
    --paper-accent-soft: {dk['accent-soft']};
    --paper-accent-line: {dk['accent-line']};
    --paper-accent-dim: {dk['accent-dim']};
    --paper-focus-ring: {dk['focus-ring']};
  }}
}}
"""
    theme_out.parent.mkdir(parents=True, exist_ok=True)
    theme_out.write_text(theme_css, encoding="utf-8")

    min_ratio = min(r["ratio"] for r in wcag_checks)
    return {
        "paper_version": manifest["version"],
        "paper_commit": commit[:7],
        "vendored_files": len(hashes),
        "theme_css": str(theme_out),
        "wcag_pairs_checked": len(wcag_checks),
        "wcag_min_ratio": min_ratio,
    }


if __name__ == "__main__":
    res = vendor_paper()
    print(json.dumps(res, indent=2))
