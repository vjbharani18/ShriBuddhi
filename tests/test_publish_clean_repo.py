"""publish_clean_repo.py: one commit, no parent, and an honest scan."""

import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))

import publish_clean_repo as publish  # noqa: E402


class Fixture(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = scratch.name
        self.src = os.path.join(self.root, "site")
        self.out = os.path.join(self.root, "clean")
        for rel, text in (
            ("index.html", "<h1>नमः</h1>"),
            ("js/app.js", "// reads BrahmaBuddhi through the gate\n"),
            ("data/ok.json", '{"sa":"धर्मः"}'),
            (".claude/settings.json", "{}"),
            (".cache/build.json", "{}"),
            (".idea/workspace.xml", "<workspace/>"),
            ("docs/HANDOFF.md", "internal"),
            ("tools/build.py", "print(1)"),
            ("CLAUDE.md", "instructions"),
            ("firebase/functions/index.js", "exports.sendOtp = 1;"),
            ("firebase/functions/workflows.json", '{"workflows":[]}'),
            ("firebase-hosting.json", '{"hosting":{"public":"."}}'),
            ("sitemap.xml", "<loc>https://tribhuvanachar.github.io/Buddhi/x.html</loc>"),
            ("js/entity-linker.test.js", "assert(1)"),
            ("js/test-parity.js", "assert(1)"),
            ("js/audio.js", "cdn.jsdelivr.net/gh/Tribhuvanachar/buddhi-audio-data@main/"),
        ):
            full = os.path.join(self.src, rel)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "w", encoding="utf-8") as handle:
                handle.write(text)


class WhatGetsPublished(Fixture):
    def test_tooling_and_process_directories_are_left_behind(self):
        published = {rel for _, rel in publish.walk(self.src)}
        self.assertIn("index.html", published)
        self.assertIn("data/ok.json", published)
        for excluded in (".claude/settings.json", ".cache/build.json", ".idea/workspace.xml", "docs/HANDOFF.md",
                         "tools/build.py", "CLAUDE.md"):
            self.assertNotIn(excluded, published, excluded)

    def test_the_server_side_is_not_content_and_does_not_ship(self):
        """firebase/ is the site's backend, not text anyone reads.

        workflows.json in particular is a plain-English catalogue of the
        corpus pipeline; it was the most revealing file in the public tree.
        firebase-hosting.json is deploy config whose ignore list names
        private-side directories. Both belong to the private repository, and
        deploy-firebase-hosting.yml copies the config in at deploy time.
        """
        published = {rel for _, rel in publish.walk(self.src)}
        for excluded in ("firebase/functions/index.js",
                         "firebase/functions/workflows.json",
                         "firebase-hosting.json",
                         "js/entity-linker.test.js", "js/test-parity.js"):
            self.assertNotIn(excluded, published, excluded)
        # ...but js/ itself still publishes, the site runs on it
        self.assertIn("js/app.js", published)

    def test_the_old_repository_name_is_caught_and_stops_the_build(self):
        """A release that still points at the old repository is simply wrong.

        It tells a reader where to go looking and sends real traffic to a URL
        that is about to stop existing. The first version of this scanner only
        looked for the PRIVATE side, so the repository's own former name walked
        past it while sitemap.xml carried 1,245 absolute URLs under it.
        """
        hits = publish.scan(self.src)
        stale = [h for h in hits if h[1] in publish.STALE_NAMES]
        self.assertTrue(any(h[0] == "sitemap.xml" for h in stale), stale)
        # and --scan says so in its exit code, so a script cannot miss it
        self.assertEqual(1, publish.main(["--source", self.src, "--scan"]))

    def test_a_longer_repository_name_is_not_a_false_positive(self):
        """buddhi-audio-data and buddhi-kosha-data are separate repositories.

        They serve audio and dictionary data over jsDelivr. Renaming them
        would break live URLs, so whether they keep the old name is the
        lead's call -- but a checker that flags them as the site repository
        would push someone into making that call by accident.
        """
        hits = publish.scan(self.src)
        self.assertFalse([h for h in hits if h[0] == "js/audio.js"], hits)

    def test_it_refuses_to_build_while_the_old_name_is_there(self):
        self.assertEqual(3, publish.main(
            ["--source", self.src, "--out", self.out,
             "--author", "A Person <a@example.com>", "--message", "Release"]))
        self.assertFalse(os.path.exists(self.out), "nothing should have been written")

    def test_the_scan_names_the_private_side_without_editing_it(self):
        hits = publish.scan(self.src)
        self.assertTrue(any(h[1] == "BrahmaBuddhi" for h in hits))
        # and the file is untouched
        self.assertIn("BrahmaBuddhi", open(os.path.join(self.src, "js/app.js")).read())


class PathScopedExclusionsDoNotMatchByBareName(Fixture):
    """EXCLUDE_RELATIVE_DIRS/FILES exist because EXCLUDE_DIRS's bare-name
    matching is wrong for some names: "kamadhenu" is both an internal
    audit project at the repo root and data/kamadhenu, a nested nested
    reference-audio dump that also needs excluding, while a same-named
    directory anywhere else must still publish -- the bug a bare-name
    exclude would have caused.
    """
    def setUp(self):
        super().setUp()
        for rel, text in (
            ("kamadhenu/README.md", "internal audit project"),
            ("data/kamadhenu/refs.json", '{"speaker":"internal"}'),
            ("vyakarana/kamadhenu/note.json", '{"sa":"unrelated, must still publish"}'),
            ("scans/book.pdf", "not really a pdf"),
            ("tests/test_x.py", "assert True"),
            ("data/ocr_staging/aitareya/draft_segmented.json", '{"work":"draft, not reviewed"}'),
            ("data/itihasa/bhagavad_gita/adhyaya_01/data.json", '{"sa":"published, must still publish"}'),
            ("search_index/backlinks/x.json", '{"n":1}'),
            ("search_index/postings/a.json", '{"big":"index"}'),
            ("search_index/manifest.json", '{"big":"manifest"}'),
            ("search_index/backlinks.json", '{"build":"intermediate"}'),
        ):
            full = os.path.join(self.src, rel)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            open(full, "w").write(text)

    def test_top_level_kamadhenu_does_not_publish(self):
        published = {rel for _, rel in publish.walk(self.src)}
        self.assertNotIn("kamadhenu/README.md", published)

    def test_nested_data_kamadhenu_does_not_publish(self):
        published = {rel for _, rel in publish.walk(self.src)}
        self.assertNotIn("data/kamadhenu/refs.json", published)

    def test_an_unrelated_directory_named_kamadhenu_still_publishes(self):
        published = {rel for _, rel in publish.walk(self.src)}
        self.assertIn("vyakarana/kamadhenu/note.json", published)

    def test_scans_and_tests_do_not_publish(self):
        published = {rel for _, rel in publish.walk(self.src)}
        self.assertNotIn("scans/book.pdf", published)
        self.assertNotIn("tests/test_x.py", published)

    def test_ocr_staging_does_not_publish(self):
        published = {rel for _, rel in publish.walk(self.src)}
        self.assertNotIn("data/ocr_staging/aitareya/draft_segmented.json", published)

    def test_other_data_still_publishes(self):
        published = {rel for _, rel in publish.walk(self.src)}
        self.assertIn("data/itihasa/bhagavad_gita/adhyaya_01/data.json", published)

    def test_search_index_backlinks_folder_publishes(self):
        published = {rel for _, rel in publish.walk(self.src)}
        self.assertIn("search_index/backlinks/x.json", published)

    def test_search_index_bulk_files_and_dirs_do_not_publish(self):
        published = {rel for _, rel in publish.walk(self.src)}
        self.assertNotIn("search_index/postings/a.json", published)
        self.assertNotIn("search_index/manifest.json", published)
        self.assertNotIn("search_index/backlinks.json", published)


class TheCommitHasNoParent(Fixture):
    def build(self):
        publish.stage(self.src, self.out)
        return publish.commit(self.out, "A Person <a@example.com>", "Release")

    def test_exactly_one_commit_and_it_has_no_parent(self):
        sha = self.build()
        log = subprocess.run(["git", "log", "--format=%H %P"], cwd=self.out,
                             capture_output=True, text=True).stdout.strip().split("\n")
        self.assertEqual(len(log), 1)
        self.assertEqual(log[0].split(), [sha])      # a SHA and no parent after it

    def test_the_author_is_the_one_we_asked_for(self):
        self.build()
        who = subprocess.run(["git", "log", "-1", "--format=%an <%ae>"], cwd=self.out,
                             capture_output=True, text=True).stdout.strip()
        self.assertEqual(who, "A Person <a@example.com>")

    def test_the_published_tree_carries_no_git_directory_from_the_source(self):
        publish.stage(self.src, self.out)
        self.assertFalse(os.path.exists(os.path.join(self.out, ".git")))

    def test_staging_twice_does_not_accumulate(self):
        publish.stage(self.src, self.out)
        open(os.path.join(self.out, "stray.txt"), "w").write("left over")
        publish.stage(self.src, self.out)
        self.assertFalse(os.path.exists(os.path.join(self.out, "stray.txt")))


class TheRootConfigAndContentMirrorsPublishAsCommitted(Fixture):
    """config/<name> and content/<name> are the fallback js/core.js's
    dgeFetchPublicJson reaches for when admin/config/<name> 404s, which it
    always does on a clean publish (admin/ is excluded). A prior version of
    stage() overwrote them with admin/'s copy on every build, reasoning that
    admin/ is what curators actually edit. That is true for some of these
    files, but config/menu.json's root copy deliberately differs from
    admin/config/menu.json (a reduced public nav vs. the admin tools
    popup's own item list) and config/library-overrides.json's root copy is
    the reviewed, approved-to-publish shelf state, while admin/'s can be
    wider -- the lead's own in-progress testing, which admins bypass
    entirely in the workshop. Both went out wrong on a real build before
    this was caught. stage() must leave the root copy exactly as committed.
    """
    def setUp(self):
        super().setUp()
        root = os.path.join(self.src, "config", "library-overrides.json")
        os.makedirs(os.path.dirname(root), exist_ok=True)
        open(root, "w").write('{"shelf":{"enabled":true,"allow":["approved/only"]}}')
        # admin/'s copy is wider -- in-progress, not yet approved to publish.
        wider = os.path.join(self.src, "admin", "config", "library-overrides.json")
        os.makedirs(os.path.dirname(wider), exist_ok=True)
        open(wider, "w").write('{"shelf":{"enabled":true,"allow":["approved/only","not_yet_approved"]}}')

    def test_the_committed_root_copy_publishes_untouched(self):
        publish.stage(self.src, self.out)
        shipped = open(os.path.join(self.out, "config", "library-overrides.json")).read()
        self.assertIn("approved/only", shipped)
        self.assertNotIn("not_yet_approved", shipped)

    def test_admin_itself_still_does_not_publish(self):
        publish.stage(self.src, self.out)
        self.assertFalse(os.path.exists(os.path.join(self.out, "admin")))


if __name__ == "__main__":
    unittest.main()
