#!/usr/bin/env python3
"""Upload an image into goufa-media and return its jsDelivr URL.

Usage:
    python scripts/upload.py IMAGE --post SLUG [--name 01.jpg] [--date YYYY-MM]
                                   [--width 1600] [--no-resize] [--no-push]

Requires env GITHUB_TOKEN with contents:write on damisul/goufa-media.
Prints JSON: {"url": "...", "commit": "...", "path": "posts/..."}
"""
from __future__ import annotations

import argparse
import io
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

REPO_SLUG = "damisul/goufa-media"
REPO_DIR = Path(__file__).resolve().parent.parent
CDN = "https://cdn.jsdelivr.net/gh/" + REPO_SLUG


def sh(*args: str, check: bool = True) -> str:
    p = subprocess.run(args, cwd=REPO_DIR, capture_output=True, text=True)
    if check and p.returncode != 0:
        raise SystemExit(f"{' '.join(args)} failed: {p.stderr.strip()[:400]}")
    return p.stdout.strip()


def slugify(value: str) -> str:
    value = value.strip().lower()
    value = re.sub(r"[^a-z0-9]+", "-", value)
    return value.strip("-") or "post"


def prepare(src: Path, dst: Path, width: int, resize: bool) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if not resize:
        dst.write_bytes(src.read_bytes())
        return
    from PIL import Image

    im = Image.open(src)
    im = im.convert("RGB") if im.mode not in ("RGB", "L") else im
    if im.width > width:
        h = round(im.height * width / im.width)
        im = im.resize((width, h), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=88, optimize=True, progressive=True)
    dst.write_bytes(buf.getvalue())


def ensure_remote_token() -> None:
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if not token:
        raise SystemExit("GITHUB_TOKEN is empty")
    # credential helper only for this process: token never lands in .git/config
    helper = '!f() { echo "username=damisul"; echo "password=$GITHUB_TOKEN"; }; f'
    sh("git", "config", "--local", "credential.helper", helper)


def wait_for_cdn(url: str, attempts: int = 8, delay: float = 3.0) -> tuple[int, str]:
    code, ctype = 0, ""
    for _ in range(attempts):
        try:
            req = urllib.request.Request(url, method="GET", headers={"User-Agent": "goufa-media/1.0"})
            with urllib.request.urlopen(req, timeout=30) as r:
                code, ctype = r.status, r.headers.get("content-type", "")
            if code == 200:
                return code, ctype
        except Exception as exc:  # jsDelivr returns 404 until the commit is indexed
            code, ctype = 0, type(exc).__name__
        time.sleep(delay)
    return code, ctype


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("image")
    ap.add_argument("--post", required=True, help="post slug, e.g. ugntu-poetry")
    ap.add_argument("--name", default=None, help="file name inside folder, default 01.jpg")
    ap.add_argument("--date", default=None, help="YYYY-MM, default: now (UTC)")
    ap.add_argument("--width", type=int, default=1600)
    ap.add_argument("--no-resize", action="store_true")
    ap.add_argument("--no-push", action="store_true")
    args = ap.parse_args()

    src = Path(args.image).expanduser()
    if not src.is_file():
        raise SystemExit(f"no such file: {src}")

    now = datetime.now(timezone.utc)
    month = args.date or f"{now:%Y/%m}"
    name = args.name or ("01.jpg" if not args.no_resize else src.name)
    rel = Path("posts") / month / slugify(args.post) / name

    prepare(src, REPO_DIR / rel, args.width, not args.no_resize)

    sh("git", "add", str(rel))
    if not sh("git", "status", "--porcelain"):
        sha = sh("git", "rev-parse", "HEAD")
    else:
        sh("git", "-c", "user.name=goufa-bot", "-c", "user.email=bot@goufa.ru",
           "commit", "-m", f"media: {rel.as_posix()}", "--", str(rel))
        sha = sh("git", "rev-parse", "HEAD")
        if not args.no_push:
            ensure_remote_token()
            branch = sh("git", "rev-parse", "--abbrev-ref", "HEAD")
            sh("git", "push", "origin", branch)

    url = f"{CDN}@{sha}/{rel.as_posix()}"
    code, ctype = wait_for_cdn(url)
    print(json.dumps({
        "url": url,
        "commit": sha,
        "path": rel.as_posix(),
        "cdn_status": code,
        "cdn_type": ctype,
        "local_bytes": (REPO_DIR / rel).stat().st_size,
    }, ensure_ascii=False))
    return 0 if code == 200 else 1


if __name__ == "__main__":
    sys.exit(main())