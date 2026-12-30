from contextlib import redirect_stdout
import csv
from datetime import date
import io
import json
from pathlib import Path
import sys
import tempfile
from unittest import TestCase
from unittest.mock import patch

from bs4 import BeautifulSoup
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import build_1688_page as build
from versioning import bump_version


class ArrivalsTests(TestCase):
    def test_dates_relative_to_snapshot_and_year_rollover(self):
        snapshot=date(2026,12,25)
        for label,expected in [('今日上新',0),('昨日上新',1),('12月23日',2),('12月17日',8),('12月16日',9)]:
            with self.subTest(label=label):self.assertEqual(build.parse_date(label,snapshot)[1],expected)
        self.assertEqual(build.parse_date('12月31日',date(2027,1,2)),('2026-12-31',2))

    def test_absolute_dates_survive_later_snapshot_and_year(self):
        self.assertEqual(build.parse_date('2026-12-25',date(2026,12,30)),('2026-12-25',5))
        self.assertEqual(build.parse_date('2026-12-25',date(2028,1,1)),('2026-12-25',372))

    def test_model_extraction_chinese_english_and_repeated_names(self):
        for title,expected in [('适用荣耀 X90 Pro Max钢化膜','荣耀 X90 Pro Max'),('适用于OnePlus Turbo7手机壳','OnePlus Turbo7'),('爱国者T600爱国者T600保护膜','爱国者T600')]:
            with self.subTest(title=title):self.assertEqual(build.extract_model(title),expected)

    def test_csv_preserves_quotes_newlines_and_rejects_active_url_schemes(self):
        with tempfile.TemporaryDirectory() as directory:
            file=Path(directory)/'arrivals.csv'
            with file.open('w',encoding='utf-8-sig',newline='') as f:
                writer=csv.DictWriter(f,fieldnames=['店铺名称','上新时间','价格(元)','商品标题','商品链接','图片链接'])
                writer.writeheader();writer.writerow({'店铺名称':'店铺 "A"','上新时间':'昨日上新','价格(元)':'3.5','商品标题':'型号 A\n保护套','商品链接':'javascript:alert(1)','图片链接':'https://example.com/image.jpg'})
            rows=build.load_csv_rows(file,date(2026,12,25))
            self.assertEqual(len(rows),1);self.assertEqual(rows[0]['title'],'型号 A\n保护套')
            self.assertEqual(rows[0]['shop'],'店铺 "A"');self.assertEqual(rows[0]['url'],'')
            self.assertEqual(rows[0]['price'],3.5)

    def test_pulled_at_remains_metadata_time_across_rebuilds(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);source=root/'1688_new_arrivals.csv';meta=root/'1688_meta.json';dest=root/'1688_new_arrivals.json'
            source.write_text('店铺名称,上新时间,价格(元),商品标题,商品链接,图片链接\n店铺A,昨日上新,2,型号A保护套,https://detail.1688.com/offer/1.html,https://example.com/a.jpg\n',encoding='utf-8')
            meta.write_text('{"pulled_at":"2026-12-25 10:43"}',encoding='utf-8');before=meta.read_bytes()
            with patch.object(build,'CSV_PATH',source),patch.object(build,'META_PATH',meta),patch.object(build,'JSON_PATH',dest):
                first=build.load_data();first_bytes=dest.read_bytes();second=build.load_data()
            self.assertEqual(first,second);self.assertEqual(first[2],'2026-12-25 10:43')
            self.assertEqual(first[0][0]['iso_date'],'2026-12-24')
            self.assertEqual(dest.read_bytes(),first_bytes);self.assertEqual(meta.read_bytes(),before)

    def test_embedded_data_cannot_close_script_or_inject_shop_handlers(self):
        item={'shop':'店铺 "</script><script>alert(1)</script>','raw_date':'今日上新','iso_date':'2026-12-25','days_ago':0,'price':3.0,'model':'A','title':'</script><script>alert(2)</script>','url':'https://detail.1688.com/offer/1.html','img':'https://example.com/a.jpg'}
        text=build.build_html([item],'2026-12-25','2026-12-25 10:43')
        self.assertEqual(len(BeautifulSoup(text,'html.parser').select('script')),1)
        self.assertIn('\\u003c/script>',text)
        self.assertNotIn('onclick="filterByShop(',text)
        self.assertIn('data-shop=',text)

    def test_build_precedes_main_render_and_both_pages_are_deployed_and_committed(self):
        workflow=(build.BASE_DIR/'.github/workflows/update-digest.yml').read_text(encoding='utf-8')
        self.assertLess(workflow.index('name: Build 1688 standalone page'),workflow.index('name: Collect and analyze'))
        self.assertIn("cron: '17 1 * * *'",workflow)
        for token in ('cp index.html _site/index.html','cp 1688.html _site/1688.html','git add index.html 1688.html','python scripts/validate_1688.py 1688.html'):
            self.assertIn(token,workflow)
        self.assertEqual(bump_version('29.9','major'),'30')
