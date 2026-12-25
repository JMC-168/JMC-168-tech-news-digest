import io
import json
from contextlib import redirect_stdout
from pathlib import Path
import sys
import tempfile
from unittest import TestCase
from unittest.mock import patch

from test_phase1 import NOW, article
import article_analysis as analysis
import update_digest as digest
from versioning import bump_version, normalize_version, parse_version


class VersionTests(TestCase):
    def test_legacy_integer_and_minor_formats(self):
        for raw, expected in ((28, "28"), ("28\n", "28"), ("28.0", "28"), ("28.1", "28.1"), ("28.10", "28.10")):
            with self.subTest(raw=raw):
                self.assertEqual(normalize_version(raw), expected)
        self.assertEqual(parse_version("28.10"), (28, 10))

    def test_minor_never_rolls_over_to_major(self):
        for raw, expected in (("28", "28.1"), ("28.1", "28.2"), ("28.9", "28.10"), ("28.10", "28.11"), ("29", "29.1"), ("29.1", "29.2"), ("29.5", "29.6"), ("30.1", "30.2")):
            with self.subTest(raw=raw):
                self.assertEqual(bump_version(raw), expected)

    def test_major_resets_minor(self):
        for raw in ("28", "28.1", "28.99"):
            self.assertEqual(bump_version(raw, "major"), "29")

    def test_invalid_values_are_rejected(self):
        for raw in ("", "V28.1", "28..1", "28.1.2", "28.01", "-28", "abc"):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                normalize_version(raw)
        with self.assertRaises(ValueError):
            bump_version("28", "auto")


class VersionPipelineTests(TestCase):
    def fixture(self, directory, value):
        cache, version, output = [Path(directory) / name for name in ("cache.json", "version.txt", "index.html")]
        item = article()
        analysis.migrate_legacy(item)
        cache.write_text(json.dumps({"schema_version": 2, "last_updated": NOW.isoformat(), "items": [item], "clusters": []}, ensure_ascii=False), encoding="utf-8")
        version.write_text(value + "\n", encoding="utf-8")
        return cache, version, output

    def run_update(self, paths, level="auto", dry=False):
        cache, version, output = paths
        argv = ["update_digest.py", "--cache-file", str(cache), "--version-file", str(version), "--output", str(output), "--analysis-limit", "0", "--release-level", level]
        if dry:
            argv.append("--dry-run")
        with patch.object(sys, "argv", argv), patch.object(digest, "fetch_rss", return_value=([], None)), redirect_stdout(io.StringIO()):
            self.assertEqual(digest.main(), 0)

    def test_unchanged_auto_preserves_double_digit_minor_and_files(self):
        with tempfile.TemporaryDirectory() as directory:
            paths = self.fixture(directory, "28.10")
            before = paths[0].read_bytes(), paths[1].read_bytes()
            self.run_update(paths)
            self.assertEqual(before, (paths[0].read_bytes(), paths[1].read_bytes()))
            self.assertIn("当前版本：V28.10", paths[2].read_text(encoding="utf-8"))
            first = paths[2].read_bytes()
            self.run_update(paths)
            self.assertEqual(first, paths[2].read_bytes())

    def test_explicit_minor_releases_code_without_data_change(self):
        with tempfile.TemporaryDirectory() as directory:
            paths = self.fixture(directory, "28")
            before = json.loads(paths[0].read_text(encoding="utf-8"))["items"]
            self.run_update(paths, "minor")
            self.assertEqual(paths[1].read_text().strip(), "28.1")
            self.assertEqual(json.loads(paths[0].read_text(encoding="utf-8"))["items"], before)

    def test_explicit_major_then_auto_and_minor(self):
        with tempfile.TemporaryDirectory() as directory:
            paths = self.fixture(directory, "28.7")
            self.run_update(paths, "major")
            self.assertEqual(paths[1].read_text().strip(), "29")
            self.run_update(paths)
            self.assertEqual(paths[1].read_text().strip(), "29")
            self.run_update(paths, "minor")
            self.assertEqual(paths[1].read_text().strip(), "29.1")

    def test_dry_run_never_applies_explicit_release(self):
        with tempfile.TemporaryDirectory() as directory:
            paths = self.fixture(directory, "28.9")
            before = paths[0].read_bytes(), paths[1].read_bytes()
            self.run_update(paths, "major", dry=True)
            self.assertEqual(before, (paths[0].read_bytes(), paths[1].read_bytes()))
            self.assertIn("当前版本：V28.9", paths[2].read_text(encoding="utf-8"))
