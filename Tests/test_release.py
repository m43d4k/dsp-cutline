import json
import plistlib
import subprocess
import tempfile
import unittest
from contextlib import chdir
from pathlib import Path
from unittest.mock import patch

from scripts import release


class PresetTests(unittest.TestCase):
    def test_debug_and_release_share_one_build_tree(self):
        presets = json.loads(Path("CMakePresets.json").read_text())
        configure, = presets["configurePresets"]
        self.assertEqual(configure["binaryDir"], "${sourceDir}/build")
        self.assertEqual(configure["generator"], "Ninja Multi-Config")
        self.assertEqual(configure["cacheVariables"]["CMAKE_OSX_ARCHITECTURES"], "arm64")
        for group in ("buildPresets", "testPresets"):
            self.assertEqual({p["name"]: p["configuration"] for p in presets[group]},
                             {"debug": "Debug", "release": "Release"})
            for preset in presets[group]:
                self.assertEqual(preset["configurePreset"], configure["name"])


class BuildTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(chdir(directory))
        Path("CMakeLists.txt").write_text("project(Cutline VERSION 0.1.0 LANGUAGES C CXX)\n")
        self.run = self.enterContext(patch.object(release, "run"))
        self.output = self.enterContext(patch.object(release, "output"))

    def test_stale_cache_stops_before_preparation(self):
        Path("build").mkdir()
        Path("build/CMakeCache.txt").write_text("CMAKE_HOME_DIRECTORY:INTERNAL=/old/cutline\n")
        with self.assertRaisesRegex(SystemExit, "CMakeCache.txt"):
            release.main(["prepare", "0.2.0"])
        self.assertIn("VERSION 0.1.0", Path("CMakeLists.txt").read_text())
        self.assertFalse(Path("release-notes").exists())
        self.output.assert_not_called()
        self.run.assert_not_called()

    def test_single_config_cache_stops_before_preparation(self):
        Path("build").mkdir()
        Path("build/CMakeCache.txt").write_text("CMAKE_GENERATOR:INTERNAL=Ninja\n")
        with self.assertRaisesRegex(SystemExit, "Ninja Multi-Config"):
            release.main(["prepare", "0.2.0"])
        self.output.assert_not_called()
        self.run.assert_not_called()

    def test_release_verifies_both_bundles_under_build(self):
        root = Path("build/Cutline_artefacts/Release")
        bundles = [root / "VST3/Cutline.vst3", root / "CLAP/Cutline.clap"]
        for bundle, suffix in zip(bundles, ("Vst3", "Clap")):
            contents = bundle / "Contents"
            contents.mkdir(parents=True)
            (contents / "Info.plist").write_bytes(plistlib.dumps({
                "CFBundleIdentifier": f"com.warfarcana.cutline.{suffix}",
                "CFBundleShortVersionString": "0.1.0",
            }))
        self.output.side_effect = ["arm64", "arm64", "com.warfarcana.cutline"]
        release.build_plugins(version="0.1.0", verify=True)
        configure, build = self.run.call_args_list[:2]
        self.assertEqual(configure.args[:3], ("cmake", "--preset", "cutline"))
        self.assertEqual(build.args[:4], ("cmake", "--build", "--preset", "release"))
        for target in ("Cutline_VST3", "Cutline_CLAP", "CutlineDspTests", "CutlineStateTests",
                       "CutlineProcessorTests", "CutlineDspBenchmark"):
            self.assertIn(target, build.args)
        for bundle in bundles:
            self.run.assert_any_call("codesign", "--verify", "--strict", bundle)
        self.run.assert_any_call("ctest", "--preset", "release")
        self.run.assert_any_call(Path("build/Release/CutlineDspBenchmark"))

    def test_unexpected_architecture_stops_before_signing(self):
        self.output.return_value = "x86_64 arm64"
        with self.assertRaisesRegex(SystemExit, "arm64 only"):
            release.main(["build"])
        self.assertNotIn("codesign", [call.args[0] for call in self.run.call_args_list])


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(chdir(directory))
        self.cmake = Path("CMakeLists.txt")
        self.cmake.write_text("project(Cutline VERSION 0.1.0 LANGUAGES C CXX)\n")
        self.notes = Path("release-notes/v0.2.0.md")
        self.head = "a" * 40
        self.responses = {
            ("git", "remote", "get-url", "origin"): "git@github.com:owner/dsp-cutline.git",
            ("git", "rev-parse", "HEAD"): self.head,
            ("git", "rev-parse", "FETCH_HEAD^{commit}"): "c" * 40,
            ("git", "log"): "- First change",
            ("gh", "api", "repos/owner/dsp-cutline/releases"): "v0.1.0\tfalse",
        }
        self.output = self.enterContext(patch.object(release, "output", side_effect=self.respond))
        self.run = self.enterContext(patch.object(release, "run"))
        self.build = self.enterContext(patch.object(release, "build_plugins"))

    def respond(self, *args):
        for prefix, value in self.responses.items():
            if args[:len(prefix)] == prefix:
                return value
        return ""

    def prepare(self):
        release.main(["prepare", "0.2.0"])

    def finish_notes(self):
        self.prepare()
        self.notes.write_text("# Cutline v0.2.0\n\nReviewed changes.\n")
        self.run.reset_mock()
        self.build.reset_mock()

    def writes(self):
        return [call.args for call in self.run.call_args_list
                if "POST" in call.args or call.args[:3] == ("gh", "release", "create")]

    def test_first_release_preserves_cmake_and_existing_notes(self):
        self.responses[("gh", "api", "repos/owner/dsp-cutline/releases")] = ""
        self.prepare()
        self.assertEqual(self.cmake.read_text(), "project(Cutline VERSION 0.2.0 LANGUAGES C CXX)\n")
        self.assertIn("<!-- DRAFT -->", self.notes.read_text())
        self.assertIn("- First change", self.notes.read_text())
        self.output.assert_any_call("git", "log", "--format=- %s", "HEAD")
        self.notes.write_text("Work in progress")
        self.prepare()
        self.assertEqual(self.notes.read_text(), "Work in progress")
        self.assertFalse(self.writes())

    def test_invalid_or_older_versions_do_not_change_files(self):
        for version in ("0.1", "0.02.0", "0.0.9", "0.1.0"):
            with self.subTest(version=version), self.assertRaises(SystemExit):
                release.main(["prepare", version])
        self.assertFalse(self.notes.parent.exists())
        self.build.assert_not_called()

    def test_previous_release_is_selected_by_version(self):
        self.responses[("gh", "api", "repos/owner/dsp-cutline/releases")] = (
            "v0.1.9\tfalse\nv0.1.10\tfalse\nv0.1.11\ttrue")
        self.prepare()
        self.run.assert_any_call("git", "fetch", "--no-tags", "origin", "refs/tags/v0.1.10")
        self.output.assert_any_call("git", "log", "--format=- %s", "c" * 40 + "..HEAD")

    def test_existing_draft_blocks_preparation(self):
        self.responses[("gh", "api", "repos/owner/dsp-cutline/releases")] = "v0.2.0\ttrue"
        with self.assertRaises(SystemExit):
            self.prepare()
        self.assertFalse(self.notes.exists())

    def test_unknown_origin_stops_before_github_access(self):
        self.responses[("git", "remote", "get-url", "origin")] = "https://github-com/owner/repo"
        with self.assertRaisesRegex(SystemExit, "origin"):
            self.prepare()
        self.assertFalse(self.run.called)
        self.assertNotIn("gh", [call.args[0] for call in self.output.call_args_list])

    def test_notes_cannot_link_to_another_file(self):
        self.prepare()
        self.notes.rename(self.notes.with_suffix(".draft"))
        self.notes.symlink_to("v0.2.0.draft")
        with self.assertRaisesRegex(SystemExit, "regular file"):
            release.main(["publish"])
        self.assertFalse(self.writes())

    def test_unfinished_notes_and_dirty_tree_block_publication(self):
        self.prepare()
        with self.assertRaises(SystemExit):
            release.main(["publish"])
        self.finish_notes()
        self.responses[("git", "status")] = " M CMakeLists.txt"
        with self.assertRaises(SystemExit):
            release.main(["publish"])
        self.build.assert_not_called()
        self.assertFalse(self.writes())

    def test_build_failure_and_head_change_prevent_writes(self):
        self.finish_notes()
        self.build.side_effect = subprocess.CalledProcessError(1, "ctest")
        with self.assertRaises(subprocess.CalledProcessError):
            release.main(["publish"])
        self.build.side_effect = lambda **kw: self.responses.update({("git", "rev-parse", "HEAD"): "b" * 40})
        with self.assertRaises(SystemExit):
            release.main(["publish"])
        self.assertFalse(self.writes())

    def test_conflicting_remote_tag_is_never_overwritten(self):
        self.finish_notes()
        self.responses[("gh", "api", "repos/owner/dsp-cutline/git/matching-refs/tags/v0.2.0")] = "b" * 40
        with self.assertRaises(SystemExit):
            release.main(["publish"])
        self.assertFalse(self.writes())

    def test_existing_tag_at_head_is_reused(self):
        self.finish_notes()
        self.responses[("gh", "api", "repos/owner/dsp-cutline/git/matching-refs/tags/v0.2.0")] = self.head
        release.main(["publish"])
        self.assertEqual([args[:3] for args in self.writes()], [("gh", "release", "create")])

    def test_dry_run_and_source_only_publication(self):
        self.finish_notes()
        release.main(["publish", "--dry-run"])
        self.assertFalse(self.writes())
        release.main(["publish"])
        tag, publication = self.writes()
        self.assertIn("sha=" + self.head, tag)
        self.assertIn("ref=refs/tags/v0.2.0", tag)
        self.assertEqual(publication, ("gh", "release", "create", "v0.2.0", "--repo",
                                       "owner/dsp-cutline", "--verify-tag", "--title",
                                       "Cutline v0.2.0", "--notes-file", "-"))
        self.assertEqual(self.run.call_args.kwargs["input"], "Reviewed changes.\n")
