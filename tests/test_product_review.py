import json
from unittest import TestCase
import new_products as models
import update_digest as digest
from model_extraction import extract_models, model_matches


class ProductReviewTests(TestCase):
    def test_curated_identity_fields_sources_and_aliases_are_consistent(self):
        products=models.load_overrides()['products']
        models.curated_records(products)  # Detect collisions and conflicting aliases.
        self.assertEqual(len({models.key_for(p['name']) for p in products.values()}),len(products))
        required=('name','category','stage_time','release_region','dimensions_screen',
                  'verification_status','verification_note','verification_sources','us_opportunity',
                  'preferred_accessories','dev_advice')
        for key,p in products.items():
            with self.subTest(key=key):
                self.assertTrue(all(p.get(f) for f in required))
                self.assertIn(p['category'],digest.CAT_NAME_MAP)
                self.assertTrue(all(models.safe_url(s.get('url')) for s in p['verification_sources']))
                if p['verification_status']!='已核验':
                    self.assertIn(models.NO_DIMENSIONS,p['dimensions_screen'])

    def test_review_preserves_alias_discoveries_and_excludes_non_new_hardware(self):
        overrides=models.load_overrides()
        _,aliases=models.curated_records(overrides['products'])
        self.assertEqual(aliases[models.key_for('Motorola Razr Flex')],aliases[models.key_for('Motorola Razr Flex 27')])
        self.assertEqual(aliases[models.key_for('Oppo Reno 17 F 5G')],aliases[models.key_for('Oppo Reno 17 F')])
        rows=models.build_products([],overrides,digest.CAT_NAME_MAP)['products']
        ids={p['id'] for p in rows}
        for key in ('google:pixel11','immortalprotocols:violetphone','casio:ae1200','samsung:exynos2700'):
            self.assertNotIn(key,ids)
            self.assertEqual(overrides['products'][key]['verification_status'],'已核验')
        by_id={p['id']:p for p in rows}
        self.assertEqual(by_id['honor:x90promax']['stage'],'upcoming')
        self.assertEqual(by_id['nothing:phone4c']['stage'],'just_released')

    def test_nova_widescreen_and_se_do_not_inherit_standard_model_identity(self):
        config=json.loads(models.MODEL_CONFIG_PATH.read_text(encoding='utf-8'))
        for suffix in ('View','SE'):
            result=extract_models({'title_en':'Huawei Nova 17 '+suffix+' gets a launch date'},'',config)
            self.assertEqual([p['id'] for p in result],['huawei:nova17'+suffix.lower()])
            self.assertFalse(model_matches({'aliases':['Nova 17']},'Nova 17 '+suffix+' launches'))

    def test_two_vivo_tablets_are_not_replaced_by_collateral_phone_mention(self):
        config=json.loads(models.MODEL_CONFIG_PATH.read_text(encoding='utf-8'))
        result=extract_models({'url':'https://www.notebookcheck.net/Tablets.1489966.0.html',
            'title_en':'Vivo officially reveals two new Android tablets before January 2027 launch'},
            'Vivo Pad 6 and Pad SE 2 launch alongside the Vivo Y700 Pro Max.',config)
        self.assertEqual({p['id'] for p in result},{'vivo:pad6','vivo:padse2'})
