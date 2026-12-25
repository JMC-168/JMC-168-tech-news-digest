import copy
import csv
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import sys
import tempfile
from unittest import TestCase
from unittest.mock import patch

from bs4 import BeautifulSoup
from test_phase1 import article, NOW
import article_analysis as analysis
import new_products as models
import update_digest as digest


def item(title='Samsung Galaxy S27 Ultra launches', url='https://example.org/a', **changes):
    result=article(title=title)
    result.update(url=url,norm_url=digest.norm_url(url),lifecycle='new',product_stage='just_released',event_type='launch',evidence_source='rss_summary',evidence=[],category='cat-phone')
    result.update(changes)
    analysis.migrate_legacy(result)
    return result


def curated():
    return {'schema_version':1,'products':{'samsung:galaxys27ultra':{
        'name':'Samsung Galaxy S27 Ultra','category':'cat-phone','product_stage':'just_released',
        'dimensions':'160 × 75 × 8 mm（单测夹具）','screen':'6.9 英寸（单测夹具）',
        'release_time':'2026-12-21（单测夹具）','us_opportunity':'★☆☆☆☆（单测，无美国上市结论）',
        'preferred_accessories':'单测保护壳','development_advice':'单测：先确认实物',
        'verification_status':'verified','verified_fields':['型号','尺寸'],
        'verification_sources':[{'label':'单测来源','url':'https://manufacturer.example/specs'}]}}}


class NewProductTests(TestCase):
    def build(self, articles, overrides=None):
        return models.build_products(articles,overrides or {'products':{}},digest.CAT_NAME_MAP)

    def test_normalization_groups_plus_spellings_but_keeps_ultra(self):
        data=self.build([item('Samsung Galaxy S27+ launches'),item('Samsung Galaxy S27 Plus launches','https://example.org/b'),item(url='https://example.org/c')])
        self.assertEqual(len(data['products']),2)
        self.assertEqual(sorted(len(p['sources']) for p in data['products']),[1,2])

    def test_competitor_title_does_not_add_a_second_product(self):
        data=self.build([item("Motorola Razr Flex: Leaks for Moto's iPhone Duo competitor",product_stage='upcoming',event_type='leak')])
        self.assertEqual([p['name'] for p in data['products']],['Motorola Razr Flex'])

    def test_software_update_and_old_deal_are_excluded(self):
        articles=[item(category='cat-ai-soft'),item(event_type='update'),item(event_type='deal'),item(lifecycle='old'),item(product_stage='existing')]
        self.assertEqual(self.build(articles)['products'],[])

    def test_dates_reuse_existing_fields_without_reparsing_publication_date(self):
        row=item(release_date='2026-12-21',release_date_kind='launch',release_date_source='rss_summary',release_date_evidence='Samsung Galaxy S27 Ultra was launched on December 21, 2026.')
        self.assertEqual(self.build([row])['products'][0]['timing'],'发布：2026-12-21')
        row['release_date']=''
        self.assertEqual(self.build([row])['products'][0]['timing'],models.UNKNOWN_TIME)

    def test_month_day_retains_explicit_missing_year_note(self):
        row=item(release_month_day='12-21',release_date_precision='month_day',release_date_kind='first_sale',release_date_source='rss_fulltext',release_date_evidence='Samsung Galaxy S27 Ultra went on sale on December 21.')
        product=self.build([row])['products'][0]
        self.assertEqual(product['timing'],'首销：12月21日（原文未注明年份）')
        self.assertNotIn('2026',product['timing'])

    def test_date_for_other_variant_is_not_reused(self):
        row=item(release_date='2026-12-21',release_date_kind='launch',release_date_source='rss_summary',release_date_evidence='Samsung Galaxy S27 Pro was unveiled on December 21, 2026.')
        self.assertEqual(self.build([row])['products'][0]['timing'],models.UNKNOWN_TIME)

    def test_pending_entries_have_honest_placeholders(self):
        product=self.build([item()])['products'][0]
        self.assertFalse(product['verified'])
        self.assertEqual(product['verify_note'],'暂未官方确认（待核验）')
        self.assertEqual(product['dimensions'],'暂无可靠整机尺寸')
        self.assertIn('美国上市未确认',product['us_opportunity'])
        self.assertIn('暂不开',product['development_advice'])

    def test_curated_fields_take_precedence_without_mutation(self):
        overrides=curated();before=copy.deepcopy(overrides)
        product=self.build([item(summary='An automatically changed summary.')],overrides)['products'][0]
        for field in ('dimensions','screen','release_time','us_opportunity','preferred_accessories','development_advice'):
            value=overrides['products']['samsung:galaxys27ultra'][field]
            target='timing' if field=='release_time' else 'dimensions' if field=='screen' else field
            self.assertIn(value,product[target])
        self.assertTrue(product['verified'])
        self.assertEqual(overrides,before)

    def test_curated_data_survives_article_rolloff(self):
        product=self.build([],curated())['products'][0]
        self.assertTrue(product['verified'])
        self.assertEqual(product['sources'],[])

    def test_empty_override_intentionally_suppresses_automatic_date(self):
        overrides=curated();overrides['products']['samsung:galaxys27ultra']['release_time']=''
        row=item(release_date='2026-12-21',release_date_kind='launch',release_date_source='rss_summary',release_date_evidence='Galaxy S27 Ultra launched on December 21, 2026.')
        self.assertEqual(self.build([row],overrides)['products'][0]['timing'],models.UNKNOWN_TIME)

    def test_verified_without_valid_source_cannot_claim_verified(self):
        overrides=curated();overrides['products']['samsung:galaxys27ultra']['verification_sources']=[{'url':'javascript:alert(1)'}]
        self.assertFalse(self.build([item()],overrides)['products'][0]['verified'])

    def test_unverified_draft_dimensions_are_preserved_but_not_claimed_reliable(self):
        overrides=curated();overrides['products']['samsung:galaxys27ultra']['verification_status']='pending'
        before=copy.deepcopy(overrides)
        product=self.build([item()],overrides)['products'][0]
        self.assertEqual(product['dimensions'],models.NO_DIMENSIONS)
        self.assertEqual(overrides,before)

    def test_discoveries_aggregate_and_notebookcheck_slug_aliases_deduplicate(self):
        articles=[item(url='https://www.notebookcheck.net/First-slug.1234567.0.html',source='Notebookcheck'),item(url='https://www.notebookcheck.net/Second-slug.1234567.0.html',source='Notebookcheck'),item(url='https://example.org/b',source='PhoneArena')]
        product=self.build(articles)['products'][0]
        self.assertEqual(len(product['sources']),2)
        soup=BeautifulSoup(models.render_rows([product]),'html.parser')
        self.assertEqual(len(soup.select('.np-src-body a')),2)
        self.assertIn('发现来源 (2 篇)',soup.select_one('summary').get_text())
        self.assertFalse(soup.select_one('details').has_attr('open'))

    def test_single_source_is_one_link_with_full_title_hover(self):
        product=self.build([item()])['products'][0]
        soup=BeautifulSoup(models.render_rows([product]),'html.parser')
        self.assertFalse(soup.select('.np-src-fold'))
        self.assertEqual(soup.select_one('.np-src-single')['title'],'Samsung Galaxy S27 Ultra launches')

    def test_unresolved_preserves_both_titles_and_renders_chinese_with_original_hover(self):
        row=item(title='A mysterious device appears',title_zh='神秘设备曝光')
        with patch.object(models,'extract_models',return_value=[]):
            unresolved=self.build([row])['unresolved']
        self.assertEqual(unresolved[0]['title_zh'],'神秘设备曝光')
        self.assertEqual(unresolved[0]['title'],'A mysterious device appears')
        link=BeautifulSoup(models.render_unresolved(unresolved),'html.parser').select_one('a')
        self.assertEqual(link.get_text(),'神秘设备曝光')
        self.assertEqual(link['title'],'A mysterious device appears')
        self.assertEqual(link['href'],row['url'])

    def test_unresolved_title_fallback_and_escaping(self):
        for translated in ('',None,'   ','English original'):
            with self.subTest(translated=translated):
                html=models.render_unresolved([{'url':'https://example.org/a','title_zh':translated,'title':'English original'}])
                link=BeautifulSoup(html,'html.parser').select_one('a')
                self.assertEqual(link.get_text(),'English original')
                self.assertFalse(link.has_attr('title'))
        html=models.render_unresolved([
            {'url':'https://example.org/a','title_zh':'<中文标题>','title':'Original "quoted" <script>evil()</script>'},
            {'url':'javascript:alert(1)','title':'Unsafe link'},
        ])
        soup=BeautifulSoup(html,'html.parser')
        self.assertEqual(len(soup.select('a')),1)
        self.assertEqual(soup.a.get_text(),'<中文标题>')
        self.assertEqual(soup.a['title'],'Original "quoted" <script>evil()</script>')
        self.assertFalse(soup.select('script'))

    def test_csv_is_bom_keeps_nine_columns_and_appends_release_region(self):
        products=self.build([item()],curated())['products']
        exported=models.export_csv(products)
        self.assertTrue(exported.startswith('\ufeff'))
        rows=list(csv.reader(io.StringIO(exported.lstrip('\ufeff'))))
        self.assertEqual(rows[0],['产品','产品类目','阶段/时间','美国机会','尺寸/屏幕','首选配件','开发建议','发现来源','核验来源','发布地区'])
        self.assertEqual(len(rows[1]),10)
        self.assertEqual(rows[1],products[0]['csv_cells'])

    def test_untrusted_text_and_links_are_escaped(self):
        overrides=curated();record=overrides['products']['samsung:galaxys27ultra'];record['name']='</script><script>evil()</script>'
        product=self.build([item()],overrides)['products'][0]
        self.assertNotIn('<script>',models.render_rows([product]))
        self.assertNotIn('</script>',models.script_json([product]))
        record['name']='=TEST(1)'
        self.assertIn("'=TEST(1)",models.export_csv(self.build([item()],overrides)['products']))

    def test_recommendations_distinguish_chip_and_ring(self):
        self.assertIn('非整机',models.recommendations('Samsung Exynos 2700','cat-phone',False)[0])
        self.assertIn('戒指',models.recommendations('Oura Ring 5 Max','cat-wearable',False)[0])


class OverridePipelineTests(TestCase):
    def test_scheduled_updates_do_not_overwrite_curated_file_and_v29_major(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);cache=root/'cache.json';version=root/'version.txt';overrides=root/'new_products.json';output=root/'index.html'
            cache.write_text(json.dumps({'schema_version':2,'items':[item()],'clusters':[],'last_updated':NOW.isoformat()}),encoding='utf-8')
            version.write_text('28\n',encoding='utf-8');overrides.write_text(json.dumps(curated(),ensure_ascii=False,indent=3),encoding='utf-8')
            original=overrides.read_bytes()
            argv=['update_digest.py','--cache-file',str(cache),'--version-file',str(version),'--new-products-file',str(overrides),'--output',str(output)]
            def run(extra=()):
                with patch.object(sys,'argv',argv+list(extra)),patch.object(digest,'fetch_rss',return_value=([],None)),patch.object(digest,'enrich_articles',return_value={'changed':0,'html_requests':0}),redirect_stdout(io.StringIO()),patch.dict(os.environ,{'GEMINI_API_KEY':''}):
                    self.assertEqual(digest.main(),0)
            run(['--release-level','major'])
            self.assertEqual(version.read_text().strip(),'29')
            self.assertEqual(overrides.read_bytes(),original)
            paths=[cache,version,overrides,output];first=[p.read_bytes() for p in paths]
            run()
            self.assertEqual(first,[p.read_bytes() for p in paths])
            run(['--dry-run','--release-level','major'])
            self.assertEqual(first,[p.read_bytes() for p in paths])
            changed=json.loads(cache.read_text(encoding='utf-8'));changed['items'][0]['summary']='Automatically refreshed content; dimension guesses must not win.';cache.write_text(json.dumps(changed),encoding='utf-8')
            run()
            self.assertEqual(overrides.read_bytes(),original)
            self.assertIn('160 × 75 × 8 mm',output.read_text(encoding='utf-8'))
            edited=curated();edited['products']['samsung:galaxys27ultra']['screen']='人工改为 7 英寸（单测）';overrides.write_text(json.dumps(edited,ensure_ascii=False),encoding='utf-8')
            run()
            self.assertEqual(version.read_text().strip(),'29.1')
            self.assertEqual(json.loads(overrides.read_text(encoding='utf-8')),edited)
            self.assertIn('人工改为 7 英寸',output.read_text(encoding='utf-8'))
