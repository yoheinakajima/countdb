#!/usr/bin/env python3
"""Checks the built atlas data (site/data) against its size budgets and prints what it measured.

    python scripts/check_site_budget.py [site/data]

Budgets (docs/SITE_DESIGN.md, "Atlas v4"): core.json at most 3 MB; everything the first view loads
at most 4 MB; all of site/data at most 250 MB in at most 480 files (the artifact holds at most 512); no file over 1.5 MB except the
map shape files. Exits 1 when one is exceeded.
"""

from __future__ import annotations

import sys
from pathlib import Path

MB = 1_000_000
CORE_MAX = 3 * MB
FIRST_VIEW_MAX = 4 * MB
TOTAL_MAX = 250 * MB
FILES_MAX = 480
FILE_MAX = 1_500_000
# What the front page fetches without being asked: the page itself, its libraries and font, the
# core, the world shapes, the index of finer shapes, the featured thing's parts (population) and,
# when idle, the search vectors. Yearly series, packs and provenance wait for a scroll or a click.
FIRST_VIEW = ("index.html", "app.js", "styles.css", "vendor/d3.min.js", "vendor/topojson-client.min.js",
              "vendor/fonts/hanken-grotesk-latin.woff2", "data/core.json", "data/geo.json", "data/geo/index.json",
              "data/parts/human.json", "data/search.json")


def measure(data_dir: Path) -> dict:
    files = {p.relative_to(data_dir).as_posix(): p.stat().st_size for p in data_dir.rglob("*") if p.is_file()}
    site = data_dir.parent
    first = {name: (site / name).stat().st_size for name in FIRST_VIEW if (site / name).exists()}
    shapes = {n for n in files if n == "geo.json" or n.startswith("geo/")}
    largest = max((n for n in files if n not in shapes), key=files.get)
    return {
        "core": files.get("core.json", 0),
        "first_view": sum(first.values()),
        "total": sum(files.values()),
        "files": len(files),
        "largest": (largest, files[largest]),
        "by_folder": {folder: sum(s for n, s in files.items() if n.split("/")[0] == folder) for folder in sorted({n.split("/")[0] for n in files})},
    }


def main() -> int:
    data_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent / "site" / "data"
    m = measure(data_dir)
    checks = [
        ("core.json", m["core"], CORE_MAX),
        ("first view", m["first_view"], FIRST_VIEW_MAX),
        ("all of site/data", m["total"], TOTAL_MAX),
        (f"largest file ({m['largest'][0]})", m["largest"][1], FILE_MAX),
    ]
    ok = True
    for label, value, limit in checks:
        good = value <= limit
        ok &= good
        print(f"{'ok  ' if good else 'OVER'} {label}: {value / MB:.2f} MB of {limit / MB:.1f} MB")
    good = m["files"] <= FILES_MAX
    ok &= good
    print(f"{'ok  ' if good else 'OVER'} files: {m['files']} of {FILES_MAX}")
    print("     " + ", ".join(f"{k} {v / MB:.1f} MB" for k, v in m["by_folder"].items()))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
