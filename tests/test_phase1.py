import copy
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch
from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import article_analysis as analysis
import update_digest as digest


NOW = datetime.now(timezone.utc).replace(microsecond=0)
YOGA = "Lenovo Yoga foldable tablet leaks with Windows support and 11.6-inch display"
RAZR = "Motorola Razr Flex: Leaks and rumours for Moto’s iPhone Duo competitor"
BODY = ("Lenovo Yoga foldable tablet leaks reveal the upcoming Windows model. "
        "The Lenovo Yoga tablet leak describes an 11.6-inch display and a folding design. "
        "The Lenovo Yoga tablet has not yet been officially unveiled. ") * 4


def article(source="Notebookcheck", title=YOGA, summary="A Lenovo Yoga tablet leak describes the display."):
    return {
        "url": "https://example.org/Article-A/", "norm_url": "https://example.org/article-a",
        "source": source, "title_en": title, "title_zh": "保留已有中文标题", "summary": summary,
        "date": NOW.date().isoformat(), "date_display": NOW.date().isoformat(),
        "region": "美国", "lifecycle": "old", "category": "cat-tablet",
        "category_name": "平板与阅读器", "is_featured": False, "img": "",
    }


def response(code=200, content=b"<html><article>body</article></html>"):
    return Mock(status_code=code, content=content)


def feed(title=YOGA, description="RSS description.", content=""):
    return (f'<rss xmlns:content="http://purl.org/rss/1.0/modules/content/"><channel><item>'
            f'<title>{title}</title><link>https://example.org/Article-A/</link>'
            f'<pubDate>{NOW.strftime("%a, %d %b %Y %H:%M:%S +0000")}</pubDate>'
            f'<description><![CDATA[<p>{description}</p>]]></description>'
            f'<content:encoded><![CDATA[<p>{content}</p>]]></content:encoded>'
            f'</item></channel></rss>').encode()


class SourcePolicyTests(unittest.TestCase):
    def setUp(self):
        self.config = copy.deepcopy(digest.ANALYSIS_CONFIG)
        self.config["request_delay"] = 0
        self.session = Mock()
        self.session.get.return_value = response()

    def enrich(self, item, **kwargs):
        return analysis.enrich_articles([item], self.config, self.session, now=NOW, **kwargs)

    def fetched(self, source, description="A summary", content=""):
        with patch.object(digest.requests, "get", return_value=response(content=feed(description=description, content=content))):
            rows, error = digest.fetch_rss(source, self.config["sources"][source]["feed"])
        self.assertIsNone(error)
        return rows[0]

    def test_notebookcheck_uses_html_before_rss_summary(self):
        item = self.fetched("Notebookcheck", BODY)
        with patch.object(analysis, "extract_body", return_value=(BODY, "ok")):
            self.enrich(item)
        self.assertEqual(item["evidence_source"], "article_html")
        self.assertEqual(item["fetch_status"], "ok")
        self.assertNotIn("retry", item)
        self.assertEqual(self.session.get.call_args.args[0], "https://example.org/Article-A/")
        self.assertNotIn("_rss_summary", item)

    def test_notebookcheck_blocked_keeps_summary_and_new_label(self):
        item = self.fetched("Notebookcheck", BODY)
        self.session.get.return_value = response(403)
        self.enrich(item)
        self.assertEqual((item["fetch_status"], item["evidence_source"], item["lifecycle"]), ("blocked", "rss_summary", "new"))
        self.assertTrue(item["provisional"])
        self.assertEqual(item["retry"]["attempts"], 1)

    def test_notebookcheck_empty_html_falls_back_to_title(self):
        item = self.fetched("Notebookcheck", "")
        with patch.object(analysis, "extract_body", return_value=("", "missing")):
            self.enrich(item)
        self.assertEqual(item["evidence_source"], "title")

    def test_fulltext_has_priority_over_html(self):
        item = article()
        item.update(_rss_fulltext=BODY, _rss_summary="summary")
        self.enrich(item)
        self.assertEqual(item["evidence_source"], "rss_fulltext")
        self.session.get.assert_not_called()

    def test_tech_advisor_reuses_entire_description(self):
        item = self.fetched("Tech Advisor", BODY)
        self.assertGreater(len(item["_rss_fulltext"]), 200)
        self.assertLessEqual(len(item["summary"]), 200)
        self.enrich(item)
        self.assertEqual(item["evidence_source"], "rss_fulltext")
        self.session.get.assert_not_called()

    def test_tech_advisor_empty_description_skips_html_and_uses_title(self):
        item = self.fetched("Tech Advisor", "")
        self.enrich(item)
        self.assertEqual(item["evidence_source"], "title")
        self.session.get.assert_not_called()

    def test_android_uses_content_encoded_without_html(self):
        item = self.fetched("Android Headlines", "A small summary", BODY)
        self.enrich(item)
        self.assertEqual(item["evidence_source"], "rss_fulltext")
        self.session.get.assert_not_called()

    def test_android_missing_fulltext_uses_description(self):
        item = self.fetched("Android Headlines", BODY, "")
        self.enrich(item)
        self.assertEqual(item["evidence_source"], "rss_summary")
        self.assertEqual(item["fetch_status"], "ok")
        self.session.get.assert_not_called()

    def test_phonearena_never_requests_html_or_claims_fulltext(self):
        item = self.fetched("PhoneArena", BODY, BODY)
        self.enrich(item)
        self.assertEqual(item["evidence_source"], "rss_summary")
        self.session.get.assert_not_called()

    def test_three_non_html_sources_can_fall_back_to_title(self):
        for source in ("Tech Advisor", "Android Headlines", "PhoneArena"):
            with self.subTest(source=source):
                item = self.fetched(source, "", "")
                self.enrich(item)
                self.assertEqual(item["evidence_source"], "title")
                self.assertTrue(item["provisional"])
        self.session.get.assert_not_called()

    def test_source_block_circuit_breaker_and_request_cap(self):
        first, second = self.fetched("Notebookcheck"), self.fetched("Notebookcheck")
        second["norm_url"] += "-second"
        self.session.get.return_value = response(403)
        result = analysis.enrich_articles([first, second], self.config, self.session, now=NOW)
        self.assertEqual(result["html_requests"], 1)
        self.assertEqual(second["evidence_source"], "rss_summary")

    def test_successful_body_is_not_downgraded_on_next_discovery(self):
        item = self.fetched("Notebookcheck", BODY)
        with patch.object(analysis, "extract_body", return_value=(BODY, "ok")):
            self.enrich(item)
        before = copy.deepcopy(item)
        item.update(_rss_fulltext="", _rss_summary=digest.clean_text(BODY, max_len=0))
        self.enrich(item)
        self.assertEqual(item, before)
        self.assertEqual(self.session.get.call_count, 1)

    def test_retry_not_due_does_not_change_cache(self):
        item = self.fetched("Notebookcheck", BODY)
        self.session.get.return_value = response(403)
        self.enrich(item)
        before = copy.deepcopy(item)
        item.update(_rss_fulltext="", _rss_summary=digest.clean_text(BODY, max_len=0))
        self.enrich(item)
        self.assertEqual(item, before)
        self.assertEqual(self.session.get.call_count, 1)

    def test_retry_ends_after_four_attempts_and_expires_after_window(self):
        item = article()
        analysis.migrate_legacy(item)
        item["retry"] = {"attempts": 4, "exhausted": True}
        self.enrich(item)
        self.session.get.assert_not_called()
        item["date"] = (NOW - timedelta(days=8)).date().isoformat()
        self.enrich(item)
        self.assertNotIn("retry", item)

    def test_retry_backoff_and_terminal_state_are_bounded(self):
        item = self.fetched("Notebookcheck", BODY)
        self.session.get.return_value = response(403)
        now = NOW
        for index, hours in enumerate((12, 24, 72), start=1):
            analysis.enrich_articles([item], self.config, self.session, now=now)
            self.assertEqual(item["retry"]["attempts"], index)
            self.assertEqual(datetime.fromisoformat(item["retry"]["next_at"]), now + timedelta(hours=hours))
            now += timedelta(hours=hours + 1)
        analysis.enrich_articles([item], self.config, self.session, now=now)
        self.assertEqual(item["retry"]["attempts"], 4)
        self.assertTrue(item["retry"]["exhausted"])
        self.assertNotIn("next_at", item["retry"])
        before = copy.deepcopy(item)
        analysis.enrich_articles([item], self.config, self.session, now=now)
        self.assertEqual(item, before)
        self.assertEqual(self.session.get.call_count, 4)

    def test_html_budget_zero_still_classifies_rss(self):
        item = self.fetched("Notebookcheck", BODY)
        self.enrich(item, html_limit=0)
        self.assertEqual(item["evidence_source"], "rss_summary")
        self.session.get.assert_not_called()


class ClassificationTests(unittest.TestCase):
    def setUp(self):
        self.config = digest.ANALYSIS_CONFIG

    def test_required_leak_regressions(self):
        for source, title in (("Notebookcheck", YOGA), ("Tech Advisor", RAZR)):
            for evidence_source in ("article_html", "rss_fulltext", "rss_summary", "title"):
                with self.subTest(source=source, evidence=evidence_source):
                    result = analysis.analyze_article(article(source, title), title, evidence_source, self.config)
                    self.assertEqual((result["lifecycle"], result["product_stage"], result["event_type"]), ("new", "upcoming", "leak"))

    def test_evidence_at_most_two_180_character_excerpts(self):
        text = "\n".join("Lenovo Yoga tablet leaks " + "测😀试" * 150 + "." for _ in range(3))
        result = analysis.analyze_article(article(), text, "rss_fulltext", self.config)
        self.assertLessEqual(len(result["evidence"]), 2)
        self.assertTrue(all(len(quote) <= 180 for quote in result["evidence"]))
        self.assertGreater(len(result["evidence"]), 0)

    def test_short_or_title_evidence_stays_provisional(self):
        for source in ("article_html", "rss_fulltext", "rss_summary", "title"):
            self.assertTrue(analysis.analyze_article(article(), "Yoga leaks.", source, self.config)["provisional"])

    def test_negated_launch_is_not_asserted_as_new(self):
        result = analysis.analyze_article(article(title="Lenovo tablet will not launch this year"), "", "title", self.config)
        self.assertEqual(result["product_stage"], "unknown")
        self.assertTrue(result["provisional"])

    def test_unrelated_body_launch_does_not_upgrade_existing_subject(self):
        result = analysis.analyze_article(article(title="Lenovo Yoga tablet battery details"), "Samsung Galaxy S99 launches in a new region.", "article_html", self.config)
        self.assertEqual(result["lifecycle"], "old")
        self.assertEqual(result["product_stage"], "unknown")

    def test_software_subject_remains_other(self):
        result = analysis.analyze_article(article(title="OpenAI launches new software"), "", "title", self.config)
        self.assertEqual(result["lifecycle"], "other")

    def test_legacy_migration_preserves_favorite_key_and_old_class(self):
        item = article()
        before = copy.deepcopy(item)
        analysis.migrate_legacy(item)
        self.assertEqual(item["norm_url"], before["norm_url"])
        self.assertEqual(item["title_zh"], before["title_zh"])
        self.assertEqual(item["lifecycle"], "old")
        self.assertEqual(item["evidence_source"], "legacy_rule")
        self.assertTrue(item["provisional"])
        self.assertEqual(digest.norm_url(" HTTPS://Example.org/Article-A/ "), before["norm_url"])

    def test_challenge_html_is_blocked(self):
        self.assertEqual(analysis.extract_body('<html><title>Just a moment...</title></html>', self.config), ("", "blocked"))

    def test_article_body_is_extracted_without_navigation(self):
        content = ('<html><head><title>Yoga tablet</title></head><body><nav>Navigation menu</nav>'
                   '<article><h1>Lenovo Yoga tablet</h1><p>' + BODY + '</p></article></body></html>')
        body, status = analysis.extract_body(content, self.config)
        self.assertEqual(status, "ok")
        self.assertIn("Lenovo Yoga", body)
        self.assertNotIn("Navigation menu", body)

    def test_render_escapes_untrusted_short_evidence(self):
        item = article()
        analysis.migrate_legacy(item)
        item["evidence"] = ['<script>alert("x")</script>']
        rendered = digest.render_evidence(item)
        self.assertNotIn("<script>", rendered)
        self.assertIn("&lt;script&gt;", rendered)
        self.assertNotIn(" open", rendered)

    def test_stage_badge_is_not_masked_by_provisional_flag(self):
        for stage, label in self.config["stage_labels"].items():
            for provisional in (True, False):
                with self.subTest(stage=stage, provisional=provisional):
                    item = article()
                    analysis.migrate_legacy(item)
                    item.update(product_stage=stage, provisional=provisional)
                    rendered = BeautifulSoup(digest.render_evidence(item), "html.parser")
                    badge = rendered.select_one(".ev-summary .ev-stage")
                    self.assertEqual(badge.get_text(strip=True), label)
                    self.assertIn("ev-stage-" + stage, badge["class"])
                    self.assertIsNone(rendered.select_one(".ev-prov"))
                    self.assertEqual(digest.evidence_data(item)["provisional"], provisional)

    def test_missing_or_invalid_stage_never_infers_release_from_old_lifecycle(self):
        for stage in (None, "", "invalid-stage", ["upcoming"]):
            with self.subTest(stage=stage):
                item = article()
                item.update(lifecycle="new", product_stage=stage)
                rendered = BeautifulSoup(digest.render_evidence(item), "html.parser")
                self.assertEqual(rendered.select_one(".ev-summary .ev-stage").get_text(strip=True), "尚待确认")
                self.assertEqual(item["product_stage"], stage)


class PipelineTests(unittest.TestCase):
    def run_main(self, cache, version, output, dry=False):
        argv = ["update_digest.py", "--cache-file", str(cache), "--version-file", str(version), "--output", str(output), "--analysis-limit", "0"]
        if dry:
            argv.append("--dry-run")
        with patch.object(sys, "argv", argv), redirect_stdout(io.StringIO()):
            self.assertEqual(digest.main(), 0)

    def test_identical_second_update_changes_no_file_or_version(self):
        with tempfile.TemporaryDirectory() as directory:
            cache, version, output = [Path(directory) / name for name in ("cache.json", "version.txt", "index.html")]
            cache.write_text(json.dumps({"schema_version": 1, "last_updated": NOW.isoformat(), "items": [article()], "clusters": []}), encoding="utf-8")
            version.write_text("18\n", encoding="utf-8")
            # All four feeds are deterministic; Notebookcheck HTML is disabled by CLI cap.
            with patch.object(digest.requests, "get", return_value=response(content=feed(description=BODY))), patch.dict("os.environ", {"GEMINI_API_KEY": ""}):
                self.run_main(cache, version, output)
                first = [path.read_bytes() for path in (cache, version, output)]
                self.run_main(cache, version, output)
                second = [path.read_bytes() for path in (cache, version, output)]
            self.assertEqual(first, second)
            self.assertEqual(version.read_text().strip(), "18.1")
            self.assertNotIn("_rss_", cache.read_text(encoding="utf-8"))

    def test_dry_run_never_networks_or_writes_cache_or_version(self):
        with tempfile.TemporaryDirectory() as directory:
            cache, version, output = [Path(directory) / name for name in ("cache.json", "version.txt", "index.html")]
            cache.write_text(json.dumps({"schema_version": 1, "last_updated": NOW.isoformat(), "items": [article()], "clusters": []}), encoding="utf-8")
            version.write_text("18\n", encoding="utf-8")
            before = cache.read_bytes(), version.read_bytes()
            with patch.object(digest.requests, "get", side_effect=AssertionError("Network is forbidden")):
                self.run_main(cache, version, output, dry=True)
            self.assertEqual(before, (cache.read_bytes(), version.read_bytes()))
            self.assertIn('ev-src-legacy_rule', output.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
