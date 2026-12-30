from copy import deepcopy
from contextlib import redirect_stdout
import csv
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
from unittest import TestCase
from unittest.mock import patch

from bs4 import BeautifulSoup
from test_new_products import item
from import_verified_products import merge_review
import new_products as models
import product_coverage
import update_digest as digest

ROOT=Path(__file__).resolve().parents[1]
REVIEW=json.loads((ROOT/'data/imports/new_products_verified_v29.json').read_text(encoding='utf-8'))
BASELINE=json.loads((ROOT/'tests/fixtures/v29_3_product_ids.json').read_text(encoding='utf-8'))
MERGES=[('Oppo Reno 17 F','Oppo Reno 17 F 5G'),('Motorola Razr Flex','Motorola Razr Flex 27')]


def imported():
    return merge_review({'schema_version':1,'products':{}},REVIEW,BASELINE,digest.CAT_NAME_MAP,MERGES)


class VerifiedImportTests(TestCase):
    def test_all_45_records_match_and_preserve_review_fields_and_links(self):
        result=imported();by_name={r['name']:r for r in result['products'].values()}
        self.assertEqual(len(result['products']),45)
        self.assertEqual(result['schema_version'],2)
        self.assertEqual(result['external_review']['imported_rows'],45)
        fields=('release_region','stage_time','dimensions_screen','us_opportunity','preferred_accessories','dev_advice','verification_status','suggested_category','duplicate_or_note','is_new_hardware')
        for original in REVIEW['products']:
            row=by_name[original['model_name']]
            for field in fields:
                self.assertEqual(row[field],original[field],(original['model_name'],field))
            self.assertEqual(row['verification_sources'],original['verify_links'])

    def test_archived_review_matches_original_import_checksum(self):
        report=json.loads((ROOT/'docs/V29_4_COVERAGE.json').read_text(encoding='utf-8'))
        self.assertEqual(hashlib.sha256((ROOT/'data/imports/new_products_verified_v29.json').read_bytes()).hexdigest(),report['source_sha256'])

    def test_all_seven_stage_corrections_are_imported_including_excluded_soc(self):
        rows={r['name']:r for r in imported()['products'].values()}
        self.assertEqual(len(REVIEW['stage_corrections']),7)
        for correction in REVIEW['stage_corrections']:
            self.assertEqual(models.record_stage(rows[correction['model_name']]),{'即将发布':'upcoming','刚刚发布':'just_released'}[correction['to']])
        table=models.build_products([],imported(),digest.CAT_NAME_MAP)['products']
        stages={p['name']:p['stage'] for p in table}
        for name in ('Blurams HelioCam 360 4G LTE','LG 45GX950C','Oppo Reno 17 F 5G','Samsung Galaxy S27','Samsung Galaxy Watch 10'):
            self.assertEqual(stages[name],'upcoming')
        self.assertEqual(stages['Honor X90 Pro Max'],'just_released')
        self.assertNotIn('Samsung Exynos 2700',stages)

    def test_all_eight_suggested_category_corrections_are_applied(self):
        by_name={r['name']:r for r in imported()['products'].values()}
        changed=[r for r in REVIEW['products'] if r['category']!=r['suggested_category'] and r['is_new_hardware']]
        self.assertEqual(len(changed),8)
        for row in changed:
            self.assertEqual(digest.CAT_NAME_MAP[by_name[row['model_name']]['category']],row['suggested_category'])

    def test_exact_match_rejects_unknown_name_instead_of_guessing(self):
        data=deepcopy(REVIEW);data['products'][0]['model_name']='Unrecognized very similar product'
        with self.assertRaisesRegex(ValueError,'Unmatched'):
            merge_review({'products':{}},data,BASELINE,digest.CAT_NAME_MAP)

    def test_repeat_import_keeps_distinct_source_rows_after_alias_resolution(self):
        first=imported()
        second=merge_review(first,REVIEW,BASELINE,digest.CAT_NAME_MAP,MERGES)
        self.assertEqual(second,first)
        self.assertEqual(second['products']['motorola:razrflex']['name'],'Motorola Razr Flex')
        self.assertEqual(second['products']['motorola:razrflex27']['name'],'Motorola Razr Flex 27')

    def test_bad_verification_link_is_not_silently_imported(self):
        data=deepcopy(REVIEW);data['products'][0]['verify_links'][0]['url']='javascript:alert(1)'
        with self.assertRaisesRegex(ValueError,'Invalid verification URL'):
            merge_review({'products':{}},data,BASELINE,digest.CAT_NAME_MAP)

    def test_import_does_not_mutate_inputs_or_discard_unmentioned_manual_fields(self):
        existing={'products':{'apple:iphoneduo':{'name':'Apple iPhone Duo','manual_note':'keep this','release_date':'2026-09-09'}}}
        before=deepcopy(existing);review=deepcopy(REVIEW)
        result=merge_review(existing,review,BASELINE,digest.CAT_NAME_MAP,MERGES)
        self.assertEqual(existing,before);self.assertEqual(review,REVIEW)
        self.assertEqual(result['products']['apple:iphoneduo']['manual_note'],'keep this')
        self.assertEqual(result['products']['apple:iphoneduo']['release_date'],'2026-09-09')

    def test_explicit_duplicates_collapse_to_42_rows_and_union_sources(self):
        rows=[item('Oppo Reno 17 F launches',url='https://example.org/oppo-a'),item('Oppo Reno 17 F 5G launches',url='https://example.org/oppo-b'),item('Motorola Razr Flex leaks',url='https://example.org/moto-a'),item('Motorola Razr Flex 27 leaks',url='https://example.org/moto-b')]
        table=models.build_products(rows,imported(),digest.CAT_NAME_MAP)['products']
        self.assertEqual(len(table),42)
        by_name={p['name']:p for p in table}
        self.assertNotIn('Oppo Reno 17 F',by_name);self.assertNotIn('Motorola Razr Flex',by_name)
        self.assertEqual(len(by_name['Oppo Reno 17 F 5G']['sources']),2)
        self.assertEqual(len(by_name['Motorola Razr Flex 27']['sources']),2)
        self.assertIn('Motorola Razr X',by_name)
        original=next(p for p in REVIEW['products'] if p['model_name']=='Motorola Razr Flex')
        self.assertTrue({v['url'] for v in original['verify_links']} <= {v['url'] for v in by_name['Motorola Razr Flex 27']['verify_links']})

    def test_redirect_cycles_and_missing_targets_fail_clearly(self):
        for records in ({'a':{'merged_into':'b'},'b':{'merged_into':'a'}},{'a':{'merged_into':'missing'}}):
            with self.assertRaises(ValueError):models.curated_records(records)

    def test_component_is_excluded_only_from_model_table_not_regular_articles(self):
        rows=[item('Samsung Exynos 2700 launches'),item('Samsung Galaxy S27 launches',url='https://example.org/phone')]
        before=deepcopy(rows)
        table=models.build_products(rows,{'products':{}},digest.CAT_NAME_MAP)
        self.assertEqual([p['name'] for p in table['products']],['Samsung Galaxy S27'])
        self.assertEqual(rows,before)
        with tempfile.TemporaryDirectory() as directory:
            output=Path(directory)/'page.html'
            digest.render_html(rows,[],'29.4',output,model_table=table)
            soup=BeautifulSoup(output.read_text(encoding='utf-8'),'html.parser')
            articles=soup.select('section.cat-section:not(#history-favs-section) [data-lifecycle]')
            self.assertEqual(len(articles),2)
            self.assertTrue(any('Exynos' in article.get_text() for article in articles))
            self.assertNotIn('Exynos',soup.select_one('#nm-tbody').get_text())

    def test_early_rumor_specs_remain_labeled_and_never_become_verified(self):
        table=models.build_products([],imported(),digest.CAT_NAME_MAP)['products']
        row=next(p for p in table if p['name']=='Samsung Galaxy S27 Ultra')
        self.assertFalse(row['verified']);self.assertEqual(row['verification_label'],'早期传闻/待核验')
        self.assertIn('爆料',row['dimensions']);self.assertTrue(row['verify_links'])
        rendered=models.render_rows([row])
        self.assertIn('nm-spec-note',rendered);self.assertIn('未作为已确认',rendered)


class ReleaseRegionTests(TestCase):
    def record(self,region='中国',timing='2026-12-22 中国发布'):
        return {'products':{'samsung:galaxys27ultra':{'name':'Samsung Galaxy S27 Ultra','stage':'just_released','category':'cat-phone','stage_time':timing,'release_region':region}}}

    def build(self,overrides):
        return models.build_products([item()],overrides,digest.CAT_NAME_MAP)['products'][0]

    def test_existing_region_in_stage_time_is_not_appended_twice(self):
        row=self.build(self.record());soup=BeautifulSoup(models.render_rows([row]),'html.parser')
        self.assertEqual(soup.select('td')[2].get_text(' ',strip=True).count('中国'),1)
        self.assertFalse(soup.select('.nm-release-region'))
        self.assertEqual(row['timing'],'2026-12-22 中国发布')

    def test_reversed_global_region_tokens_do_not_duplicate(self):
        row=self.build(self.record('美国/全球（预计，未官宣）','预计 CES 2027 全球/美国亮相（未官宣）'))
        self.assertEqual(row['region_suffix'],'')
        self.assertEqual(row['release_region'],'美国/全球（预计，未官宣）')

    def test_region_is_rendered_if_not_already_in_time(self):
        row=self.build(self.record('日本','2026-12-18 发布'))
        soup=BeautifulSoup(models.render_rows([row]),'html.parser')
        self.assertEqual(soup.select_one('.nm-release-region').get_text(),'日本')

    def test_partial_region_only_adds_the_missing_place(self):
        row=self.build(self.record('美国/全球（预计，未官宣）','预计 2027-01-06 CES 全球发布（爆料未官宣）'))
        soup=BeautifulSoup(models.render_rows([row]),'html.parser')
        text=soup.select('td')[2].get_text(' ',strip=True)
        self.assertEqual(text.count('全球'),1);self.assertEqual(text.count('美国'),1)
        self.assertEqual(row['csv_cells'][-1],'美国/全球（预计，未官宣）')

    def test_missing_region_is_explicit_and_never_inferred_from_article_usa_tag(self):
        record=self.record();del record['products']['samsung:galaxys27ultra']['release_region']
        row=self.build(record)
        self.assertEqual(row['release_region'],'发布地区未注明')
        self.assertIn('发布地区未注明',models.render_rows([row]))

    def test_full_region_qualifiers_survive_in_tenth_csv_column(self):
        region='中国（海外/美国未定）';row=self.build(self.record(region))
        data=list(csv.reader(io.StringIO(models.export_csv([row]).lstrip('\ufeff'))))
        self.assertEqual(data[0][-1],'发布地区');self.assertEqual(len(data[0]),10)
        self.assertEqual(data[1][-1],region);self.assertEqual(data[1][2].count('中国'),1)

    def test_build_never_mutates_region_or_imported_fields(self):
        record=self.record('巴西（国际/美国未定）');before=deepcopy(record)
        self.build(record);self.build(record)
        self.assertEqual(record,before)

    def test_maintained_time_with_unknown_note_does_not_append_another(self):
        text='早期传闻：规格与设计已泄露（发布时间与地区未注明）'
        record=self.record('发布地区未注明',text)
        row=self.build(record)
        self.assertEqual(text,row['timing']);self.assertEqual(row['region_suffix'],'')
        self.assertEqual(record['products']['samsung:galaxys27ultra']['stage_time'],text)
        dated=self.build(self.record('发布地区未注明','预计 January 6（原文未注明年份）'))
        self.assertNotIn(models.UNKNOWN_TIME,dated['timing'])

    def test_scheduled_refresh_preserves_region_and_imported_review_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);cache=root/'cache.json';version=root/'version.txt';review=root/'new_products.json';output=root/'index.html'
            cache.write_text(json.dumps({'schema_version':2,'items':[item()],'clusters':[]}),encoding='utf-8')
            version.write_text('29.3\n',encoding='utf-8');review.write_text(json.dumps(self.record('中国（海外/美国未定）'),ensure_ascii=False,indent=3),encoding='utf-8')
            original=review.read_bytes()
            argv=['update_digest.py','--cache-file',str(cache),'--version-file',str(version),'--new-products-file',str(review),'--output',str(output),'--release-level','minor']
            def refresh(rows,*args,**kwargs):
                rows[0]['region']='美国';rows[0]['summary']='Automated feed refresh must not replace curated release geography.'
                return {'changed':1,'html_requests':0}
            fresh=item(url='https://example.org/fresh-regional-report')
            with patch.object(sys,'argv',argv),patch.object(digest,'fetch_rss',return_value=([fresh],None)),patch.object(digest,'enrich_articles',side_effect=refresh),redirect_stdout(io.StringIO()):
                self.assertEqual(digest.main(),0)
            self.assertEqual(review.read_bytes(),original)
            self.assertEqual(version.read_text().strip(),'29.4')
            text=output.read_text(encoding='utf-8')
            self.assertIn('中国（海外/美国未定）',text)


class CoverageTests(TestCase):
    def test_date_only_news_and_trade_records_are_not_release_windows(self):
        self.assertTrue(product_coverage.time_reference('2026-12-21 现身贸易记录（发布时间未定）'))
        self.assertFalse(product_coverage.release_window('2026-12-21 现身贸易记录（发布时间未定）'))
        self.assertTrue(product_coverage.release_window('预计 2027 Q1 发布（未官宣）'))
        self.assertTrue(product_coverage.time_reference('发布：12月21日（原文未注明年份）'))

    def test_no_screen_form_is_a_clue_but_battery_alone_is_not(self):
        self.assertTrue(product_coverage.specs_or_form('无屏幕（头戴式无线降噪耳机）；三围暂无可靠数据'))
        self.assertTrue(product_coverage.specs_or_form('165Hz 高刷屏，三围暂无可靠数据'))
        self.assertFalse(product_coverage.specs_or_form('电池 ~240mAh；三围与屏幕尺寸暂无可靠数据'))
        self.assertFalse(product_coverage.specs_or_form('暂无可靠整机尺寸'))
