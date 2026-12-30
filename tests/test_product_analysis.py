from copy import deepcopy
from pathlib import Path
import sys
import tempfile
from unittest import TestCase

from bs4 import BeautifulSoup
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import new_products
import product_analysis as analysis
import update_digest as digest


class ProductAnalysisTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.products=new_products.build_products([],new_products.load_overrides(),digest.CAT_NAME_MAP)['products']
        cls.by_id={p['id']:p for p in cls.products}

    def test_existing_amazon_records_distinguish_product_family_and_accessories(self):
        states={'apple:iphoneduo':'found','apple:iphoneduo2':'not_found','casio:ae1200':'family',
                'ulefone:armorpad4':'family','oneplus:turbo7':'accessory','samsung:galaxystudio':'not_found'}
        saved={'results':{key:{'state':state,'label':state,'links':[] if state=='not_found' else
                [{'url':'https://www.amazon.com/dp/B0HJHSLVJV'}]} for key,state in states.items()}}
        # Market-result behavior must also work for retired curated products.
        products=self.products+[dict(self.products[0],id='casio:ae1200',name='Casio AE-1200')]
        contexts=analysis.build_analyses(products,saved)
        self.assertEqual(contexts['apple:iphoneduo']['amazon']['state'],'found')
        self.assertEqual(contexts['apple:iphoneduo']['amazon']['links'][0]['url'],'https://www.amazon.com/dp/B0HJHSLVJV')
        self.assertEqual(contexts['apple:iphoneduo2']['amazon']['state'],'not_found')
        for key in ('casio:ae1200','ulefone:armorpad4'):
            self.assertEqual(contexts[key]['amazon']['state'],'family')
        self.assertEqual(contexts['oneplus:turbo7']['amazon']['state'],'accessory')
        self.assertEqual(contexts['samsung:galaxystudio']['amazon']['state'],'not_found')

    def test_unqueried_new_model_does_not_inherit_a_related_product_status(self):
        for key in ('apple:iphoneduo3','newbrand:newmodel'):
            value=analysis.market_for({'id':key,'name':'New Model'},{'results':{}})
            self.assertEqual(value['state'],'pending');self.assertEqual(value['links'],[])
            self.assertIn('尚未',value['label'])

    def test_only_canonical_amazon_product_urls_can_confirm_a_listing(self):
        for url in ('javascript:alert(1)','https://amazon.com.evil.example/dp/B0HJHSLVJV','https://www.amazon.com/s?k=Phone'):
            result=analysis.market_for({'id':'x','name':'X'},{'results':{'x':{'state':'found','label':'可搜到','links':[{'url':url}]}}})
            self.assertEqual(result['state'],'pending');self.assertEqual(result['links'],[])

    def test_hardware_specific_inquiry_prompts_are_not_factual_fit_claims(self):
        contexts=analysis.build_analyses(self.products)
        self.assertIn('铰链',contexts['apple:iphoneduo']['inquiry'])
        self.assertIn('VESA',contexts['acer:prodesignerpe270xsmipruzx']['inquiry'])
        self.assertIn('内径',contexts['oura:ring5max']['inquiry'])
        self.assertIn('MOQ',contexts['apple:iphoneduo']['inquiry'])

    def test_cards_and_copy_data_do_not_display_amazon_zip_or_check_time(self):
        context=analysis.build_analyses(self.products)
        text=analysis.render_cards(self.products,context)
        soup=BeautifulSoup(text,'html.parser')
        self.assertEqual(len(soup.select('.pa-card')),len(self.products))
        self.assertEqual(len(soup.select('.pa-amazon-link')),sum(len(p['amazon']['links']) for p in context.values()))
        for row in soup.select('.pa-amazon-row'):
            self.assertNotIn('10001',row.get_text());self.assertNotIn('检查日期',row.get_text())
        self.assertTrue(all('checked_at' not in p['amazon'] and 'zip' not in p['amazon'] for p in context.values()))
        self.assertTrue(all('rel' in a.attrs and a['target']=='_blank' for a in soup.select('.pa-amazon-link')))

    def test_generation_preserves_saved_results_and_original_csv_fields(self):
        original=analysis.MARKET_PATH.read_bytes();before=deepcopy(self.products)
        with tempfile.TemporaryDirectory() as directory:
            digest.render_html([],[],'30.2',Path(directory)/'index.html',model_table={'products':self.products,'unresolved':[]})
        self.assertEqual(analysis.MARKET_PATH.read_bytes(),original)
        self.assertEqual(self.products,before)
        self.assertEqual(len(new_products.HEADERS),9);self.assertEqual(len(new_products.CSV_HEADERS),10)

    def test_untrusted_model_and_notes_are_escaped(self):
        product=deepcopy(self.by_id['apple:iphoneduo'])
        product['name']='<img src=x onerror=alert(1)>'
        product['development_advice']='</div><script>alert(1)</script>'
        text=analysis.render_cards([product])
        soup=BeautifulSoup(text,'html.parser')
        self.assertFalse(soup.select('script,img'))
        self.assertIn('<script>',soup.get_text())
