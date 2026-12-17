#!/usr/bin/env python3
"""
publish_clean_repo.py -- publish the site as a repository with no history.

A rename does not do this and neither does a fresh clone: both carry every
commit with them. This builds a tree from the content on disk and commits it
with NO PARENT, so the published repository contains exactly one commit and
there is nothing behind it to read.

It is meant to be run again for every release. Each run replaces that single
commit, so history never starts accumulating -- otherwise a month of releases
rebuilds the very thing this removes.

WHAT IT DOES NOT DO, and this matters before anyone relies on it: it cannot
un-publish what was already public. A repository that has been public may
already be held by Software Heritage (which archives public GitHub
repositories, history included), by the Wayback Machine, or by anyone who
cloned it. Deleting the old repository stops NEW readers; it does not reach
copies already made. Going forward-clean is achievable. Retroactive erasure
is not something any tool here can promise.

    python3 tools/publish_clean_repo.py --source ../buddhi --scan
    python3 tools/publish_clean_repo.py --source ../buddhi --out /tmp/jagat \
        --author "Name <email>" --message "Sarvamula digital library"
    ... then push it, which the script prints but never does itself.
"""
from __future__ import annotations

import argparse
import fnmatch
import os
import re
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from unpublished_trees import PRIVATE_TREES, UNDECIDED_TREES, is_unpublished
from opaque_ids import private_names

# Paths that describe HOW the site is made rather than what it contains.
# Nothing here is content; every one of them is tooling, configuration or a
# record of process.
# `firebase` is here on the same grounds as `tools`, and it is the one people argue
# about, so it is worth naming: it is the server side of the site -- phone login,
# donations, WhatsApp, the admin workflow dispatcher and workflows.json, which is a
# plain-English catalogue of how the corpus is made. None of it is text anyone reads.
# It lives in the private repository as of 16 Sep 2026 and deploys from there.
# `firebase-hosting.json` goes with it: deploy configuration, whose ignore list names
# private-side directories that do not exist publicly. deploy-firebase-hosting.yml
# copies it into the checkout at deploy time.
EXCLUDE_DIRS = (".git", ".github", ".claude", "docs", "admin", "tools", "firebase",
                "node_modules", ".pytest_cache", "__pycache__")

# Paths that must NOT be pruned by bare name anywhere in the tree (unlike
# EXCLUDE_DIRS) because the same name is also a real, published path
# elsewhere -- "kamadhenu" is both this internal audit/TTS project at the
# repo root AND data/kamadhenu (a reference-audio dump nested under actual
# corpus data). Matched against the exact repo-relative path, POSIX-style.
#
# Found 28-29 Sep 2026, the first time ShriBuddhi itself was scanned and
# built as a publish source rather than a hand-curated stripped-down
# checkout that never contained any of this to begin with: every prior
# build this session used that checkout, so none of this was ever
# exercised, and a straight `du` of the real source tree is what surfaced
# it. None of these are content -- an internal TTS/audio-dataset audit
# project (two directories: the project itself and its raw dataset), a
# raw scanned-PDF input directory whose own README incorrectly claims
# "nothing here is served" (it wasn't excluded), the pytest suite, a
# labelled prototype/experiment writeup, and Python import tooling.
EXCLUDE_RELATIVE_DIRS = ("scans", "kamadhenu_dataset", "kamadhenu", "tests",
                         "rag_prototype", "importers", "veda_toolkit",
                         "search_toolkit_pkg", "kosha_toolkit",
                         "data/kamadhenu",
                         # Draft, unreviewed segmented OCR -- every file under
                         # here says so itself ("NOT merged into the corpus --
                         # review in admin/ocr-review.html first"). Nothing
                         # reader-facing ever fetches it (admin/ocr-review.html
                         # is the only consumer, and admin/ already doesn't
                         # publish); it belongs only in the workshop where
                         # review happens. The lead's own direction, 29 Sep
                         # 2026, after finding it live in the published repo.
                         "data/ocr_staging",
                         # The full corpus search index (~2.7 GB) lives on
                         # the "search-dist" CDN branch (js/config.js's
                         # searchIndexBase), not main -- a clean build is
                         # meant to fit GitHub Pages' 1 GB limit, and this
                         # alone is nearly three times over it.
                         # search_index/backlinks/ is the one part that
                         # does stay on main (0.1 MB, js/backlinks.js reads
                         # it directly); everything else here is the bulk
                         # index or a build intermediate superseded by it.
                         "search_index/postings", "search_index/units",
                         "search_index/vocab", "search_index/words")
EXCLUDE_RELATIVE_FILES = ("search_index/manifest.json", "search_index/backlinks.json")

EXCLUDE_FILES = ("CLAUDE.md", "PENDING.md", "HANDOFF.md", ".gitattributes",
                 "firebase-hosting.json",
                 # Internal engineering records, not reader content -- a repo
                 # migration log, an internal audit of the Kamadhenu tooling,
                 # and a machine-brief for feeding Gemini. Found only when
                 # ShriBuddhi itself was first scanned directly as a publish
                 # source (28 Sep 2026): each names the old repository by its
                 # former name, which a reword would have to preserve to stay
                 # accurate as a historical record, so exclusion is the right
                 # fix, not a rewrite.
                 "BRANCH_MIGRATION.md", "KAMADHENU_AUDIT.md", "GEMINI_CHANDAS_TASK.md",
                 # convert/'s own developer README, naming BrahmaBuddhi as
                 # where the tool used to live -- history for whoever
                 # maintains convert/, not for a reader of it.
                 "WHY_IT_IS_HERE.md")

# In-browser test harnesses that live beside the code they test. No page loads
# any of them -- they reference each other and nothing else does -- so they are
# tooling that happens to sit in js/ rather than in tools/. A few comments in
# js/ will name files that are no longer beside them; comments, not code.
# private-names.js holds the shelf names that exist only in ShriBuddhi. Its
# readers all treat "not loaded" as "no private names", which is the right
# answer publicly: those trees have no public path, so nothing out there can
# need to label or lint one.
EXCLUDE_GLOBS = ("*.test.js", "test-*.js", "private-names.js")

# Words that name the private side of the project. A hit is not automatically
# a leak -- parabuddhi matches a line of the Narada Purana, and bhumandala is
# an ordinary Sanskrit word -- so this reports and never edits.
PRIVATE_NAMES = ("ShriBuddhi", "BrahmaBuddhi", "ParaBuddhi",
                 "Tribhuvanachar/bhumandala", "ocr-staging", "gemini-enrich")
TOOLING_NAMES = ("anthropic.com", "Claude Code", "claude-code")

# Names of the repository and host the site USED to live at. Unlike the two
# tuples above these need no judgement: a published release that still points
# at the old repository both tells a reader where to go looking and sends real
# traffic to a URL that will stop existing. They are reported separately and
# loudly for exactly that reason.
#
# 16 Sep 2026: added after a scan reported the tree clean while sitemap.xml
# carried 1,245 absolute URLs under the old name. The scanner only ever looked
# for the PRIVATE side, so the repository's own former name walked straight
# past it -- the commit that swept the old name out of 75 files had left the
# generated files behind, and nothing was watching for the regression.
STALE_NAMES = ("tribhuvanachar.github.io", "Tribhuvanachar/buddhi",
               "Tribhuvanachar/bhumandala", "JagatTest", "/Buddhi/")

TEXT_SUFFIXES = (".js", ".html", ".json", ".css", ".md", ".txt", ".xml", ".yml", ".yaml")


def walk(source: str):
    """Every file that would be published, relative to the source root."""
    for root, dirs, files in os.walk(source):
        dirs[:] = [d for d in dirs if d not in EXCLUDE_DIRS]
        # Prune the trees that never publish. Pruned here rather than filtered
        # per-file so os.walk does not descend 393 directories to throw them
        # all away, and pruned by RELATIVE PATH because EXCLUDE_DIRS matches a
        # basename anywhere in the tree -- which would be wrong for these.
        dirs[:] = [d for d in dirs
                   if not is_unpublished(os.path.relpath(os.path.join(root, d), source))]
        dirs[:] = [d for d in dirs
                   if os.path.relpath(os.path.join(root, d), source).replace(os.sep, "/")
                   not in EXCLUDE_RELATIVE_DIRS]
        for name in files:
            if name in EXCLUDE_FILES:
                continue
            if any(fnmatch.fnmatch(name, g) for g in EXCLUDE_GLOBS):
                continue
            full = os.path.join(root, name)
            rel = os.path.relpath(full, source).replace(os.sep, "/")
            if rel in EXCLUDE_RELATIVE_FILES:
                continue
            yield full, rel


def scan(source: str) -> list[tuple[str, str, str]]:
    """[(relative path, term, the line it sits on)] for a person to judge."""
    hits = []
    for full, rel in walk(source):
        if not rel.endswith(TEXT_SUFFIXES):
            continue
        try:
            text = open(full, encoding="utf-8", errors="replace").read()
        except OSError:
            continue
        for term in PRIVATE_NAMES + TOOLING_NAMES + STALE_NAMES:
            # A stale name must not match a LONGER repository name that merely
            # starts with it. Tribhuvanachar/buddhi-audio-data and
            # .../buddhi-kosha-data are separate repositories serving audio and
            # dictionary data over jsDelivr; they are not the site repository and
            # renaming them would break live URLs. Whether they keep the old name
            # is the lead's decision, not this checker's.
            pattern = re.escape(term) + (r"(?!-)" if term in STALE_NAMES else "")
            for match in re.finditer(pattern, text, re.I):
                line_start = text.rfind("\n", 0, match.start()) + 1
                line_end = text.find("\n", match.end())
                line = text[line_start:line_end if line_end > 0 else len(text)]
                hits.append((rel, term, line.strip()[:110]))
                break              # one example per term per file is enough
    return hits


def dangling_private_refs(source: str) -> list[tuple[str, str, str]]:
    """Published files that still NAME a tree which no longer publishes.

    Excluding the files is only half the job. library.json, sitemap.xml, the
    layer manifest and the search index are all generated by walking data/,
    and if a generator has not been taught the exclusion it goes on emitting
    entries for works whose files stopped shipping. The result is strictly
    worse than publishing them: a reader gets a dead link, and the dead link
    still spells out which website the text came from. That is the exact leak
    the exclusion exists to prevent, so this refuses the build rather than
    reporting and moving on.

    Matched on the directory's own name, because that is the part that names
    the source and the part a URL carries.
    """
    names = private_names(PRIVATE_TREES)
    hits = []
    for full, rel in walk(source):
        if not rel.endswith(TEXT_SUFFIXES):
            continue
        try:
            text = open(full, encoding="utf-8", errors="replace").read()
        except OSError:
            continue
        for name in names:
            i = text.find(name)
            if i < 0:
                continue
            line_start = text.rfind("\n", 0, i) + 1
            line_end = text.find("\n", i)
            line = text[line_start:line_end if line_end > 0 else len(text)]
            hits.append((rel, name, line.strip()[:110]))
    return hits


def dangling_private_refs_in(root: str) -> list[tuple[str, str, str]]:
    """The same question asked of an already-staged tree, which has no
    EXCLUDE rules left to apply -- everything in it is going out."""
    names = private_names(PRIVATE_TREES)
    hits = []
    for dirpath, _, files in os.walk(root):
        for name in files:
            if not name.endswith(TEXT_SUFFIXES):
                continue
            full = os.path.join(dirpath, name)
            try:
                text = open(full, encoding="utf-8", errors="replace").read()
            except OSError:
                continue
            for n in names:
                if n in text:
                    hits.append((os.path.relpath(full, root), n, ""))
                    break
    return hits


def stage(source: str, out: str) -> int:
    """Copy the publishable tree to a clean directory with no .git.

    The root-level config/<name> and content/<name> files are published
    exactly as committed, not refreshed from admin/config or admin/content.
    A prior version of this function copied admin/'s copy over the root
    copy on every build, on the reasoning that admin/ is what curators
    actually edit and the root copy silently drifts stale. That is true for
    most of those files, but not for config/menu.json (the admin copy is
    the admin TOOLS popup's own item list -- Library Manager, Kosha
    Manager, OCR Review, a dozen more -- while the root copy is a
    deliberately reduced public nav with those replaced by one PAT-gated
    entry point) or config/library-overrides.json (the admin copy is the
    lead's own testing state, wider than what has been approved to
    publish -- admins bypass the shelf entirely in the workshop, so a wide
    admin/ allow list costs nothing there, but copying it straight to the
    public fallback publishes access no one signed off on). Both went out
    on a real build before this was caught. The root copy is the reviewed,
    intentional one; keep it there and update it by hand, like any other
    published file, when a curator decides something is ready to move.
    """
    if os.path.exists(out):
        shutil.rmtree(out)
    count = 0
    for full, rel in walk(source):
        target = os.path.join(out, rel)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.copy2(full, target)
        count += 1
    return count


def commit(out: str, author: str, message: str) -> str:
    """One commit, no parent. Author and date are the caller's, not git's
    guess from the environment -- the point is a clean, deliberate record."""
    def run(*args, **kw):
        return subprocess.run(args, cwd=out, check=True, capture_output=True, text=True, **kw)

    run("git", "init", "-q", "-b", "main")
    run("git", "config", "user.name", author.split("<")[0].strip())
    run("git", "config", "user.email", author.split("<")[1].rstrip(">").strip())
    run("git", "add", "-A")
    run("git", "commit", "-q", "--no-gpg-sign", "-m", message)
    return run("git", "rev-parse", "HEAD").stdout.strip()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 2)[1])
    ap.add_argument("--source", required=True, help="the checkout holding the content")
    ap.add_argument("--out", default="", help="where to build the clean tree")
    ap.add_argument("--author", default="", help='"Name <email>" for the single commit')
    ap.add_argument("--message", default="", help="that commit's message")
    ap.add_argument("--scan", action="store_true",
                    help="report what names the private side of the project, and stop")
    args = ap.parse_args(argv)

    files = list(walk(args.source))
    print("%d file(s) would be published from %s" % (len(files), args.source))
    print("excluded: %s" % ", ".join(EXCLUDE_DIRS + EXCLUDE_FILES + EXCLUDE_GLOBS
                                     + EXCLUDE_RELATIVE_DIRS + EXCLUDE_RELATIVE_FILES))
    print()

    hits = scan(args.source)
    stale = [h for h in hits if h[1] in STALE_NAMES]
    private = [h for h in hits if h[1] not in STALE_NAMES]

    if stale:
        print("STOP. %d file(s) still name the old repository or host. These are not"
              " judgement calls -- every one is wrong:" % len({h[0] for h in stale}))
        for rel, term, line in stale[:40]:
            print("  %-34s %-26s %s" % (rel[:34], term, line[:66]))
        if len({h[0] for h in stale}) > 40:
            print("  ... and %d more file(s)" % (len({h[0] for h in stale}) - 40))
        print()

    if private:
        print("%d file(s) name the private side of the project -- READ THESE, they are"
              " not all leaks:" % len({h[0] for h in private}))
        for rel, term, line in private[:40]:
            print("  %-34s %-22s %s" % (rel[:34], term, line[:70]))
    else:
        print("nothing found naming the private side of the project.")
    dangling = dangling_private_refs(args.source)
    if dangling:
        print("\n%d file(s) name a tree that publishes only by opaque id."
              "\nThese are expected here: the private checkout keeps readable"
              "\npaths on purpose. publish_opaque_rewrite.py swaps them for ids"
              "\nin the STAGED copy below, and the build refuses if any survive."
              % len({h[0] for h in dangling}))
        for rel, name, line in dangling[:8]:
            print("  %-34s %-20s %s" % (rel[:34], name, line[:52]))
        if len({h[0] for h in dangling}) > 8:
            print("  ... and %d more file(s)" % (len({h[0] for h in dangling}) - 8))

    undecided_on_disk = [t for t in UNDECIDED_TREES
                         if os.path.isdir(os.path.join(args.source, t))]
    if undecided_on_disk:
        print("\n%d tree(s) are named after a source website and PUBLISH TODAY,"
              " unclassified:" % len(undecided_on_disk))
        for t in undecided_on_disk:
            print("    %s" % t)
        print("  Classify each in tools/unpublished_trees.py. Not a blocker.")

    if args.scan:
        return 1 if stale else 0

    if stale:
        print("\nRefusing to build: fix the old-name references first, or this release"
              "\npublishes them. Nothing has been written.", file=sys.stderr)
        return 3

    if not (args.out and args.author and args.message):
        print("\n--out, --author and --message are all required to build.", file=sys.stderr)
        return 2

    print()
    n = stage(args.source, args.out)

    # Same staged-copy-only reasoning as the opaque rewrite below: the
    # source keeps trying admin/config|content/ first on purpose (it IS the
    # live truth there), so only the STAGED copy gets its primary fetch
    # pointed straight at the root-level mirror.
    rc = subprocess.run([sys.executable,
                         os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                      "publish_direct_fetch_rewrite.py"),
                         "--staged", args.out],
                        text=True).returncode
    if rc != 0:
        print("\nRefusing to build: publish_direct_fetch_rewrite.py could not find"
              "\none of its expected strings. The source moved; update its"
              "\nREWRITES list to match. Nothing has been committed.", file=sys.stderr)
        return 6

    # Admin lives only in ShriBuddhi (the lead, 30 Sep 2026): no admin menu,
    # page, passkey prompt or script reaches the public site. Staged copy only.
    rc = subprocess.run([sys.executable,
                         os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                      "publish_strip_admin.py"),
                         "--staged", args.out],
                        text=True).returncode
    if rc != 0:
        print("\nRefusing to build: publish_strip_admin.py could not take all of admin"
              "\nout of the staged tree (the page markup probably moved; update its"
              "\nBLOCKS/EXACT lists to match). Nothing has been committed.", file=sys.stderr)
        return 7

    # The order matters and is the whole reason this is here rather than in
    # the generators: stage the real tree, rewrite the staged COPY, then
    # check the copy. Checking the source instead would refuse every build
    # forever, because the source is meant to carry readable paths.
    rc = subprocess.run([sys.executable,
                         os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                      "publish_opaque_rewrite.py"),
                         "--staged", args.out, "--root", args.source],
                        text=True).returncode
    if rc != 0:
        print("\nRefusing to build: the staged tree still names a private shelf"
              "\nafter the rewrite. Nothing has been committed.", file=sys.stderr)
        return 4

    left = dangling_private_refs_in(args.out)
    if left:
        print("\nRefusing to build: %d staged file(s) still name a private shelf."
              % len({h[0] for h in left}), file=sys.stderr)
        for rel, name, _ in left[:10]:
            print("    %-40s %s" % (rel[:40], name), file=sys.stderr)
        return 5

    # Derive reader availability from the exact rewritten public tree, never
    # from the workshop's private paths or an independently rebuilt index.
    from build_release_descriptor import write_release
    write_release(args.out)

    sha = commit(args.out, args.author, args.message)
    print("staged %d file(s) and made ONE commit with no parent: %s" % (n, sha[:12]))
    print("\nto publish, from %s:" % args.out)
    print("    git remote add origin https://github.com/<owner>/<repo>.git")
    print("    git push --force origin main")
    print("\nforce, because every release replaces that one commit rather than adding to it.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
