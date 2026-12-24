import copy
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import sys
import tempfile
from unittest import TestCase
from unittest.mock import Mock, patch

from test_phase1 import article, NOW, response
import article_analysis as analysis
import update_digest as digest
from product_registry import ProductRegistry, extract_models, extract_specs, extract_timing, load_product_config, make_model, model_matches, product_id, render_products


def candidate(title="Samsung Galaxy S27 Ultra launches", url="https://example.org/a"):
    item = article(title=title)
    item.update(url=url, norm_url=digest.norm_url(url), product_stage="just_released", evidence_source="article_html", evidence=[], event_type="launch", provisional=False, reason_zh="测试")
    return item


class ModelTests(TestCase):
    def setUp(self):
        self.config = load_product_config()

    def models(self, title, text=""):
        return extract_models(candidate(title), text or title, self.config)

    def test_duplicates_canonicalize_without_merging_variants(self):
        first = self.models("Edifier WH950NB Pro launches")[0]
        second = self.models("Edifier WH950NBPro launches")[0]
        self.assertEqual(first["id"], second["id"])
        variants = self.models("Samsung Galaxy S27, Galaxy S27 Plus and Galaxy S27 Ultra launch")
        self.assertEqual(len({p["id"] for p in variants}), 3)
        self.assertNotEqual(product_id("Samsung", "Galaxy S27+"), product_id("Samsung", "Galaxy S27"))
        for name in ("iPhone Duo", "iPhone 18 Pro"):
            self.assertFalse(model_matches(make_model("Apple", name, self.config), name + " Max"))
        self.assertFalse(model_matches(make_model("Apple", "iPhone Duo", self.config), "iPhone Duo 2"))

    def test_competitor_and_chip_are_not_subjects(self):
        models = self.models("Motorola Razr Flex: Leaks and rumours for Moto's iPhone Duo competitor")
        self.assertEqual([m["model"] for m in models], ["Razr Flex"])
        models = self.models("Samsung Galaxy S27 Ultra with Exynos 2700 launches")
        self.assertEqual([m["model"] for m in models], ["Galaxy S27 Ultra"])

    def test_generic_model_does_not_invent_a_name(self):
        self.assertEqual(self.models("Lenovo Yoga foldable tablet leaks with Windows support and 11.6-inch display"), [])
        self.assertEqual(self.models("OnePlus launches a 9000 mAh battery phone"), [])

    def test_body_resolves_generic_headline(self):
        models = self.models("New custom tablet launches with 11-inch display", "Positivo has launched the Vision Tab 11 Harry Potter Edition with an 11-inch display.")
        self.assertEqual(models[0]["name"], "Positivo Vision Tab 11 Harry Potter Edition")

    def test_old_model_intro_yields_successor(self):
        models = self.models("Oppo launches mid-range phone", "The Oppo Reno 16 F was released globally in July 2026. Now the company has introduced its successor, the Reno 17 F, in Indonesia.")
        self.assertEqual([m["model"] for m in models], ["Reno 17 F"])

    def test_generic_headline_does_not_pick_comparison_product(self):
        models = self.models("Large Android tablet announced", "Blackview has listed the Mega 10 on its official website.\nLike the Teclast ArtPad announced in August, the Mega 10 uses a new processor.")
        self.assertEqual([m["name"] for m in models], ["Blackview Mega 10"])

    def test_after_launching_clause_excludes_previous_models(self):
        models = self.models("Lenovo unveils new Legion keyboard", "After launching the Legion R7 RT75 and Legion R9 68 in China earlier this year, the company has now unveiled the Legion K7 98 MKB.")
        self.assertEqual([m["model"] for m in models], ["Legion K7 98 MKB"])

    def test_series_preamble_does_not_select_a_different_variant(self):
        models = self.models("Xiaomi launches an entry-level phone", "Xiaomi has introduced the Redmi Note 18 series, including the Redmi Note 18 Pro Max.\nThe Redmi Note 18 packs an 8,888mAh battery, a jump over the predecessor.")
        self.assertEqual([m["model"] for m in models], ["Redmi Note 18"])

    def test_generic_title_resolves_main_model_before_recap(self):
        models = self.models("LG's new 45-inch OLED monitor", "LG has announced plans to unveil a monitor.\nThe new UltraGear evo 45GX950C pairs a new panel with new technology.\nTo recap, the 45GX950B introduced AI in 2026.")
        self.assertEqual([m["model"] for m in models], ["45GX950C"])

    def test_tablet_comparison_is_not_a_second_product(self):
        models = self.models("Lenovo teases compact 5G tablet", "The Erazer Y800 features an 8.8-inch display, just like the Lenovo Legion Tab Gen 5 we reviewed.")
        self.assertEqual([m["model"] for m in models], ["Erazer Y800"])

    def test_brand_in_previous_sentence_resolves_model(self):
        models = self.models("Rugged Android tablet goes official", "Ulefone makes rugged devices. The brand's latest offering, the Armor Pad 4, dropped this month.\nThe Samsung Galaxy Tab S10 FE was released earlier.")
        self.assertEqual([m['name'] for m in models],['Ulefone Armor Pad 4'])

    def test_trailing_older_launch_clause_is_not_a_subject(self):
        models = self.models('OnePlus launches gaming phone','OnePlus has launched the Turbo 7 alongside the Turbo 7 Pro, less than a year after introducing the Turbo 6.')
        self.assertEqual([m['model'] for m in models],['Turbo 7','Turbo 7 Pro'])

    def test_multi_monitor_article_keeps_distinct_subjects(self):
        models = self.models('Asus unveils three OLED gaming monitors','The Asus PG32UCDN reaches 360 Hz.\nThe Asus XG32UCDMG reaches 240 Hz.\nUnlike the other models, the Asus PG27AQWPR-W uses a WOLED panel.')
        self.assertEqual([m['model'] for m in models],['PG32UCDN','XG32UCDMG','PG27AQWPR-W'])


class FactTests(TestCase):
    def setUp(self):
        self.config = load_product_config()
        self.model = make_model("Google", "Pixel 11a", self.config)

    def test_month_forecast_does_not_guess_day_or_year(self):
        facts = extract_timing(self.model, {"date":"2026-12-23"}, "Google Pixel 11a is expected to launch in March 2027.", digest.ANALYSIS_CONFIG)
        self.assertEqual(facts[0]["value"], "预计2027年3月发布")
        facts = extract_timing(self.model, {"date":"2026-12-23"}, "Google Pixel 11a could launch in March.", digest.ANALYSIS_CONFIG)
        self.assertEqual(facts[0]["value"], "预计3月（年份未注明）发布")

    def test_article_date_and_competitor_are_not_release_dates(self):
        self.assertEqual(extract_timing(self.model, {"date":"2026-12-23"}, "Published on December 23, 2026. Galaxy S27 launches in March 2027.", digest.ANALYSIS_CONFIG), [])

    def test_partial_actual_date_stays_partial(self):
        facts = extract_timing(self.model, {"date":"2026-12-23"}, "Google Pixel 11a was unveiled on December 21.", digest.ANALYSIS_CONFIG)
        self.assertEqual(facts[0]["value"], "12月21日（年份未注明）")

    def test_modal_may_is_not_the_month_of_may(self):
        self.assertEqual(extract_timing(self.model, {"date":"2026-12-23"}, "Google Pixel 11a may get a global release.", digest.ANALYSIS_CONFIG), [])
        facts = extract_timing(self.model, {"date":"2026-12-23"}, "Google Pixel 11a may launch in May 2027.", digest.ANALYSIS_CONFIG)
        self.assertEqual(facts[0]["value"], "预计2027年5月发布")

    def test_past_launch_with_later_modal_is_not_forecast(self):
        facts = extract_timing(self.model, {"date":"2026-12-23"}, "Google Pixel 11a launched on October 23, so day one buyers might have missed the window.", digest.ANALYSIS_CONFIG)
        self.assertEqual(facts[0]["value"], "10月23日（年份未注明）")
        self.assertFalse(any(f["estimated"] for f in facts))

    def test_set_to_unveil_is_always_an_estimate(self):
        facts = extract_timing(self.model, {"date":"2026-12-23"}, "Google Pixel 11a is set to be unveiled on December 22, 2026.", digest.ANALYSIS_CONFIG)
        self.assertTrue(facts)
        self.assertTrue(all(f["estimated"] for f in facts))

    def test_invalid_forecast_date_is_omitted(self):
        self.assertEqual(extract_timing(self.model, {"date":"2026-12-23"}, "Google Pixel 11a is expected to launch on February 30, 2027.", digest.ANALYSIS_CONFIG), [])

    def test_screen_body_and_non_device_measurements(self):
        facts = extract_specs('The phone has a 6.7-inch OLED display and measures 160 × 75 × 8.2 mm.\nA 26 mm camera lens and 40 mm driver are used.')
        self.assertEqual({f["value"] for f in facts}, {"6.7 英寸", "160 × 75 × 8.2 mm"})
        self.assertTrue(all(len(f["evidence"]) <= 180 for f in facts))

    def test_official_multiline_foldable_dimensions(self):
        text = 'Open\nWidth:\n6.48 inches (164.6 mm)\nHeight:\n4.64 inches (117.8 mm)\nDepth:\n0.21 inch (5.2 mm)\nInner display\n7.6-inch OLED folding display\nOuter display\n5.4-inch OLED display'
        facts = {(f['kind'], f['value']) for f in extract_specs(text)}
        self.assertIn(('展开','164.6 × 117.8 × 5.2 mm'),facts)
        self.assertIn(('内屏','7.6 英寸'),facts)
        self.assertIn(('外屏','5.4 英寸'),facts)

    def test_reverse_screen_sentence_does_not_borrow_next_screen_label(self):
        facts = {(f['kind'],f['value']) for f in extract_specs('Leaks put the cover screen at 4.97 inches and the inner screen at 6.92 inches.')}
        self.assertEqual(facts,{('外屏','4.97 英寸'),('内屏','6.92 英寸')})

    def test_multi_model_specs_do_not_cross(self):
        registry = ProductRegistry(analysis_config=digest.ANALYSIS_CONFIG)
        item = candidate("Samsung Galaxy S27 and Galaxy S27 Ultra launch")
        registry.observe(item, "Galaxy S27 has a 6.2-inch OLED screen; Galaxy S27 Ultra has a 6.9-inch display.", "article_html", complete=True)
        products = {p["model"]:p for p in registry.build([item])["products"]}
        self.assertEqual([f["value"] for f in products["Galaxy S27"]["specs"]], ["6.2 英寸"])
        self.assertEqual([f["value"] for f in products["Galaxy S27 Ultra"]["specs"]], ["6.9 英寸"])

    def test_competitor_in_same_paragraph_cannot_donate_screen(self):
        registry = ProductRegistry()
        item = candidate('Anbernic RG47G1 leaks')
        registry.observe(item, 'Anbernic RG47G1 may launch soon. Anbernic RG46G0 has a 4.7-inch screen.\nThe device has a 4.7-inch panel.', 'article_html', complete=True)
        product = registry.build([item])['products'][0]
        self.assertEqual(product['specs'],[])


class RegistryTests(TestCase):
    def test_same_model_one_row_multiple_sources_and_idempotence(self):
        registry = ProductRegistry(analysis_config=digest.ANALYSIS_CONFIG)
        items = [candidate("Edifier WH950NB Pro launches", "https://example.org/a"), candidate("Edifier WH950NBPro launches", "https://example.org/b")]
        for item in items:
            registry.observe(item, item["title_en"], "rss_summary")
        store = registry.build(items)
        self.assertEqual(len(store["products"]), 1)
        self.assertEqual(len(store["products"][0]["discoveries"]), 2)
        rerun = ProductRegistry(copy.deepcopy(store), analysis_config=digest.ANALYSIS_CONFIG)
        rerun.seed(items)
        rerun.build(items)
        self.assertFalse(rerun.changed())

    def test_full_observation_survives_seed_and_rolls_with_article_window(self):
        registry = ProductRegistry(analysis_config=digest.ANALYSIS_CONFIG)
        item = candidate()
        registry.observe(item, "Samsung Galaxy S27 Ultra has a 6.9-inch screen.", "article_html", complete=True)
        registry.seed([item])
        self.assertTrue(registry.store["observations"][item["norm_url"]]["complete"])
        self.assertEqual(len(registry.build([item])["products"]), 1)
        self.assertEqual(registry.build([])["products"], [])
        self.assertEqual(registry.store["observations"], {})

    def test_new_rules_can_remove_a_previously_misidentified_model(self):
        item = candidate("iPhone Duo 2 leak hints at an iPhone 18 Pro-inspired upgrade")
        registry = ProductRegistry()
        registry.store['observations'][item['norm_url']] = {'rule_version':'outdated','models':[{},{}],'complete':True}
        registry.seed([item])
        self.assertEqual([m['model'] for m in registry.store['observations'][item['norm_url']]['models']],['iPhone Duo 2'])

    def test_official_verification_is_per_field_and_rejects_wrong_model(self):
        registry = ProductRegistry(analysis_config=digest.ANALYSIS_CONFIG)
        item = candidate("Apple iPhone Duo launches")
        registry.seed([item])
        session = Mock()
        session.get.return_value = response(content=b'<title>iPhone Duo 2 - Apple</title><main>6.9-inch screen</main>')
        registry.verify([item], session, limit=1, now=NOW)
        self.assertEqual(list(registry.store["verification"].values())[0]["status"], "model_mismatch")
        registry.store["verification"] = {}
        session.get.return_value = response(content=b'<title>iPhone Duo - Apple</title><main>7.6-inch OLED screen</main>')
        registry.verify([item], session, limit=1, now=NOW)
        product = registry.build([item])["products"][0]
        self.assertEqual(product["timing"], [])
        self.assertEqual(product["specs"][0]["source_type"], "official")
        calls = session.get.call_count
        registry.verify([item], session, limit=1, now=NOW)
        self.assertEqual(session.get.call_count, calls)

    def test_brand_hosts_and_redirects_checked(self):
        registry = ProductRegistry(analysis_config=digest.ANALYSIS_CONFIG)
        self.assertEqual(registry.official_url("Apple", "https://apple.com.attacker.example/p"), "")
        self.assertEqual(registry.official_url("Apple", "http://apple.com/p"), "")
        item = candidate("Apple iPhone Duo launches")
        registry.seed([item])
        session = Mock()
        session.get.return_value = Mock(status_code=302, headers={"Location":"https://attacker.example/p"})
        registry.verify([item], session, limit=1, now=NOW)
        self.assertEqual(session.get.call_count, 1)
        self.assertEqual(list(registry.store["verification"].values())[0]["status"], "error")

    def test_no_article_html_for_three_rss_only_sources(self):
        config = copy.deepcopy(digest.ANALYSIS_CONFIG)
        config["request_delay"] = 0
        session = Mock()
        for source in ("Tech Advisor", "Android Headlines", "PhoneArena"):
            item = candidate()
            item["source"] = source
            item["_rss_summary"] = item["title_en"]
            registry = ProductRegistry(analysis_config=config)
            analysis.enrich_articles([item], config, session, now=NOW, product_registry=registry)
        session.get.assert_not_called()

    def test_notebookcheck_backfills_registry_once(self):
        config = copy.deepcopy(digest.ANALYSIS_CONFIG)
        config["request_delay"] = 0
        item = candidate()
        item["analysis_meta"] = {"rule_version":config["rule_version"], "release_date_rule_version":config["release_dates"]["rule_version"]}
        session = Mock()
        session.get.return_value = response()
        registry = ProductRegistry(analysis_config=config)
        body = "Samsung Galaxy S27 Ultra launches with a 6.9-inch display. " * 10
        with patch.object(analysis, "extract_body", return_value=(body, "ok")):
            analysis.enrich_articles([item], config, session, now=NOW, product_registry=registry)
            analysis.enrich_articles([item], config, session, now=NOW, product_registry=registry)
        self.assertEqual(session.get.call_count, 1)

    def test_unresolved_models_and_html_are_safe(self):
        registry = ProductRegistry(analysis_config=digest.ANALYSIS_CONFIG)
        item = candidate("Unidentified foldable tablet leaks <script>evil()</script>")
        registry.seed([item])
        data = registry.build([item])
        self.assertEqual(len(data["unresolved"]), 1)
        self.assertNotIn('<script>', render_products(data))


class RegistryPipelineTests(TestCase):
    def test_product_only_change_commits_once_and_offline_never_writes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            cache, version, output, products = [root / filename for filename in ('cache.json','version.txt','index.html','products.json')]
            item = candidate()
            analysis.migrate_legacy(item)
            cache.write_text(json.dumps({'schema_version':2,'items':[item],'clusters':[],'last_updated':NOW.isoformat()}),encoding='utf-8')
            version.write_text('28\n',encoding='utf-8')
            argv = ['update_digest.py','--cache-file',str(cache),'--version-file',str(version),'--output',str(output),'--verification-limit','0']
            with patch.object(digest,'fetch_rss',return_value=([],None)), patch.object(digest,'enrich_articles',return_value={'changed':0,'html_requests':0}), redirect_stdout(io.StringIO()):
                with patch.object(sys,'argv',argv):
                    self.assertEqual(digest.main(),0)
                self.assertEqual(version.read_text().strip(),'28.1')
                self.assertTrue(products.exists())
                paths = [cache,version,products,output]
                first = [path.read_bytes() for path in paths]
                with patch.object(sys,'argv',argv):
                    self.assertEqual(digest.main(),0)
                self.assertEqual(first,[path.read_bytes() for path in paths])
                with patch.object(sys,'argv',argv+['--dry-run','--release-level','major']), patch.object(digest.requests,'Session',side_effect=AssertionError('Network during dry run')):
                    self.assertEqual(digest.main(),0)
                self.assertEqual(first,[path.read_bytes() for path in paths])
