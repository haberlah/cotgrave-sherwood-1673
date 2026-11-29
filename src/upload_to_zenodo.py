#!/usr/bin/env python3
"""
Upload versioned release assets from `release/` to Zenodo using `.zenodo.json`
metadata and the Zenodo Deposit REST API (supports up to 50 GB per record free).

Usage:
  ZENODO_TOKEN="<your-token>" python3 src/upload_to_zenodo.py --version v1.0.0
  ZENODO_TOKEN="<your-token>" python3 src/upload_to_zenodo.py --version v1.0.0 --publish
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict

PROJECT_ROOT = Path(__file__).resolve().parent.parent
RELEASE_DIR = PROJECT_ROOT / "release"
ZENODO_META = PROJECT_ROOT / ".zenodo.json"


def api_json(method: str, url: str, token: str, payload: Dict[str, Any] | None = None) -> Dict[str, Any]:
    headers = {"Authorization": f"Bearer {token}"}
    data = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Zenodo API {method} {url} failed ({e.code}): {body}") from e


def upload_file_to_bucket(bucket_url: str, file_path: Path, token: str) -> Dict[str, Any]:
    url = f"{bucket_url}/{file_path.name}"
    size = file_path.stat().st_size
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/octet-stream",
        "Content-Length": str(size),
    }
    with open(file_path, "rb") as f:
        req = urllib.request.Request(url, data=f, headers=headers, method="PUT")
        try:
            with urllib.request.urlopen(req, timeout=3600) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"Zenodo bucket PUT {file_path.name} failed ({e.code}): {body}") from e


def main() -> None:
    parser = argparse.ArgumentParser(description="Upload release assets to Zenodo and mint a DOI.")
    parser.add_argument("--version", default="v1.0.0")
    parser.add_argument("--sandbox", action="store_true", help="Use sandbox.zenodo.org for dry-run testing")
    parser.add_argument("--publish", action="store_true", help="Publish immediately (permanent DOI); otherwise leave as draft")
    args = parser.parse_args()

    token = os.environ.get("ZENODO_TOKEN", "").strip()
    if not token:
        sys.exit("Error: set ZENODO_TOKEN (create at https://zenodo.org/account/settings/applications/tokens/new/ with deposit:write and deposit:actions).")

    base = "https://sandbox.zenodo.org/api" if args.sandbox else "https://zenodo.org/api"
    meta = json.loads(ZENODO_META.read_text(encoding="utf-8"))
    meta["version"] = args.version.lstrip("v")

    assets = sorted(p for p in RELEASE_DIR.iterdir() if p.is_file())
    if not assets:
        sys.exit(f"No release assets found in {RELEASE_DIR}. Run `make release` first.")

    # 1. Create empty deposition with reserved DOI
    dep = api_json("POST", f"{base}/deposit/depositions", token, {"metadata": meta})
    dep_id = dep["id"]
    bucket_url = dep["links"]["bucket"]
    print(f"Created Zenodo deposition {dep_id} (reserved DOI: {dep.get('metadata', {}).get('prereserve_doi', {}).get('doi')})", flush=True)

    # 2. Stream all release assets directly into the Zenodo bucket (supports up to 50 GB)
    uploaded = []
    for asset in assets:
        mb = asset.stat().st_size / (1024 * 1024)
        print(f"Uploading {asset.name} ({mb:.2f} MB)...", flush=True)
        res = upload_file_to_bucket(bucket_url, asset, token)
        uploaded.append({"name": asset.name, "size_mb": round(mb, 2), "checksum": res.get("checksum")})

    # 3. Publish if requested
    final_dep = dep
    if args.publish:
        print(f"Publishing Zenodo deposition {dep_id}...", flush=True)
        final_dep = api_json("POST", dep["links"]["publish"], token)

    print(json.dumps({
        "deposition_id": dep_id,
        "published": args.publish,
        "doi": final_dep.get("doi") or final_dep.get("metadata", {}).get("prereserve_doi", {}).get("doi"),
        "record_url": final_dep.get("links", {}).get("record_html") or final_dep.get("links", {}).get("html"),
        "uploaded_files": uploaded,
    }, indent=2))


if __name__ == "__main__":
    main()
