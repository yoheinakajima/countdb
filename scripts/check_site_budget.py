#!/usr/bin/env python3
"""Checks the built atlas data (site/data) against its size budgets and prints what it measured.

    python scripts/check_site_budget.py [site/data]

Budgets (docs/SITE_DESIGN.md, "Atlas v4" and "For agents"): core.json at most 3 MB; everything the
first view loads at most 4 MB; all of site/data at most 250 MB in at most 480 files; all of site/
(the page, its libraries and the agent kit beside index.html too) at most 512 files, the artifact's
limit; no file over 2 MB except the map shape files; the agent kit (data/tables/, llms.txt,
agent.json, ideas.json, recipes.md) at most 5 MB, ideas.json at most 300 KB.

These budgets keep the site fast and let it fit the private claude.ai preview. On the public site,
which contributions grow without anyone watching, they are warnings: exceeding one must not stop
the site from deploying. Only GitHub Pages' own limit stops a deploy (all of site/ at most 1 GB,
kept below that at 950 MB). Exits 1 when that hard limit is exceeded, or, with --strict, when any
budget is. Under GitHub Actions an exceeded budget is printed as a ::warning:: annotation.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

MB = 1_000_000
CORE_MAX = 3 * MB
FIRST_VIEW_MAX = 4 * MB
TOTAL_MAX = 250 * MB
FILES_MAX = 480
SITE_FILES_MAX = 512  # what a claude.ai artifact holds
FILE_MAX = 2_000_000
KIT_MAX = 5 * MB
IDEAS_MAX = 300_000
PAGES_MAX = 950 * MB  # GitHub Pages publishes at most 1 GB; the only limit that stops a deploy
# The agent kit's files beside index.html (countdb/agent_kit.py; recipes.md is written by hand).
KIT_ROOT = ("llms.txt", "agent.json", "ideas.json", "recipes.md")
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
    site_files = [p for p in site.rglob("*") if p.is_file() and not p.name.startswith(".")]
    kit = {name: (site / name).stat().st_size for name in KIT_ROOT if (site / name).exists()}
    kit.update({f"data/{n}": s for n, s in files.items() if n.startswith("tables/")})
    return {
        "core": files.get("core.json", 0),
        "first_view": sum(first.values()),
        "total": sum(files.values()),
        "files": len(files),
        "largest": (largest, files[largest]),
        "site_files": len(site_files),
        "site_bytes": sum(p.stat().st_size for p in site_files),
        "kit": kit,
        "by_folder": {folder: sum(s for n, s in files.items() if n.split("/")[0] == folder) for folder in sorted({n.split("/")[0] for n in files})},
    }


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    strict = "--strict" in sys.argv[1:]
    actions = os.environ.get("GITHUB_ACTIONS") == "true"
    data_dir = Path(args[0]) if args else Path(__file__).resolve().parent.parent / "site" / "data"
    m = measure(data_dir)
    checks = [
        ("core.json", m["core"], CORE_MAX, MB),
        ("first view", m["first_view"], FIRST_VIEW_MAX, MB),
        ("all of site/data", m["total"], TOTAL_MAX, MB),
        (f"largest file ({m['largest'][0]})", m["largest"][1], FILE_MAX, MB),
        ("agent kit (tables, llms.txt, agent.json, ideas.json, recipes.md)", sum(m["kit"].values()), KIT_MAX, MB),
        ("ideas.json", m["kit"].get("ideas.json", 0), IDEAS_MAX, MB),
        ("files in site/data", m["files"], FILES_MAX, 1),
        ("files in all of site/", m["site_files"], SITE_FILES_MAX, 1),
    ]
    over = 0
    for label, value, limit, unit in checks:
        good = value <= limit
        over += not good
        amount = f"{value / MB:.2f} MB of {limit / MB:.1f} MB" if unit == MB else f"{value} of {limit}"
        print(f"{'ok  ' if good else 'OVER'} {label}: {amount}")
        if not good and actions:
            print(f"::warning::Site budget exceeded: {label}: {amount} (docs/SITE_DESIGN.md). The site still deploys.")
    hard = m["site_bytes"] <= PAGES_MAX
    print(f"{'ok  ' if hard else 'OVER'} all of site/ for GitHub Pages: {m['site_bytes'] / MB:.2f} MB of {PAGES_MAX / MB:.0f} MB (hard limit)")
    print("     " + ", ".join(f"{k} {v / MB:.1f} MB" for k, v in m["by_folder"].items()))
    missing = [n for n in KIT_ROOT if n not in m["kit"]]
    print("     agent kit: " + ", ".join(f"{k} {v / 1000:.0f} KB" for k, v in sorted(m["kit"].items()))
          + (f"; missing {', '.join(missing)}" if missing else ""))
    if not hard:
        return 1
    if over and strict:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
