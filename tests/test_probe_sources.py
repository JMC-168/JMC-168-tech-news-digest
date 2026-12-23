import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from probe_sources import discover_samples, fallback_result, inspect_html, load_sample_manifest, main, parse_feed, probe_article, select_samples


class ProbeSourcesTests(unittest.TestCase):
    def test_challenge_http_200_is_not_article_success(self):
        result = inspect_html("<html><title>Just a moment...</title><body>" + "Please wait. " * 80 + "</body></html>")
        self.assertEqual(result["html_quality"], "challenge_page")
        self.assertEqual(result["html_characters"], 0)

    def test_blocked_article_keeps_summary_fallback(self):
        session = Mock()
        session.get.return_value.status_code = 403
        session.get.return_value.url = "https://example.com/story"
        item = {"url": "https://example.com/story", "title_en": "Phone announced", "rss_summary": "A new phone launches next week."}
        result = probe_article(session, "PhoneArena", item, 1)
        self.assertEqual(result["http_status"], 403)
        self.assertEqual(result["evidence_source"], "summary")
        self.assertEqual(result["html_quality"], "not_available")

    def test_timeout_is_recorded_and_cached_summary_survives(self):
        session = Mock()
        session.get.side_effect = requests.Timeout()
        result = probe_article(session, "Tech Advisor", {"url": "https://example.com/a", "summary": "Cached text"}, 1)
        self.assertEqual(result["error"], "Timeout")
        self.assertEqual(result["evidence_source"], "summary")

    def test_feed_content_remains_separate_from_summary(self):
        entries = parse_feed(b'<rss xmlns:content="http://purl.org/rss/1.0/modules/content/"><channel><item><title>Phone</title><link>https://example.com/a</link><description>Short</description><content:encoded><![CDATA[<p>Longer article</p>]]></content:encoded></item></channel></rss>')
        self.assertEqual(entries[0]["rss_summary"], "Short")
        self.assertEqual(entries[0]["rss_content"], "Longer article")
        self.assertEqual(fallback_result(entries[0], "not_available")[0], "rss_content_candidate")

    def test_selection_deduplicates_and_reports_real_sample_count(self):
        samples = select_samples([
            {"url": "https://example.com/a", "title_en": "Phone launch"},
            {"url": "https://example.com/a", "title_en": "Phone launch"},
            {"url": "https://example.com/b", "title_en": "Phone review"},
        ])
        self.assertEqual(len(samples), 2)

    def test_fixed_samples_survive_feed_access_failure(self):
        session = Mock()
        session.get.return_value.status_code = 403
        fixed = [{"source": "PhoneArena", "url": f"https://example.com/{i}", "title_en": f"Phone {i}"} for i in range(5)]
        samples, discovery = discover_samples(session, "PhoneArena", [], 1, fixed)
        self.assertEqual([sample["url"] for sample in samples], [sample["url"] for sample in fixed])
        self.assertEqual(discovery[0]["http_status"], 403)

    def test_incomplete_fixed_manifest_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            manifest = Path(directory) / "samples.json"
            manifest.write_text('{"articles": []}', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "five articles per source"):
                load_sample_manifest(manifest)

    def test_cli_writes_twenty_results_when_all_remote_requests_are_blocked(self):
        manifest = Path(__file__).resolve().parents[1] / "data/source_probe_samples.json"
        session = Mock()
        session.get.return_value.status_code = 403
        session.get.return_value.url = "https://example.com/blocked"
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "results"
            args = ["probe_sources.py", "--samples-file", str(manifest), "--output-dir", str(output)]
            with patch.object(sys, "argv", args), patch("probe_sources.requests.Session", return_value=session), patch("probe_sources.time.sleep"), patch("builtins.print"):
                self.assertEqual(main(), 0)
            report = json.loads((output / "results.json").read_text(encoding="utf-8"))
            self.assertEqual(len(report["samples"]), 20)
            self.assertEqual(len(report["articles"]), 20)
            self.assertTrue(all(row["http_status"] == 403 for row in report["articles"]))
            self.assertTrue((output / "summary.md").exists())
            self.assertTrue((output / "results.csv").exists())


if __name__ == "__main__":
    unittest.main()
