#!/usr/bin/env python3
"""Describe the committed corpus, generator and options for a search build."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys


BUILD_INPUTS = (
    "data", "search_toolkit_pkg", "admin/config/opaque_ids.json",
    "tools/build_search_index.py", "tools/publish_clean_repo.py",
    "tools/opaque_ids.py", "tools/unpublished_trees.py", "tools/shard_backlinks.py",
)


def identity(root, commentaries=False):
    def git(*args):
        return subprocess.check_output(["git", "-C", str(root), *args], text=True).strip()

    inputs = {
        "format": 1,
        "objects": {path: git("rev-parse", "HEAD:" + path) for path in BUILD_INPUTS},
        "options": {"commentaries": bool(commentaries)},
        "python": f"{sys.version_info.major}.{sys.version_info.minor}",
    }
    encoded = json.dumps(inputs, sort_keys=True, separators=(",", ":")).encode()
    return {"build_id": hashlib.sha256(encoded).hexdigest(),
            "data_sha": git("log", "-1", "--format=%H", "--", "data"),
            "inputs": inputs}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument("--commentaries", action="store_true")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    args.out.write_text(json.dumps(identity(args.root, args.commentaries), indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
