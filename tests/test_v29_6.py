from copy import deepcopy
from pathlib import Path
import re
from unittest import TestCase

from bs4 import BeautifulSoup
import new_products as models
import update_digest as digest

ROOT = Path(__file__).resolve().parents[1]


class DailyScheduleTests(TestCase):
    def test_daily_beijing_nine_seventeen_with_manual_dispatch_and_serial_deploy(self):
        workflow = (ROOT / '.github/workflows/update-digest.yml').read_text(encoding='utf-8')
        self.assertEqual(re.findall(r"cron:\s*'([^']+)'", workflow), ['17 1 * * *'])
        for text in ('workflow_dispatch:', 'concurrency:', 'cancel-in-progress: false', 'actions/deploy-pages@'):
            self.assertIn(text, workflow)
        readme = (ROOT / 'README_AUTO_UPDATE.md').read_text(encoding='utf-8')
        self.assertIn('`17 1 * * *`', readme)
        self.assertIn('**09:17**，每天一次', readme)
        self.assertNotIn('17 */12 * * *', readme)


class TimingPresentationTests(TestCase):
    def test_unknown_time_and_region_variants_are_not_appended_again(self):
        for value in (
            '早期传闻：规格与设计已泄露（发布时间与地区未注明）',
            '发布时间与地区暂未官宣（第三方库仅见参数页面）',
            '2026-12-24 公开亮相（发布地区与价格未注明）',
            '早期传闻：预计 2027 年发布（未官宣地区与日期）',
            '2026-12-21 现身贸易记录（发布时间与地区未定）',
            '报道提及（具体发布日与地区未注明）',
        ):
            with self.subTest(value=value):
                self.assertEqual(models.clean_timing(value), value)
                self.assertEqual(models.region_suffix(value, '发布地区未注明（海外未定）'), '')

    def test_redundant_lines_and_suffixes_clean_idempotently_without_losing_caveats(self):
        text = '预计 CES 2027 美国亮相（未官宣上市日，地区未注明）'
        raw = text + '\n全球\n发布地区未注明；发布时间暂未知；' + text
        # The explicit time-unknown suffix is meaningful here: CES is a showing,
        # and the text does not yet say that the release date is unknown.
        expected = text + '；发布时间暂未知'
        self.assertEqual(models.clean_timing(raw), expected)
        self.assertEqual(models.clean_timing(expected), expected)
        unknown = '发布时间与地区未定'
        self.assertEqual(models.clean_timing(unknown + '；发布时间暂未知\n发布地区未注明'), unknown)

    def test_no_extra_global_line_after_specific_country_but_full_region_is_retained(self):
        region = '美国/全球（预计，未官宣）'
        self.assertEqual(models.region_suffix('预计 CES 2027 美国亮相（未官宣）', region), '')
        self.assertEqual(models.region_suffix('预计 CES 2027 全球亮相（未官宣）', region), '美国')
        self.assertEqual(models.region_suffix('预计 CES 2027（未官宣）', region), '美国/全球')

    def test_blank_or_uninformative_time_still_has_explicit_unknown(self):
        for raw in ('', None, '早期传闻'):
            self.assertIn(models.UNKNOWN_TIME, models.clean_timing(raw))
        self.assertEqual(models.clean_timing('预计 January 6（原文未注明年份）'), '预计 January 6（原文未注明年份）')

    def test_ten_reported_rows_render_once_without_mutating_review_data(self):
        curated = models.load_overrides()
        original = deepcopy(curated)
        rows = {p['name']: p for p in models.build_products([], curated, digest.CAT_NAME_MAP)['products']}
        names = ['Motorola G88', 'Samsung Galaxy XCover 8', 'Lenovo Legion K7 98 MKB',
                 'Oura Ring 5 Max', 'Samsung Galaxy S27 FE', 'Samsung Galaxy Studio',
                 'Acer ProDesigner PE270Xsmipruzx', 'HP Omen Transcend 14 mini',
                 'LG 45GX950C', 'Motorola Moto AI Pin']
        for name in names:
            with self.subTest(name=name):
                row = rows[name]
                soup = BeautifulSoup(models.render_rows([row]), 'html.parser')
                cell = soup.select('td')[2]
                text = cell.get_text(' ', strip=True)
                self.assertNotIn('；' + models.UNKNOWN_TIME, text)
                self.assertLessEqual(text.count(models.UNKNOWN_REGION), 1)
                if row['region_suffix']:
                    self.assertNotIn(row['region_suffix'], row['timing'])
                self.assertEqual(cell.select_one('div')['title'], '发布地区：' + row['release_region'])
                self.assertEqual(row['csv_cells'][-1], row['release_region'])
                self.assertEqual(len(soup.select('td')), 9)
        self.assertEqual(curated, original)


class CuratedLinkCleanupTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = {p['name']: p for p in models.build_products([], models.load_overrides(), digest.CAT_NAME_MAP)['products']}

    def test_oura_uses_direct_leak_article_and_retains_limits(self):
        row = self.rows['Oura Ring 5 Max']
        self.assertFalse(row['verified'])
        self.assertIn('/article/3320244/', row['verify_links'][0]['url'])
        self.assertIn('不能确认', row['notes'])
        self.assertIn('待核验', models.render_rows([row]))

    def test_turbo_standard_model_does_not_use_pro_only_verification(self):
        row = self.rows['OnePlus Turbo 7']
        self.assertTrue(row['verified'])
        self.assertTrue(any('/cn/turbo-7/specs' in s['url'] for s in row['verify_links']))
        self.assertTrue(all('/turbo-7-pro/' not in s['url'] for s in row['verify_links']))
        self.assertIn('标准版', row['verify_note'])
        self.assertIn('165Hz', row['dimensions'])

    def test_studio_is_pending_headphones_without_speaker_claims(self):
        row = self.rows['Samsung Galaxy Studio']
        self.assertFalse(row['verified'])
        self.assertIn('headphones', row['verify_links'][0]['url'])
        self.assertIn('头戴式', row['dimensions'])
        self.assertNotIn('音箱', row['dimensions'] + row['preferred_accessories'])
        self.assertIn('认证不确认', row['notes'])

    def test_razr_advice_no_longer_references_old_row_number(self):
        row = self.rows['Motorola Razr Flex 27']
        self.assertNotIn('第 33 行', row['development_advice'])
        self.assertIn('实机核验', row['development_advice'])
