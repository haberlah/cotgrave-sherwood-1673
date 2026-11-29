#!/usr/bin/env python3
"""
Stage 1: Deterministic OpenCV 3-Column + 1:1 Overlapping Tile Slicer + Apple Vision Line Anchors
for Randle Cotgrave & Robert Sherwood's 1673 French & English Dictionary (800 PPI JP2 scans).
"""

from __future__ import annotations

import argparse
import json
import math
import os
import subprocess
import sys
import time
import zipfile
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parent.parent
VISION_BIN = PROJECT_ROOT / "bin" / "vision_lines"
DEFAULT_DATA_DIR = Path(os.environ.get("COTGRAVE_ARCHIVE_DIR", str(PROJECT_ROOT / "raw_archive")))
ITEM_ID = "bim_early-english-books-1641-1700_a-french-and-english-dic_cotgrave-randle_1673"

TILE_WIDTH_PX = 1200
STRIP_WIDTH_PX = 1800
OVERVIEW_WIDTH_PX = 1200
JPEG_QUALITY = 92
COL_CUSHION_PX = 28

# Overlapping vertical bands per column (fractions of column body height)
VERTICAL_BANDS = [
    ("top", 0.00, 0.38),
    ("mid", 0.31, 0.69),
    ("bot", 0.62, 1.00),
]


def load_rotations(rotations_path: Path) -> Dict[str, Optional[float]]:
    if not rotations_path.exists():
        return {}
    with open(rotations_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    return data.get("pages", {})


def load_jp2_grayscale(leaf_num: int, samples_dir: Optional[Path] = None, zip_path: Optional[Path] = None) -> Tuple[np.ndarray, str]:
    fname = f"{ITEM_ID}_{leaf_num:04d}.jp2"
    if samples_dir is not None:
        cand = samples_dir / fname
        if cand.exists():
            img = cv2.imread(str(cand), cv2.IMREAD_GRAYSCALE)
            if img is not None:
                return img, fname
    if zip_path is not None and zip_path.exists():
        member = f"{ITEM_ID}_jp2/{fname}"
        with zipfile.ZipFile(zip_path, "r") as zf:
            buf = zf.read(member)
        arr = np.frombuffer(buf, dtype=np.uint8)
        img = cv2.imdecode(arr, cv2.IMREAD_GRAYSCALE)
        if img is not None:
            return img, fname
    raise FileNotFoundError(f"Could not locate {fname} in {samples_dir} or {zip_path}")


def rotate_image(img: np.ndarray, angle_deg: float, border_val: int = 235) -> np.ndarray:
    if abs(angle_deg) < 0.03:
        return img
    h, w = img.shape[:2]
    center = (w * 0.5, h * 0.5)
    mat = cv2.getRotationMatrix2D(center, angle_deg, 1.0)
    return cv2.warpAffine(
        img,
        mat,
        (w, h),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=border_val,
    )


def estimate_best_deskew_angle(small_gray: np.ndarray, ia_rot: Optional[float]) -> float:
    """
    Find the fine deskew angle (degrees for cv2.getRotationMatrix2D, positive = CCW)
    that maximizes horizontal & vertical rule sharpness on a 4x downscaled image.
    """
    sh, sw = small_gray.shape
    # Binary ink via local-ish fixed threshold (scans have bright paper ~225 and dark ink <150)
    _, bw = cv2.threshold(small_gray, 160, 255, cv2.THRESH_BINARY_INV)
    # Mask out black microfilm borders on outer 3%
    mask = np.zeros_like(bw)
    mask[int(sh * 0.04) : int(sh * 0.96), int(sw * 0.04) : int(sw * 0.96)] = 255
    bw = cv2.bitwise_and(bw, mask)

    def score_angle(ang: float) -> float:
        rot = rotate_image(bw, ang, border_val=0)
        # Focus on horizontal lines in middle x and vertical lines in middle y
        v_band = rot[int(sh * 0.12) : int(sh * 0.88), :].astype(np.float32) / 255.0
        h_band = rot[:, int(sw * 0.10) : int(sw * 0.90)].astype(np.float32) / 255.0
        v_proj = v_band.mean(axis=0)
        h_proj = h_band.mean(axis=1)
        # Sum of top-k squared projection values rewards razor-sharp rules
        v_score = float(np.sum(np.sort(v_proj)[-12:] ** 2))
        h_score = float(np.sum(np.sort(h_proj)[-20:] ** 2))
        return v_score * 2.0 + h_score

    # Coarse grid around 0 and +/- ia_rot
    candidates = set(np.round(np.arange(-1.6, 1.65, 0.2), 2).tolist())
    if ia_rot is not None:
        for sign in (-1.0, 1.0):
            base = round(sign * ia_rot, 2)
            for delta in (-0.3, -0.15, 0.0, 0.15, 0.3):
                candidates.add(round(base + delta, 2))

    best_ang = 0.0
    best_sc = -1.0
    for ang in sorted(candidates):
        sc = score_angle(ang)
        if sc > best_sc:
            best_sc = sc
            best_ang = ang

    # Fine search +/- 0.25 deg in 0.04 deg increments
    fine_best = best_ang
    for delta in np.arange(-0.24, 0.25, 0.04):
        ang = round(best_ang + float(delta), 3)
        sc = score_angle(ang)
        if sc > best_sc:
            best_sc = sc
            fine_best = ang

    return float(fine_best)


def find_peak_in_range(profile: np.ndarray, lo: int, hi: int) -> Tuple[int, float]:
    lo = max(0, min(len(profile) - 1, lo))
    hi = max(lo + 1, min(len(profile), hi))
    seg = profile[lo:hi]
    idx = int(np.argmax(seg))
    return lo + idx, float(seg[idx])


def detect_paper_bounds(small_gray: np.ndarray) -> Tuple[int, int, int, int]:
    """
    Locate the bright paper interior inside the dark microfilm surround on a 4x downscaled scan.
    Returns (px0, py0, px1, py1) inset slightly from the paper edge to avoid border shadows.
    """
    sh, sw = small_gray.shape
    # A row/col belongs to paper if its 75th-percentile brightness is > 140 (paper is ~225, microfilm border < 40)
    row_p75 = np.percentile(small_gray, 75, axis=1)
    col_p75 = np.percentile(small_gray, 75, axis=0)
    paper_rows = np.where(row_p75 > 140)[0]
    paper_cols = np.where(col_p75 > 140)[0]

    if len(paper_rows) > sh * 0.5:
        py0 = int(paper_rows[0]) + int(sh * 0.015)
        py1 = int(paper_rows[-1]) - int(sh * 0.015)
    else:
        py0, py1 = int(sh * 0.03), int(sh * 0.97)

    if len(paper_cols) > sw * 0.5:
        px0 = int(paper_cols[0]) + int(sw * 0.015)
        px1 = int(paper_cols[-1]) - int(sw * 0.015)
    else:
        px0, px1 = int(sw * 0.03), int(sw * 0.97)

    return max(0, px0), max(0, py0), min(sw, px1), min(sh, py1)


def detect_layout(deskewed_gray: np.ndarray) -> Dict[str, Any]:
    """
    Detect outer double-ruled frame and 2 interior vertical column dividers on deskewed 800-PPI page.
    Returns pixel coordinates in full-resolution image space.
    """
    H, W = deskewed_gray.shape
    scale = 4
    small = cv2.resize(deskewed_gray, (W // scale, H // scale), interpolation=cv2.INTER_AREA)
    sh, sw = small.shape
    px0, py0, px1, py1 = detect_paper_bounds(small)

    # Adaptive + fixed hybrid to handle uneven microfilm illumination
    blur = cv2.GaussianBlur(small, (3, 3), 0)
    bw = cv2.adaptiveThreshold(
        blur, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 31, 12
    )
    _, bw_fixed = cv2.threshold(small, 175, 255, cv2.THRESH_BINARY_INV)
    bw = cv2.bitwise_or(bw, bw_fixed)

    # Strictly mask out black microfilm border & dark paper edge shadow
    paper_mask = np.zeros_like(bw)
    paper_mask[py0:py1, px0:px1] = 255
    bw = cv2.bitwise_and(bw, paper_mask)

    # 1. Vertical rules: morphological opening with tall vertical kernel (60 px @ 4x = 240 px full-res)
    v_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(40, int(sh * 0.022))))
    v_lines = cv2.morphologyEx(bw, cv2.MORPH_OPEN, v_kernel)
    v_lines_d = cv2.dilate(v_lines, np.ones((1, 3), np.uint8), iterations=1)
    v_band = (v_lines_d[int(sh * 0.14) : int(sh * 0.86), :] > 0).astype(np.float32)
    v_proj = v_band.mean(axis=0)

    raw_v_band = (bw[int(sh * 0.14) : int(sh * 0.86), :] > 0).astype(np.float32)
    raw_v_proj = raw_v_band.mean(axis=0)

    # Anchor on the 2 interior column dividers first (immune to outer paper edges!)
    x_div1_s, s_div1 = find_peak_in_range(v_proj, int(sw * 0.28), int(sw * 0.42))
    x_div2_s, s_div2 = find_peak_in_range(v_proj, int(sw * 0.54), int(sw * 0.69))
    col_w_s = x_div2_s - x_div1_s

    # Search outer left & right rules symmetrically around the interior column width
    if int(sw * 0.20) <= col_w_s <= int(sw * 0.34):
        left_lo = max(px0 + 4, int(x_div1_s - col_w_s * 1.15))
        left_hi = max(left_lo + 10, int(x_div1_s - col_w_s * 0.85))
        right_lo = min(px1 - 14, int(x_div2_s + col_w_s * 0.85))
        right_hi = min(px1 - 4, int(x_div2_s + col_w_s * 1.15))
    else:
        left_lo, left_hi = max(px0 + 4, int(sw * 0.04)), int(sw * 0.16)
        right_lo, right_hi = int(sw * 0.80), min(px1 - 4, int(sw * 0.95))

    x_left_s, s_left = find_peak_in_range(v_proj, left_lo, left_hi)
    x_right_s, s_right = find_peak_in_range(v_proj, right_lo, right_hi)

    if s_left < 0.08:
        x_left_s, _ = find_peak_in_range(raw_v_proj, left_lo, left_hi)
    if s_right < 0.08:
        x_right_s, _ = find_peak_in_range(raw_v_proj, right_lo, right_hi)

    x_left = x_left_s * scale
    x_div1 = x_div1_s * scale
    x_div2 = x_div2_s * scale
    x_right = x_right_s * scale

    w1 = x_div1 - x_left
    w2 = x_div2 - x_div1
    w3 = x_right - x_div2
    widths = [w1, w2, w3]
    valid_widths = all(0.20 * W <= wi <= 0.34 * W for wi in widths)
    balanced_widths = (max(widths) / max(1, min(widths))) < 1.25
    strong_dividers = (s_div1 >= 0.10 and s_div2 >= 0.10)

    is_three_col = bool(valid_widths and balanced_widths and strong_dividers)

    # 2. Horizontal rules strictly inside paper interior and frame x-span
    h_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (max(45, int(sw * 0.045)), 1))
    h_lines = cv2.morphologyEx(bw, cv2.MORPH_OPEN, h_kernel)
    h_lines_d = cv2.dilate(h_lines, np.ones((3, 1), np.uint8), iterations=1)
    hx1 = x_left_s if is_three_col else max(px0 + 10, int(sw * 0.10))
    hx2 = x_right_s if is_three_col else min(px1 - 10, int(sw * 0.90))
    h_band = (h_lines_d[:, hx1:hx2] > 0).astype(np.float32)
    h_proj = h_band.mean(axis=1)

    top_lo = max(py0 + 12, int(sh * 0.055))
    top_hi = int(sh * 0.145)
    # Two horizontal rules sit in [top_lo, top_hi]: the top outer frame rule and the header divider (~220-290 px below).
    # Pick the UPPERMOST strong horizontal rule as y_frame_top, never the lower header divider!
    top_seg = h_proj[top_lo:top_hi]
    max_top = float(top_seg.max()) if len(top_seg) else 0.0
    if max_top >= 0.15:
        thresh = max(0.18, max_top * 0.45)
        above = np.where(top_seg >= thresh)[0]
        # Take the first contiguous run above thresh and pick its peak
        run_end = 0
        while run_end + 1 < len(above) and above[run_end + 1] - above[run_end] <= 6:
            run_end += 1
        first_run = above[: run_end + 1]
        best_rel = first_run[int(np.argmax(top_seg[first_run]))]
        y_top_s = top_lo + int(best_rel)
        s_top = float(h_proj[y_top_s])
    else:
        y_top_s, s_top = find_peak_in_range(h_proj, top_lo, top_hi)

    # Header divider sits ~200-340 px (50-85 px @ 4x) below top outer rule
    y_hdr_s, s_hdr = find_peak_in_range(h_proj, y_top_s + int(sh * 0.015), y_top_s + int(sh * 0.042))
    bot_lo = int(sh * 0.82)
    bot_hi = min(py1 - 12, int(sh * 0.94))
    y_bot_s, s_bot = find_peak_in_range(h_proj, bot_lo, bot_hi)

    y_frame_top = y_top_s * scale if s_top >= 0.12 else int(H * 0.090)
    y_header_bot = y_hdr_s * scale if s_hdr >= 0.12 else y_frame_top + int(H * 0.025)
    y_frame_bot = y_bot_s * scale if s_bot >= 0.10 else int(H * 0.90)

    raw_h_proj = (bw[:, hx1:hx2] > 0).astype(np.float32).mean(axis=1)
    if s_bot < 0.10:
        nz = np.where(raw_h_proj[int(sh * 0.20) : min(py1 - 10, int(sh * 0.93))] > 0.05)[0]
        if len(nz) > 0:
            y_frame_bot = (int(sh * 0.20) + int(nz[-1])) * scale + 20

    if is_three_col:
        mid_w = int(round(w2))
        if s_left < 0.08 and abs(w1 - mid_w) > 120:
            x_left = max(0, x_div1 - mid_w)
        if s_right < 0.08 and abs(w3 - mid_w) > 120:
            x_right = min(W, x_div2 + mid_w)

    return {
        "layout_type": "three_column_dictionary" if is_three_col else "non_3col",
        "width": W,
        "height": H,
        "paper_bounds_px": {"x0": px0 * scale, "y0": py0 * scale, "x1": px1 * scale, "y1": py1 * scale},
        "frame": {
            "x_left": int(x_left),
            "x_div1": int(x_div1),
            "x_div2": int(x_div2),
            "x_right": int(x_right),
            "y_frame_top": int(y_frame_top),
            "y_header_bot": int(y_header_bot),
            "y_frame_bot": int(y_frame_bot),
        },
        "rule_scores": {
            "left": round(s_left, 3),
            "div1": round(s_div1, 3),
            "div2": round(s_div2, 3),
            "right": round(s_right, 3),
            "top": round(s_top, 3),
            "header": round(s_hdr, 3),
            "bottom": round(s_bot, 3),
        },
        "column_widths": [int(x_div1 - x_left), int(x_div2 - x_div1), int(x_right - x_div2)],
    }


def save_resized_jpeg(crop: np.ndarray, out_path: Path, target_width: int, quality: int = JPEG_QUALITY) -> Tuple[int, int]:
    h, w = crop.shape[:2]
    if w > target_width:
        scale = target_width / float(w)
        new_h = max(1, int(round(h * scale)))
        resized = cv2.resize(crop, (target_width, new_h), interpolation=cv2.INTER_AREA)
    else:
        resized = crop
    cv2.imwrite(str(out_path), resized, [int(cv2.IMWRITE_JPEG_QUALITY), quality])
    return int(resized.shape[1]), int(resized.shape[0])


def run_apple_vision(image_paths: List[Path]) -> Dict[str, Any]:
    if not VISION_BIN.exists():
        raise FileNotFoundError(f"Compiled Apple Vision binary not found at {VISION_BIN}")
    cmd = [str(VISION_BIN)] + [str(p) for p in image_paths]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return json.loads(proc.stdout)


def deduplicate_column_lines(
    tile_specs: List[Dict[str, Any]],
    vision_results: Dict[str, Any],
) -> Dict[str, Any]:
    """
    Map Apple Vision line anchors from overlapping top/mid/bot tiles back into full-page
    y-coordinates and deduplicate lines appearing in the overlap zones.
    """
    mapped: List[Dict[str, Any]] = []
    for spec in tile_specs:
        fname = spec["filename"]
        vres = vision_results.get(fname, {})
        y0 = spec["crop_box"]["y0"]
        y1 = spec["crop_box"]["y1"]
        crop_h = max(1, y1 - y0)
        tile_h = max(1, vres.get("height", 1))
        for line in vres.get("lines", []):
            # Map tile y back to full-page pixels
            gy_top = y0 + (line["y_px_top"] / float(tile_h)) * crop_h
            gy_bot = y0 + (line["y_px_bot"] / float(tile_h)) * crop_h
            gy_mid = 0.5 * (gy_top + gy_bot)
            # Ignore tiny border artefacts (very narrow lines or outside main body)
            if (line["xmax"] - line["xmin"]) < 35 and len(line["text"].strip()) <= 2:
                continue
            mapped.append({
                "tile": spec["band"],
                "tile_line_index": line["line_index"],
                "page_y_top": round(gy_top, 1),
                "page_y_bot": round(gy_bot, 1),
                "page_y_mid": round(gy_mid, 1),
                "tile_bbox": [line["ymin"], line["xmin"], line["ymax"], line["xmax"]],
                "text": line["text"],
                "confidence": line["confidence"],
            })

    if not mapped:
        return {"dedup_line_count": 0, "lines": []}

    mapped.sort(key=lambda r: r["page_y_mid"])
    # Typical line pitch on 800 PPI Cotgrave is ~90-95 px; merge overlap duplicates within 42 px
    clusters: List[List[Dict[str, Any]]] = []
    for item in mapped:
        if clusters:
            prev_mid = float(np.mean([x["page_y_mid"] for x in clusters[-1]]))
            if abs(item["page_y_mid"] - prev_mid) <= 42.0:
                clusters[-1].append(item)
                continue
        clusters.append([item])

    deduped = []
    for idx, cl in enumerate(clusters, start=1):
        # Pick the observation with highest confidence (or longest text on tie)
        best = max(cl, key=lambda x: (x["confidence"], len(x["text"])))
        deduped.append({
            "col_line_index": idx,
            "page_y_top": round(min(x["page_y_top"] for x in cl), 1),
            "page_y_bot": round(max(x["page_y_bot"] for x in cl), 1),
            "tiles": sorted(set(x["tile"] for x in cl)),
            "anchor_text": best["text"],
            "confidence": best["confidence"],
        })

    return {"dedup_line_count": len(deduped), "lines": deduped}


def draw_debug_overlay(deskewed_gray: np.ndarray, layout: Dict[str, Any], out_path: Path) -> None:
    H, W = deskewed_gray.shape
    scale = 4
    small = cv2.resize(deskewed_gray, (W // scale, H // scale), interpolation=cv2.INTER_AREA)
    vis = cv2.cvtColor(small, cv2.COLOR_GRAY2BGR)
    f = layout["frame"]
    # Draw detected rules in red
    for x in (f["x_left"], f["x_div1"], f["x_div2"], f["x_right"]):
        cv2.line(vis, (x // scale, 0), (x // scale, H // scale), (0, 0, 255), 2)
    for y in (f["y_frame_top"], f["y_header_bot"], f["y_frame_bot"]):
        cv2.line(vis, (0, y // scale), (W // scale, y // scale), (255, 0, 0), 2)
    # Draw cushioned column boxes in green
    if layout["layout_type"] == "three_column_dictionary":
        xs = [f["x_left"], f["x_div1"], f["x_div2"], f["x_right"]]
        for i in range(3):
            x0 = max(0, xs[i] - COL_CUSHION_PX) // scale
            x1 = min(W, xs[i + 1] + COL_CUSHION_PX) // scale
            y0 = max(0, f["y_header_bot"] - 16) // scale
            y1 = min(H, f["y_frame_bot"] + 16) // scale
            cv2.rectangle(vis, (x0, y0), (x1, y1), (0, 180, 0), 2)
    cv2.imwrite(str(out_path), vis, [int(cv2.IMWRITE_JPEG_QUALITY), 88])


def process_leaf(
    leaf_num: int,
    out_root: Path,
    rotations: Dict[str, Optional[float]],
    samples_dir: Optional[Path],
    zip_path: Optional[Path],
    run_vision: bool = True,
    save_debug: bool = False,
    skip_existing: bool = False,
) -> Dict[str, Any]:
    t0 = time.time()
    leaf_dir = out_root / f"leaf_{leaf_num:04d}"
    layout_file = leaf_dir / "layout.json"
    if skip_existing and layout_file.exists():
        d = json.loads(layout_file.read_text(encoding="utf-8"))
        return {
            "leaf_num": leaf_num,
            "layout_type": d.get("layout_type"),
            "deskew_deg": d.get("applied_deskew_deg"),
            "col_widths": d.get("column_widths"),
            "vision_line_counts": [c.get("vision_summary", {}).get("dedup_line_count", 0) for c in d.get("columns", [])],
            "elapsed_sec": 0.0,
            "cached": True,
        }
    leaf_dir.mkdir(parents=True, exist_ok=True)

    img, fname = load_jp2_grayscale(leaf_num, samples_dir=samples_dir, zip_path=zip_path)
    H, W = img.shape[:2]
    ia_rot = rotations.get(fname)

    # Estimate optimal fine deskew angle on 4x downscale
    small = cv2.resize(img, (W // 4, H // 4), interpolation=cv2.INTER_AREA)
    best_angle = estimate_best_deskew_angle(small, ia_rot)
    deskewed = rotate_image(img, best_angle, border_val=235)

    layout = detect_layout(deskewed)
    layout["leaf_num"] = leaf_num
    layout["source_file"] = fname
    layout["ia_rotation_deg"] = ia_rot
    layout["applied_deskew_deg"] = best_angle

    # Save overview
    overview_path = leaf_dir / "overview.jpg"
    ow, oh = save_resized_jpeg(deskewed, overview_path, OVERVIEW_WIDTH_PX, quality=88)
    layout["overview"] = {"filename": overview_path.name, "width": ow, "height": oh}

    if save_debug:
        draw_debug_overlay(deskewed, layout, leaf_dir / "debug_overlay.jpg")

    f = layout["frame"]
    tiles_for_vision: List[Path] = []
    columns_meta: List[Dict[str, Any]] = []

    if layout["layout_type"] == "three_column_dictionary":
        # Header & footer strips
        hx0 = max(0, f["x_left"] - 40)
        hx1 = min(W, f["x_right"] + 40)
        hy0 = max(0, f["y_frame_top"] - 60)
        hy1 = min(H, f["y_header_bot"] + 45)
        header_path = leaf_dir / "header_strip.jpg"
        hw, hh = save_resized_jpeg(deskewed[hy0:hy1, hx0:hx1], header_path, STRIP_WIDTH_PX)
        tiles_for_vision.append(header_path)

        fy0 = max(0, f["y_frame_bot"] - 220)
        fy1 = min(H, f["y_frame_bot"] + 300)
        footer_path = leaf_dir / "footer_strip.jpg"
        fw, fh = save_resized_jpeg(deskewed[fy0:fy1, hx0:hx1], footer_path, STRIP_WIDTH_PX)
        tiles_for_vision.append(footer_path)
        for stale in ("full_top.jpg", "full_mid.jpg", "full_bot.jpg"):
            sp = leaf_dir / stale
            if sp.exists():
                sp.unlink()

        layout["strips"] = {
            "header": {"filename": header_path.name, "width": hw, "height": hh, "crop_box": {"x0": hx0, "y0": hy0, "x1": hx1, "y1": hy1}},
            "footer": {"filename": footer_path.name, "width": fw, "height": fh, "crop_box": {"x0": hx0, "y0": fy0, "x1": hx1, "y1": fy1}},
        }

        xs = [f["x_left"], f["x_div1"], f["x_div2"], f["x_right"]]
        y_body_top = max(0, f["y_header_bot"] - 16)
        y_body_bot = min(H, f["y_frame_bot"] + 16)
        body_h = max(1, y_body_bot - y_body_top)

        for col_idx in range(1, 4):
            cx0 = max(0, xs[col_idx - 1] - COL_CUSHION_PX)
            cx1 = min(W, xs[col_idx] + COL_CUSHION_PX)
            col_tiles = []
            for band_name, frac0, frac1 in VERTICAL_BANDS:
                ty0 = int(round(y_body_top + frac0 * body_h))
                ty1 = int(round(y_body_top + frac1 * body_h))
                tile_path = leaf_dir / f"col{col_idx}_{band_name}.jpg"
                tw, th = save_resized_jpeg(deskewed[ty0:ty1, cx0:cx1], tile_path, TILE_WIDTH_PX)
                tiles_for_vision.append(tile_path)
                col_tiles.append({
                    "band": band_name,
                    "filename": tile_path.name,
                    "width": tw,
                    "height": th,
                    "crop_box": {"x0": cx0, "y0": ty0, "x1": cx1, "y1": ty1},
                })
            columns_meta.append({
                "col_index": col_idx,
                "x0": cx0,
                "x1": cx1,
                "y0": y_body_top,
                "y1": y_body_bot,
                "tiles": col_tiles,
            })
    else:
        # Non-3-column front/back matter: slice full width into 3 overlapping vertical bands
        cx0 = int(W * 0.04)
        cx1 = int(W * 0.96)
        y_body_top = int(H * 0.05)
        y_body_bot = int(H * 0.95)
        body_h = y_body_bot - y_body_top
        col_tiles = []
        for band_name, frac0, frac1 in VERTICAL_BANDS:
            ty0 = int(round(y_body_top + frac0 * body_h))
            ty1 = int(round(y_body_top + frac1 * body_h))
            tile_path = leaf_dir / f"full_{band_name}.jpg"
            tw, th = save_resized_jpeg(deskewed[ty0:ty1, cx0:cx1], tile_path, 1600)
            tiles_for_vision.append(tile_path)
            col_tiles.append({
                "band": band_name,
                "filename": tile_path.name,
                "width": tw,
                "height": th,
                "crop_box": {"x0": cx0, "y0": ty0, "x1": cx1, "y1": ty1},
            })
        columns_meta.append({
            "col_index": 1,
            "x0": cx0,
            "x1": cx1,
            "y0": y_body_top,
            "y1": y_body_bot,
            "tiles": col_tiles,
        })

    layout["columns"] = columns_meta

    # Run native Apple Vision on all generated tiles & strips
    if run_vision and tiles_for_vision:
        vision_raw = run_apple_vision(tiles_for_vision)
        with open(leaf_dir / "vision_tiles.json", "w", encoding="utf-8") as vf:
            json.dump(vision_raw, vf, indent=2, ensure_ascii=False)
        for col in layout["columns"]:
            col["vision_summary"] = deduplicate_column_lines(col["tiles"], vision_raw)
        if "strips" in layout:
            layout["strips"]["header"]["vision_lines"] = vision_raw.get("header_strip.jpg", {}).get("lines", [])
            layout["strips"]["footer"]["vision_lines"] = vision_raw.get("footer_strip.jpg", {}).get("lines", [])

    layout["elapsed_sec"] = round(time.time() - t0, 2)
    with open(leaf_dir / "layout.json", "w", encoding="utf-8") as lf:
        json.dump(layout, lf, indent=2, ensure_ascii=False)

    return {
        "leaf_num": leaf_num,
        "layout_type": layout["layout_type"],
        "deskew_deg": best_angle,
        "col_widths": layout["column_widths"],
        "vision_line_counts": [c.get("vision_summary", {}).get("dedup_line_count", 0) for c in layout["columns"]],
        "elapsed_sec": layout["elapsed_sec"],
    }


def parse_leaf_spec(spec: str) -> List[int]:
    leaves: List[int] = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            leaves.extend(range(int(a), int(b) + 1))
        else:
            leaves.append(int(part))
    return sorted(set(leaves))


def main() -> None:
    parser = argparse.ArgumentParser(description="Stage 1: Slice Cotgrave 1673 JP2 leaves into 1:1 tiles + Apple Vision anchors.")
    parser.add_argument("--leaves", required=True, help="Comma-separated leaf numbers or ranges, e.g. 154,612,746 or 0-814")
    parser.add_argument("--samples-dir", type=Path, default=PROJECT_ROOT / "samples")
    parser.add_argument("--zip-path", type=Path, default=DEFAULT_DATA_DIR / f"{ITEM_ID}_jp2.zip")
    parser.add_argument("--rotations", type=Path, default=DEFAULT_DATA_DIR / f"{ITEM_ID}_rotations.json")
    parser.add_argument("--out-dir", type=Path, default=PROJECT_ROOT / "work" / "tiles")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--no-vision", action="store_true")
    parser.add_argument("--debug", action="store_true")
    parser.add_argument("--skip-existing", action="store_true")
    args = parser.parse_args()

    leaves = parse_leaf_spec(args.leaves)
    rotations = load_rotations(args.rotations)
    args.out_dir.mkdir(parents=True, exist_ok=True)

    t_start = time.time()
    results = []
    if args.workers <= 1 or len(leaves) == 1:
        for leaf in leaves:
            res = process_leaf(
                leaf, args.out_dir, rotations, args.samples_dir, args.zip_path,
                run_vision=not args.no_vision, save_debug=args.debug, skip_existing=args.skip_existing,
            )
            results.append(res)
            print(json.dumps(res), flush=True)
    else:
        with ProcessPoolExecutor(max_workers=args.workers) as pool:
            futs = {
                pool.submit(
                    process_leaf, leaf, args.out_dir, rotations, args.samples_dir, args.zip_path,
                    not args.no_vision, args.debug, args.skip_existing,
                ): leaf
                for leaf in leaves
            }
            for fut in as_completed(futs):
                leaf = futs[fut]
                try:
                    res = fut.result()
                    results.append(res)
                    print(json.dumps(res), flush=True)
                except Exception as exc:
                    print(json.dumps({"leaf_num": leaf, "error": str(exc)}), file=sys.stderr, flush=True)

    results.sort(key=lambda r: r["leaf_num"])
    print(f"Processed {len(results)}/{len(leaves)} leaves in {time.time() - t_start:.1f}s")


if __name__ == "__main__":
    main()
