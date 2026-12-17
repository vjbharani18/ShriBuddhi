"""Release preflight regressions; stdlib unittest also runs without pytest."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("release_targets", ROOT / "tools/verify_release_targets.py")
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)


class ReleaseTargetsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.site = Path(self.tmp.name)
        self.slug = "Tattvavada/Itara/Bhagavata_Saroddhara/mula"
        self.old = self.slug.replace("Tattvavada", "DvaitaVedanta", 1)
        self.write("data/library.json", {"granthas": []})
        self.write("search_index/backlinks/index.json", {"cited": {}})
        self.write(f"data/{self.slug}/data.json", {"items": []})

    def write(self, name, doc):
        path = self.site / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(doc), encoding="utf-8")

    def audit(self, slug=None):
        return check.audit(self.site, {"granthas": [{"slug": slug or self.old}]}, ROOT / "js/core.js")

    def test_old_search_target_reaches_existing_file(self):
        report = self.audit()
        self.assertEqual(report['missing_targets'], [])
        self.assertEqual(report['resolved_aliases'][0]['resolved'], self.slug)

    def test_missing_and_wrong_case_destinations_fail(self):
        self.assertEqual(len(self.audit(self.old + '/missing')['missing_targets']), 1)
        self.assertEqual(len(self.audit(self.old.lower())['missing_targets']), 1)

    def test_backlink_missing_source_and_shard_are_reported(self):
        self.write('search_index/backlinks/index.json', {'cited': {self.slug: 1, 'absent': 1}})
        self.write('search_index/backlinks/' + self.slug.replace('/', '__') + '.json',
                   {'sources': ['lost/commentary'], 'units': {'1': [0]}})
        report = self.audit()
        self.assertEqual(report['missing_backlink_shards'], ['search_index/backlinks/absent.json'])
        self.assertTrue(any(r['kind'] == 'backlink_source' for r in report['missing_targets']))

    def test_alias_is_idempotent_and_does_not_match_similar_names(self):
        probes = [self.old, self.slug, 'DvaitaVedantaOther/mula']
        got = check.upgrade_slugs(ROOT / 'js/core.js', probes)
        self.assertEqual(list(got.values()), [self.slug, self.slug, probes[2]])

    def test_empty_manifest_fails_closed(self):
        with self.assertRaises(ValueError):
            check.audit(self.site, {'granthas': []})


if __name__ == '__main__':
    unittest.main()
