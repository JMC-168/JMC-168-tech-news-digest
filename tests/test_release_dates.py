import copy
from datetime import datetime, timezone
from unittest import TestCase
from unittest.mock import Mock, patch

from bs4 import BeautifulSoup

# test_phase1 adds the scripts directory to sys.path during discovery.
from test_phase1 import article, response
import article_analysis as analysis
import update_digest as digest
from release_dates import attach_release_date, date_display, extract_release_date


class ReleaseDateTests(TestCase):
    def setUp(self):
        self.config = copy.deepcopy(digest.ANALYSIS_CONFIG)
        self.config["request_delay"] = 0
        self.item = article(title="Samsung Galaxy S26 launches with a new camera")
        self.item.update(date="2026-12-23", product_stage="just_released", evidence_source="article_html", evidence=[])

    def test_explicit_date_formats_and_provenance(self):
        for raw in ("December 22, 2026", "December 22,2026", "22 December 2026", "Dec. 22, 2026", "2026-12-22"):
            with self.subTest(raw=raw):
                result = extract_release_date(self.item, f"Samsung Galaxy S26 was unveiled on {raw}.", "article_html", self.config)
                self.assertEqual(result["release_date"], "2026-12-22")
                self.assertEqual(result["release_date_source"], "article_html")
                self.assertIn(raw, result["release_date_evidence"])

    def test_date_before_event_and_first_sale(self):
        result = extract_release_date(self.item, "On December 21, 2026, Samsung unveiled the Galaxy S26.", "rss_fulltext", self.config)
        self.assertEqual(result["release_date"], "2026-12-21")
        result = extract_release_date(self.item, "The Samsung Galaxy S26 first went on sale on 22 December 2026.", "rss_summary", self.config)
        self.assertEqual((result["release_date"], result["release_date_kind"]), ("2026-12-22", "first_sale"))
        self.item.update(result)
        self.assertIn("2026-12-22（首销）", BeautifulSoup(digest.render_evidence(self.item), "html.parser").select_one(".ev-release-date").get_text())

    def test_publication_date_is_never_a_fallback(self):
        for text in ("Samsung Galaxy S26 is now official.", "Published on December 23, 2026. Samsung Galaxy S26 was unveiled today.", "Samsung Galaxy S26 was unveiled. Updated on December 23, 2026.", "Samsung Galaxy S26 was unveiled Published on December 23, 2026.", "Samsung Galaxy S26 launches By Alex December 23, 2026.", "December 23, 2026 Samsung Galaxy S26 launches with a camera."):
            with self.subTest(text=text):
                self.assertEqual(extract_release_date(self.item, text, "article_html", self.config), {})

    def test_relative_invalid_or_future_dates_are_omitted(self):
        for raw in ("today", "yesterday", "2026-02-30", "2026-12-30", "December 30", "22/12/2026"):
            with self.subTest(raw=raw):
                self.assertEqual(extract_release_date(self.item, f"Samsung Galaxy S26 was unveiled on {raw}.", "article_html", self.config), {})

    def test_month_day_preserves_source_precision_without_inventing_year(self):
        for raw in ("December 22", "22 December", "Dec. 22"):
            with self.subTest(raw=raw):
                item = copy.deepcopy(self.item)
                attach_release_date(item, f"Samsung Galaxy S26 was unveiled on {raw}.", "article_html", self.config)
                self.assertEqual(item["release_date"], "")
                self.assertEqual(item["release_month_day"], "12-22")
                self.assertEqual(item["release_date_precision"], "month_day")
                self.assertEqual(date_display(item), "12月22日")
                rendered = BeautifulSoup(digest.render_evidence(item), "html.parser")
                badge = rendered.select_one(".ev-release-date")
                self.assertEqual(badge["data-month-day"], "12-22")
                self.assertFalse(badge.has_attr("datetime"))
                self.assertIn("原文未注明年份", rendered.get_text())

    def test_generic_tablet_headline_uses_primary_model_in_introduction(self):
        self.item["title_en"] = "Affordable 11-inch Android tablet launches"
        text = "Positivo has introduced the Vision Tab 11.\nPositivo released the Vision Tab 11 in Brazil on December 21."
        result = extract_release_date(self.item, text, "article_html", self.config)
        self.assertEqual(result["release_month_day"], "12-21")
        self.assertEqual(result["release_date"], "")
        other = "Positivo has introduced the Vision Tab 11. The Vision Tab 11 has a case.\nXiaomi released the Redmi Pad 2 Pro on December 21."
        self.assertEqual(extract_release_date(self.item, other, "article_html", self.config), {})

    def test_full_date_wins_only_when_partial_date_agrees(self):
        text = "Samsung Galaxy S26 was unveiled on December 22. Samsung Galaxy S26 was launched on December 22, 2026."
        result = extract_release_date(self.item, text, "article_html", self.config)
        self.assertEqual(result["release_date"], "2026-12-22")
        self.assertEqual(result["release_date_precision"], "day")
        self.assertEqual(extract_release_date(self.item, text.replace("December 22.", "December 21."), "article_html", self.config), {})

    def test_invalid_month_day_is_hidden(self):
        self.item.update(release_date="", release_date_precision="month_day", release_month_day="02-30", release_date_kind="launch", release_date_source="article_html", release_date_evidence="Explicit date")
        self.assertEqual(date_display(self.item), "")

    def test_future_launch_title_cannot_borrow_a_schedule_announcement_date(self):
        self.item["title_en"] = "Samsung Galaxy S26 gets a launch date"
        text = "Samsung announced the Galaxy S26 date on December 21."
        self.assertEqual(extract_release_date(self.item, text, "article_html", self.config), {})

    def test_named_model_title_does_not_inherit_intro_predecessor_alias(self):
        self.item["title_en"] = "Samsung Galaxy Watch 10 launches"
        text = "Samsung introduced the Galaxy Watch 9.\nSamsung released the Galaxy Watch 9 on December 21."
        self.assertEqual(extract_release_date(self.item, text, "article_html", self.config), {})

    def test_unrelated_product_comparison_deal_and_firmware_dates_are_omitted(self):
        cases = [
            "Samsung Galaxy S25 was unveiled on December 22, 2026.",
            "Unlike the Samsung Galaxy S26, the Galaxy S25 was unveiled on December 22, 2026.",
            "Samsung Galaxy S26 was released with an offer until December 22, 2026.",
            "Samsung Galaxy S26 launched a firmware update on December 22, 2026.",
            "Samsung Galaxy S26 was not launched on December 22, 2026.",
            "Samsung Galaxy S26 is scheduled to launch on December 22, 2026.",
        ]
        for text in cases:
            with self.subTest(text=text):
                self.assertEqual(extract_release_date(self.item, text, "article_html", self.config), {})

    def test_conflicting_dates_are_omitted(self):
        text = "Samsung Galaxy S26 was unveiled on December 21, 2026. Samsung Galaxy S26 was unveiled on December 22, 2026."
        self.assertEqual(extract_release_date(self.item, text, "article_html", self.config), {})

    def test_title_date_is_explicitly_sourced_as_title(self):
        self.item["title_en"] = "Samsung Galaxy S26 launched on December 22, 2026"
        result = extract_release_date(self.item, "", "rss_summary", self.config)
        self.assertEqual(result["release_date_source"], "title")

    def test_analyzer_saves_date_and_short_evidence(self):
        result = analysis.analyze_article(self.item, "Samsung Galaxy S26 was unveiled on December 22, 2026.", "article_html", self.config)
        self.assertEqual(result["product_stage"], "just_released")
        self.assertEqual(result["release_date"], "2026-12-22")
        self.assertTrue(all(len(quote) <= 180 for quote in result["evidence"]))
        self.assertLessEqual(len(result["evidence"]), 2)

    def test_ui_only_appends_a_supported_date_to_just_released(self):
        attach_release_date(self.item, "Samsung Galaxy S26 was unveiled on December 22, 2026.", "article_html", self.config)
        soup = BeautifulSoup(digest.render_evidence(self.item), "html.parser")
        self.assertEqual(soup.select_one(".ev-release-date")["datetime"], "2026-12-22")
        for stage in ("upcoming", "existing", "unknown"):
            self.item["product_stage"] = stage
            self.assertEqual(date_display(self.item), "")
            self.assertNotIn("ev-release-date", digest.render_evidence(self.item))
        self.item["product_stage"] = "just_released"
        self.item["release_date"] = "2026-02-30"
        self.assertEqual(date_display(self.item), "")

    def test_missing_date_renders_no_placeholder(self):
        rendered = BeautifulSoup(digest.render_evidence(self.item), "html.parser")
        self.assertEqual(rendered.select_one(".ev-summary .ev-stage").get_text(strip=True), "刚刚发布")
        self.assertIsNone(rendered.select_one(".ev-release-date"))

    def test_cached_body_can_backfill_date_once_without_changing_lifecycle(self):
        self.item.update(lifecycle="new", analysis_meta={"rule_version": self.config["rule_version"]})
        session = Mock()
        session.get.return_value = response()
        now = datetime(2026, 12, 23, tzinfo=timezone.utc)
        with patch.object(analysis, "extract_body", return_value=("Samsung Galaxy S26 was unveiled on December 22, 2026.", "ok")):
            analysis.enrich_articles([self.item], self.config, session, now=now)
        self.assertEqual(self.item["release_date"], "2026-12-22")
        self.assertEqual(self.item["lifecycle"], "new")
        before = copy.deepcopy(self.item)
        analysis.enrich_articles([self.item], self.config, session, now=now)
        self.assertEqual(self.item, before)
        self.assertEqual(session.get.call_count, 1)

    def test_missing_body_date_is_not_requested_every_run(self):
        self.item.update(lifecycle="new", analysis_meta={"rule_version": self.config["rule_version"]})
        session = Mock()
        session.get.return_value = response()
        now = datetime(2026, 12, 23, tzinfo=timezone.utc)
        with patch.object(analysis, "extract_body", return_value=("Samsung Galaxy S26 was unveiled today.", "ok")):
            analysis.enrich_articles([self.item], self.config, session, now=now)
        self.assertEqual(self.item["release_date"], "")
        before = copy.deepcopy(self.item)
        analysis.enrich_articles([self.item], self.config, session, now=now)
        self.assertEqual(self.item, before)
        self.assertEqual(session.get.call_count, 1)

    def test_retained_date_evidence_backfills_without_http(self):
        self.item.update(lifecycle="new", evidence=["Samsung Galaxy S26 was unveiled on December 22, 2026."], analysis_meta={"rule_version": self.config["rule_version"]})
        session = Mock()
        analysis.enrich_articles([self.item], self.config, session, now=datetime(2026, 12, 23, tzinfo=timezone.utc))
        self.assertEqual(self.item["release_date"], "2026-12-22")
        session.get.assert_not_called()

    def test_phonearena_explicit_date_still_never_requests_article_html(self):
        self.item.update(source="PhoneArena", evidence_source="rss_summary", _rss_summary="Samsung Galaxy S26 was unveiled on December 22, 2026.", _rss_fulltext="")
        session = Mock()
        analysis.enrich_articles([self.item], self.config, session, now=datetime(2026, 12, 23, tzinfo=timezone.utc))
        self.assertEqual(self.item["release_date"], "2026-12-22")
        self.assertEqual(self.item["release_date_source"], "rss_summary")
        session.get.assert_not_called()
