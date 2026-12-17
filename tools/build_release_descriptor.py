#!/usr/bin/env python3
"""Write a deterministic inventory of a staged public release (no source paths)."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def inventory(root):
    # The aggregate binds both filenames and contents without publishing an
    # additional list of corpus paths. Ignore Git internals and this output.
    aggregate = hashlib.sha256()
    count = 0
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root).as_posix()
        if not path.is_file() or rel.startswith(".git/") or rel == "release.json":
            continue
        aggregate.update((rel + "\0" + digest(path) + "\n").encode())
        count += 1
    return {"sha256": aggregate.hexdigest(), "files": count}


def build(root):
    root = Path(root)
    config = (root / "js/config.js").read_text(encoding="utf-8")
    match = re.search(r"searchIndexBase\s*:\s*(['\"])(.*?)\1", config)
    if not match or not match[2]:
        raise ValueError("Cannot identify the staged reader's search index")
    important = ("data/library.json", "data/taxonomy.json", "config/library-overrides.json",
                 "js/core.js", "js/config.js", "js/dge-search.js")
    return {"format": 1, "content": inventory(root),
            "search": {"base": match[2],
                       "verification": "Index content and passage targets require the separate release-target audit"},
            "components": {name: digest(root / name) for name in important}}


def write_release(root):
    root = Path(root)
    targets = {"format": 1, "slugs": sorted(
        p.parent.relative_to(root / "data").as_posix()
        for p in (root / "data").rglob("data.json") if p.is_file())}
    (root / "data/search-targets.json").write_text(
        json.dumps(targets, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    descriptor = build(root)
    (root / "release.json").write_text(json.dumps(descriptor, indent=2) + "\n", encoding="utf-8")
    return descriptor


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--site", type=Path, required=True)
    args = parser.parse_args(argv)
    write_release(args.site)


if __name__ == "__main__":
    main()
