#!/usr/bin/env python3
"""Check search and reader-backlink file targets against a staged static site.

This is a file-target preflight, not a passage-identity or visibility check.
Pass the manifest actually selected by the staged reader, NOT an unrelated
locally rebuilt index. --manifest accepts a downloaded JSON file or HTTPS URL.
The reader's real legacy resolver runs in Node; no second alias table is kept.
No corpus, index, configuration, or remote state is modified.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from urllib.request import urlopen


def read_json(location):
    if str(location).startswith("https://"):
        with urlopen(str(location), timeout=30) as response:
            return json.load(response)
    return json.loads(Path(location).read_text(encoding="utf-8"))


def upgrade_slugs(core, slugs):
    source = Path(core).read_text(encoding="utf-8")
    table = re.search(r"const DGE_LEGACY_SLUGS = \{.*?\n\};", source, re.S)
    resolver = re.search(r"window\.dgeUpgradeLegacySlug\s*=\s*function[\s\S]*?\n\};", source)
    if not table or not resolver:
        raise ValueError("Cannot extract the reader legacy resolver; update this check")
    script = ("const fs = require('fs'); const window = {};\n" + table[0] + "\n" + resolver[0]
              + "\nconst slugs = JSON.parse(fs.readFileSync(0, 'utf8'));"
              + "process.stdout.write(JSON.stringify(slugs.map(window.dgeUpgradeLegacySlug))); ")
    run = subprocess.run(["node", "-e", script], input=json.dumps(slugs),
                         capture_output=True, text=True, encoding="utf-8", check=True)
    return dict(zip(slugs, json.loads(run.stdout)))


def audit(site, manifest, core=None):
    site = Path(site)
    if not (site / "data/library.json").is_file():
        raise ValueError("Site must contain data/library.json")
    granthas = manifest.get("granthas")
    if not isinstance(granthas, list) or not granthas:
        raise ValueError("Search manifest must contain a nonempty granthas array")
    targets = []
    for entry in granthas:
        slug = entry.get("slug")
        if not isinstance(slug, str) or not slug:
            raise ValueError("Search manifest contains an invalid slug")
        targets.append(("search", slug))

    backlink_root = site / "search_index/backlinks"
    index = read_json(backlink_root / "index.json")
    cited = index["cited"]
    missing_shards = []
    for slug in cited:
        # loadShard uses the unmodified index key for the shard filename.
        shard = backlink_root / (slug.replace("/", "__") + ".json")
        targets.append(("backlink_cited", slug))
        if not shard.is_file():
            missing_shards.append(shard.relative_to(site).as_posix())
            continue
        document = read_json(shard)
        for source in document["sources"]:
            if not isinstance(source, str) or not source:
                raise ValueError(f"Invalid backlink source in {shard}")
            targets.append(("backlink_source", source))

    slugs = sorted({slug for _, slug in targets})
    resolved = upgrade_slugs(core or site / "js/core.js", slugs)
    catalog = read_json(site / "data/library.json")
    paths = {}
    for entry in catalog["granthas"]:
        path = entry["path"].removeprefix("dge/")
        paths[path.removeprefix("data/").removesuffix("/data.json")] = path
    # Compare exact casing even on Windows: the published host is case-sensitive.
    files = {p.relative_to(site).as_posix() for p in (site / "data").rglob("*") if p.is_file()}
    missing, aliases = [], []
    for kind, slug in sorted(set(targets)):
        canonical = resolved[slug]
        path = paths.get(canonical, f"data/{canonical}/data.json")
        row = {"kind": kind, "slug": slug, "resolved": canonical, "file": path}
        if path not in files:
            missing.append(row)
        elif slug != canonical:
            aliases.append(row)
    return {"scope": "File targets only; passage anchors, shelf visibility and shard contents are not verified",
            "search_targets": len(granthas), "unique_targets": len(set(targets)),
            "resolved_aliases": aliases, "missing_targets": missing,
            "missing_backlink_shards": missing_shards}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--site", required=True, type=Path)
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--reader-core", type=Path, help="Compare a proposed resolver with an existing release")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args(argv)
    try:
        report = audit(args.site, read_json(args.manifest), args.reader_core)
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        print(f"Release target check could not run: {exc}", file=sys.stderr)
        return 2
    if args.report:
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{report['search_targets']} search targets; {len(report['resolved_aliases'])} alias resolutions; "
          f"{len(report['missing_targets'])} missing targets; "
          f"{len(report['missing_backlink_shards'])} missing backlink shards")
    for row in report['missing_targets'][:15]:
        print(f"  {row['kind']}: {row['slug']} -> {row['file']}")
    return int(bool(report['missing_targets'] or report['missing_backlink_shards']))


if __name__ == "__main__":
    raise SystemExit(main())
