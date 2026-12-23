import hashlib
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch

import requests
from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from article_analysis import RULE_VERSION, analyze_text, enrich_articles, extract_article
import update_digest


NOW = datetime(2026, 12, 23, 8, tzinfo=timezone.utc)


def make_item(source="Notebookcheck", title="Galaxy S27 leaks ahead of launch"):
    return {
        "source": source, "title_en": title, "title_zh": "", "summary": "The Galaxy S27 will launch next month.",
        "url": "https://example.com/Galaxy-S27", "norm_url": "https://example.com/galaxy-s27",
        "date": "2026-12-23", "date_display": "2026-12-23", "lifecycle": "old",
        "category": "cat-phone", "category_name": "手机", "region": "美国", "img": "", "is_featured": False,
    }


class ArticleAnalysisTests(unittest.TestCase):
    def test_rumor_uses_matching_product_sentence(self):
        item = make_item()
        text = "Last year, the Galaxy S26 launched.\nThe Galaxy S27 leaks show an upcoming phone."
        result = analyze_text(item, text, "article_html", NOW)
        self.assertEqual(result["lifecycle"], "new")
        self.assertEqual(result["event_type"], "rumor")
        self.assertEqual(result["evidence_source"], "article_html")
        self.assertIn(result["evidence"][0], text)
        self.assertEqual(result["status"], "provisional")

    def test_negated_launch_keeps_previous_label(self):
        item = make_item(title="Galaxy S27 will not launch this year")
        result = analyze_text(item, item["title_en"], "title", NOW)
        self.assertEqual(result["lifecycle"], "old")
        self.assertEqual(result["event_type"], "uncertain")

    def test_software_release_is_not_new_hardware(self):
        item = make_item(title="OpenAI announces a new model")
        item.update(category="cat-ai-soft", lifecycle="new")
        result = analyze_text(item, "OpenAI announces a new model today.", "rss_content", NOW)
        self.assertEqual(result["lifecycle"], "other")

    def test_firmware_update_stays_existing_hardware(self):
        item = make_item(title="New Garmin watch update fixes tracking")
        self.assertEqual(analyze_text(item, "", "title", NOW)["lifecycle"], "old")

    def test_review_keeps_label_and_records_uncertain_release_date(self):
        item = make_item(title="Galaxy S27 review")
        result = analyze_text(item, "Galaxy S27 review and test results.", "article_html", NOW)
        self.assertEqual(result["lifecycle"], "old")
        self.assertIn("首次发布日期", result["reason_zh"])

    def test_unrelated_body_is_labeled_as_title_evidence(self):
        item = make_item()
        result = analyze_text(item, "A different product launches today.", "article_html", NOW)
        self.assertEqual(result["evidence_source"], "title")
        self.assertEqual(result["evidence"], [item["title_en"]])

    def test_extractor_title_echo_is_not_reported_as_body_support(self):
        item = make_item()
        result = analyze_text(item, item["title_en"] + "\nThe rest discusses a different subject.", "article_html", NOW)
        self.assertEqual(result["evidence_source"], "title")

    def test_body_can_supply_event_when_title_has_no_event_word(self):
        item = make_item(title="Galaxy S27 specifications and price")
        text = "Samsung announced the Galaxy S27 today with updated cameras."
        result = analyze_text(item, text, "article_html", NOW)
        self.assertEqual(result["lifecycle"], "new")
        self.assertEqual(result["evidence_source"], "article_html")
        self.assertEqual(result["evidence"], [text])

    def test_background_competitor_does_not_determine_event(self):
        item = make_item(title="Galaxy S27 specifications and price")
        result = analyze_text(item, "The Galaxy S26 launched with a new camera last year.", "article_html", NOW)
        self.assertEqual(result["lifecycle"], "old")
        self.assertEqual(result["event_type"], "unknown")

    def test_http_200_challenge_is_rejected(self):
        text, status = extract_article("<html><title>Just a moment...</title><body>" + "Wait. " * 100 + "</body></html>")
        self.assertEqual((text, status), ("", "challenge_page"))

    def test_phonearena_uses_summary_without_html_request(self):
        item = make_item("PhoneArena")
        item["_rss_summary"] = "A leak suggests the Galaxy S27 will launch soon."
        session = Mock()
        result = enrich_articles([item], session, now=NOW)
        session.get.assert_not_called()
        self.assertEqual(result["html_requests"], 0)
        self.assertEqual(item["analysis"]["evidence_source"], "rss_summary")

    def test_android_headlines_reuses_rss_and_drops_fulltext(self):
        item = make_item("Android Headlines")
        item["_rss_content"] = "New Galaxy S27 leaks show the upcoming phone. " * 50
        session = Mock()
        enrich_articles([item], session, now=NOW)
        session.get.assert_not_called()
        self.assertEqual(item["analysis"]["evidence_source"], "rss_content")
        self.assertNotIn("_rss_content", item)
        self.assertLessEqual(len(item["analysis"]["evidence"][0]), 180)

    def test_blocked_domain_stops_more_html_requests_but_keeps_fallbacks(self):
        items = [make_item(), make_item()]
        items[1]["norm_url"] += "-second"
        session = Mock()
        session.get.return_value.status_code = 403
        with patch("article_analysis.time.sleep"):
            enrich_articles(items, session, now=NOW)
        self.assertEqual(session.get.call_count, 1)
        self.assertTrue(all(item.get("analysis") for item in items))
        self.assertEqual(items[0]["body_retry"]["last_error"], "http_403")

    def test_budget_zero_keeps_all_links_and_records_fallback(self):
        items = [make_item()]
        session = Mock()
        enrich_articles(items, session, budget_seconds=0, now=NOW)
        session.get.assert_not_called()
        self.assertEqual(len(items), 1)
        self.assertIn("analysis", items[0])

    def test_html_success_does_not_repeat_until_recheck_due(self):
        item = make_item()
        session = Mock()
        session.get.return_value.status_code = 200
        session.get.return_value.text = "html"
        body = "A Galaxy S27 leak reveals the upcoming phone. " * 20
        with patch("article_analysis.extract_article", return_value=(body, "extracted")), patch("article_analysis.time.sleep"):
            enrich_articles([item], session, now=NOW)
            saved = json.dumps(item)
            enrich_articles([item], session, now=NOW + timedelta(hours=12))
        self.assertEqual(session.get.call_count, 1)
        self.assertEqual(json.dumps(item), saved)

    def test_later_timeout_preserves_last_useful_evidence(self):
        item = make_item()
        previous = analyze_text(item, "A Galaxy S27 leak reveals a phone.", "article_html", NOW)
        previous["body_status"] = "extracted"
        item["analysis"] = previous.copy()
        session = Mock()
        session.get.side_effect = requests.Timeout()
        with patch("article_analysis.time.sleep"):
            enrich_articles([item], session, now=NOW + timedelta(days=4))
        self.assertEqual(item["analysis"], previous)
        self.assertEqual(item["body_retry"]["last_error"], "Timeout")

    def test_exhausted_retries_keep_summary_and_stop_requests(self):
        item = make_item()
        item["body_retry"] = {"attempts": 3, "next_at": NOW.isoformat()}
        session = Mock()
        enrich_articles([item], session, now=NOW + timedelta(days=1))
        session.get.assert_not_called()
        self.assertIn("analysis", item)

    def test_render_evidence_escapes_remote_text_and_keeps_favorite_key(self):
        item = make_item()
        item["analysis"] = analyze_text(item, "Galaxy S27 leaks <script>alert(1)</script>", "article_html", NOW)
        markup = update_digest.render_row_item(item, None)
        soup = BeautifulSoup(markup, "html.parser")
        self.assertIsNone(soup.find("script"))
        self.assertEqual(soup.select_one(".row-item")["data-fav-key"], item["norm_url"])
        self.assertEqual(json.loads(soup.select_one(".row-item")["data-analysis"])["rule_version"], RULE_VERSION)

    def test_legacy_cache_dry_run_keeps_cache_and_version_unchanged(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            cache = root / "cache.json"
            version = root / "version.txt"
            output = root / "index.html"
            cache.write_text(json.dumps({"items": [make_item()], "clusters": []}), encoding="utf-8")
            version.write_text("18\n", encoding="utf-8")
            before = hashlib.sha256(cache.read_bytes() + version.read_bytes()).hexdigest()
            args = ["update_digest.py", "--dry-run", "--cache-file", str(cache), "--version-file", str(version), "--output", str(output)]
            with patch.object(sys, "argv", args), redirect_stdout(io.StringIO()):
                self.assertEqual(update_digest.main(), 0)
            self.assertEqual(hashlib.sha256(cache.read_bytes() + version.read_bytes()).hexdigest(), before)
            self.assertIn("data-fav-key", output.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
