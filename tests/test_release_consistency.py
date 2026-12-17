"""Release identity, staged availability and failure-safe pin updates."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import build_release_descriptor as release
import point_search_index as pin
import search_build_identity as search
import verify_no_private_provenance as provenance


class ReleaseIdentityTests(unittest.TestCase):
    def test_generator_corpus_and_option_changes_invalidate_identity(self):
        objects = {"data": "a", "tools/build_search_index.py": "b", "search_toolkit_pkg": "c"}
        def git(args, **kwargs):
            return objects[args[-1].removeprefix("HEAD:")] if args[3] == "rev-parse" else "data-commit"
        with patch.object(search.subprocess, "check_output", side_effect=git):
            original = search.identity(".")["build_id"]
            self.assertEqual(original, search.identity(".")["build_id"])
            self.assertNotEqual(original, search.identity(".", True)["build_id"])
            for name in objects:
                old = objects[name]
                objects[name] = old + "changed"
                self.assertNotEqual(original, search.identity(".")["build_id"])
                objects[name] = old

    def test_inventory_is_stable_and_tracks_corpus_and_sidecars(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("data/library.json", "data/taxonomy.json", "config/library-overrides.json",
                         "js/core.js", "js/dge-search.js", "data/book/data.json",
                         "search_index/backlinks/index.json"):
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("{}", encoding="utf-8")
            (root / "js/config.js").write_text("searchIndexBase: 'https://example.test/index',", encoding="utf-8")
            first = release.write_release(root)
            self.assertEqual(first, release.write_release(root))
            self.assertEqual(json.loads((root / "data/search-targets.json").read_text())["slugs"], ["book"])
            (root / "data/book/data.json").write_text('{"changed":true}', encoding="utf-8")
            self.assertNotEqual(first["content"], release.write_release(root)["content"])
            (root / "data/book/data.json").unlink()
            release.write_release(root)
            self.assertEqual(json.loads((root / "data/search-targets.json").read_text())["slugs"], [])

    def test_bad_pin_inputs_and_missing_assignments_do_not_write_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "js").mkdir()
            config = root / "js/config.js"
            config.write_text("searchIndexBase: 'old',", encoding="utf-8")
            (root / "js/global-search.js").write_text("// renamed assignment", encoding="utf-8")
            args = ["--root", tmp, "--base", "https://example.test/search_index/build",
                    "--prefix", "search_index/build", "--data-sha", "a"]
            with self.assertRaises(ValueError):
                pin.main(args)
            self.assertEqual(config.read_text(), "searchIndexBase: 'old',")
            self.assertFalse((root / pin.STATE).exists())
            with self.assertRaises(SystemExit):
                pin.main(["--root", tmp, "--base", "", "--prefix", "", "--data-sha", "a"])
            self.assertFalse((root / pin.STATE).exists())

    def test_successful_pin_records_build_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "js").mkdir()
            (root / "js/config.js").write_text("searchIndexBase: 'old',", encoding="utf-8")
            (root / "js/global-search.js").write_text("var CDN_INDEX = 'old';", encoding="utf-8")
            pin.main(["--root", tmp, "--base", "https://example.test/search_index/build",
                      "--prefix", "search_index/build", "--data-sha", "a", "--build-id", "b" * 64])
            self.assertEqual(json.loads((root / pin.STATE).read_text())["build_id"], "b" * 64)

    def test_strict_provenance_checks_sidecars_and_invalid_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sidecar = root / "data/_references/book.json"
            sidecar.parent.mkdir(parents=True)
            for content in ('{"oldKey":"internal-id"}', '{"note":"SETUTILA.IN"}', '{bad'):
                sidecar.write_text(content, encoding="utf-8")
                self.assertEqual(provenance.main(["--data", tmp, "--strict"]), 1)
            sidecar.write_text('{"text":"safe"}', encoding="utf-8")
            self.assertEqual(provenance.main(["--data", tmp, "--strict"]), 0)


if __name__ == "__main__":
    unittest.main()
