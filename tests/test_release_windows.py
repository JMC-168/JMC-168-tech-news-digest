from unittest import TestCase

from test_new_products import item
import new_products as products
import update_digest as digest
from model_extraction import make_model
from release_dates import extract_release_date, extract_timing_clues, release_signals
import json


class WindowTests(TestCase):
    def setUp(self):
        self.config=digest.ANALYSIS_CONFIG
        model_config=json.loads(products.MODEL_CONFIG_PATH.read_text(encoding='utf-8'))
        self.model=make_model('Samsung','Galaxy S27 Ultra',model_config)
        self.item=item('Samsung Galaxy S27 Ultra leaks',product_stage='upcoming',event_type='leak',date='2026-12-21')

    def parse(self,text):
        return extract_timing_clues(self.item,text,'rss_summary',self.config,self.model)

    def test_english_month_days_and_abbreviations_keep_missing_year(self):
        for raw,expected in [('January 6','1月6日'),('Jan 6','1月6日'),('Dec 22','12月22日'),('December 22','12月22日')]:
            with self.subTest(raw=raw):
                clues=self.parse('Samsung Galaxy S27 Ultra is expected to launch on '+raw+'.')
                self.assertEqual(len(clues),1)
                self.assertIn(expected+'（原文未注明年份）',clues[0]['text'])
                self.assertIn('预计',clues[0]['text'])
                self.assertNotIn('2026',clues[0]['text'])
                self.assertNotIn('2027',clues[0]['text'])
                self.assertTrue(clues[0]['estimated'])

    def test_full_english_date_is_estimated_with_rumor_label(self):
        clues=self.parse('Samsung Galaxy S27 Ultra is expected to launch on Jan 6, 2027.')
        self.assertEqual(clues[0]['text'],'预计 2027-01-06（爆料）')

    def test_confirmed_january_month_day_still_uses_old_date_contract(self):
        row=item(date='2027-01-08')
        info=extract_release_date(row,'Samsung Galaxy S27 Ultra was unveiled on January 6.','rss_summary',self.config)
        self.assertEqual(info['release_month_day'],'01-06')
        self.assertEqual(info['release_date'],'')

    def test_ces_and_mwc_are_windows_not_invented_calendar_dates(self):
        for event in ('CES 2027','MWC 2027'):
            clues=self.parse('Samsung Galaxy S27 Ultra is expected to debut at '+event+'.')
            self.assertEqual(clues[0]['text'],'预计 '+event+'（未官宣）')
            self.assertNotIn('2027-01-',clues[0]['text'])

    def test_early_mid_and_late_year(self):
        for window in ('early 2027','mid 2027','late 2027'):
            self.assertEqual(self.parse('Samsung Galaxy S27 Ultra is expected to launch in '+window+'.')[0]['text'],'预计 '+window+'（未官宣）')

    def test_all_quarters_and_ranges(self):
        for number in range(1,5):
            self.assertEqual(self.parse(f'Samsung Galaxy S27 Ultra is expected to launch in Q{number} 2027.')[0]['text'],f'预计 2027 Q{number}（未官宣）')
        self.assertEqual(self.parse('Samsung Galaxy S27 Ultra will launch in Q1–Q4 2027.')[0]['text'],'预计 2027 Q1–Q4（未官宣）')
        self.assertEqual(self.parse('Samsung Galaxy S27 Ultra will launch in 2027 Q1.')[0]['text'],'预计 2027 Q1（未官宣）')
        self.assertEqual(self.parse('Samsung Galaxy S27 Ultra will launch in Q4–Q1 2027.'),[])

    def test_after_chinese_new_year_preserves_unknown_year(self):
        clue=self.parse('Samsung Galaxy S27 Ultra is expected to launch after Chinese New Year.')[0]
        self.assertIn('春节后（原文未注明年份）',clue['text'])
        self.assertNotIn('2027',clue['text'])

    def test_invalid_dates_and_negative_claims_are_not_forecasts(self):
        for text in ('Samsung Galaxy S27 Ultra will launch on Feb 30, 2027.','Samsung Galaxy S27 Ultra will not launch at CES 2027.','Samsung Galaxy S27 Ultra has no plans to launch in Q1 2027.'):
            with self.subTest(text=text):self.assertEqual(self.parse(text),[])

    def test_unrelated_model_and_publication_dates_are_ignored(self):
        self.assertEqual(self.parse('Samsung Galaxy S27 Pro will launch in Q1 2027.'),[])
        self.assertEqual(self.parse('Published on January 6. The Samsung Galaxy S27 Ultra is expected soon.'),[])

    def test_preorder_opening_date_does_not_become_a_release_forecast(self):
        text='Pre-orders for the Samsung Galaxy S27 Ultra opened on December 11. Samsung Galaxy S27 Ultra is expected to launch on December 23.'
        clues=self.parse(text)
        self.assertEqual(len(clues),1)
        self.assertIn('12月23日',clues[0]['text'])

    def test_certification_date_in_same_sentence_is_not_release_day(self):
        clues=self.parse('Samsung Galaxy S27 Ultra passed certification on December 11, then will launch on January 6, 2027.')
        self.assertEqual([clue['text'] for clue in clues],['预计 2027-01-06（爆料）'])

    def test_official_schedule_does_not_mean_product_has_launched(self):
        row=dict(self.item,title_en='Samsung Galaxy S27 Ultra gets a launch date')
        text='Samsung has confirmed that Galaxy S27 Ultra will launch on January 6, 2027.'
        self.assertFalse(release_signals(row,text,self.model)['confirmed'])
        clue=extract_timing_clues(row,text,'rss_summary',self.config,self.model)[0]
        self.assertIn('预计',clue['text']);self.assertIn('官方预告',clue['text'])


class TableTimingRegressionTests(TestCase):
    def build(self,rows):
        return products.build_products(rows,{'products':{}},digest.CAT_NAME_MAP)['products']

    def test_no_timing_always_has_explicit_placeholder_in_html_and_csv(self):
        product=self.build([item()])[0]
        self.assertEqual(product['timing'],'发布时间暂未知')
        self.assertIn('发布时间暂未知',products.render_rows([product]))
        self.assertIn('发布时间暂未知',product['csv_cells'][2])

    def test_table_consumes_calendar_and_window_clues(self):
        for raw in ('January 6','Jan 6, 2027','CES 2027','early 2027','Q1 2027'):
            row=item('Samsung Galaxy S27 Ultra leaks',product_stage='upcoming',event_type='leak',summary='Samsung Galaxy S27 Ultra is expected to launch in '+raw+'.')
            with self.subTest(raw=raw):
                product=self.build([row])[0]
                self.assertIn('预计',product['timing'])
                self.assertNotEqual(product['timing'],products.UNKNOWN_TIME)

    def razr_sources(self):
        return [
            item("Even more Motorola Razr Flex 27 photos AND videos crop up online ahead of the foldable's launch",source='PhoneArena',url='https://example.org/a'),
            item("Motorola's compact iPhone Duo rival poses for real-life photos",url='https://example.org/b',summary='A Chinese reviewer has published photos of the Motorola Razr X, the Chinese version of the Razr Flex 27.',evidence=['Photos give us a look at the Motorola Razr Flex 27 when it launches.']),
            item('Motorola Razr Flex 27 makes a surprising chipset choice with an unannounced Snapdragon chip',url='https://example.org/c',product_stage='upcoming',event_type='leak')]

    def test_razr_three_prelaunch_sources_override_just_released(self):
        product=next(p for p in self.build(self.razr_sources()) if p['name']=='Motorola Razr Flex 27')
        self.assertEqual(len(product['sources']),3)
        self.assertEqual(product['stage'],'upcoming')
        self.assertIn('即将发布',product['csv_cells'][2])

    def test_actual_official_launch_can_override_old_leaks(self):
        rows=self.razr_sources()+[item('Motorola officially launched Razr Flex 27',url='https://example.org/official',summary='Motorola has officially launched the Razr Flex 27.',product_stage='just_released')]
        product=next(p for p in self.build(rows) if p['name']=='Motorola Razr Flex 27')
        self.assertEqual(product['stage'],'just_released')

    def test_announcing_a_launch_date_is_not_a_confirmed_release(self):
        rows=[item('Motorola Razr Flex 27 gets a launch date',summary='Motorola has announced the Razr Flex 27 launch date ahead of its official debut.',product_stage='upcoming',event_type='teaser')]
        self.assertEqual(self.build(rows)[0]['stage'],'upcoming')

    def test_apple_all_three_curated_dates_and_newsroom_source(self):
        data=products.build_products([],products.load_overrides(),digest.CAT_NAME_MAP)['products']
        apple=next(p for p in data if p['id']=='apple:iphoneduo')
        for day in ('2026-09-09','2026-10-16','2026-10-23'):
            self.assertIn(day,apple['timing'])
        self.assertTrue(any('apple.com/newsroom/2026/09/' in link['url'] for link in apple['verify_links']))
