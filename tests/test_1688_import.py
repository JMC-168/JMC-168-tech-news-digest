from datetime import date
import json
from pathlib import Path
import sys
import tempfile
from unittest import TestCase

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import build_1688_page as build
import import_1688_export as importer


class ImportTests(TestCase):
    def payload(self):
        return {'exportedAt':'2026-12-30T10:20:29Z', 'total':2, 'items':[
            {'offerId':'1','detailUrl':'https://detail.1688.com/offer/1.html','shopName':'店铺A',
             'offerName':'型号A保护套','dateTag':'今日上新','price':'3','img':'https://example.com/a.jpg'},
            {'offerId':'2','detailUrl':'https://detail.1688.com/offer/2.html','shopName':'店铺B',
             'offerName':'型号B保护套','dateTag':'昨日上新','price':'4','img':'https://example.com/b.jpg'}]}

    def old(self):
        return [{'shop':'店铺A','raw_date':'今日上新','iso_date':'2026-12-25','days_ago':0,
                 'price':1,'title':'型号A保护套','model':'自定义型号A',
                 'url':'https://detail.1688.com/offer/1.html','img':'https://example.com/old.jpg'},
                {'shop':'店铺C','raw_date':'昨日上新','iso_date':'2026-12-24','days_ago':1,
                 'price':2,'title':'型号C保护套','model':'型号C',
                 'url':'https://detail.1688.com/offer/3.html','img':'https://example.com/c.jpg'}]

    def test_overlap_refreshes_and_missing_history_is_retained_with_fixed_dates(self):
        rows,counts=importer.merge_items(self.old(),self.payload())
        self.assertEqual((counts['total'],counts['added'],counts['refreshed'],counts['retained_history']),(3,1,1,1))
        by_id={importer.offer_id(row['url']):row for row in rows}
        self.assertEqual(by_id['1']['price'],3)
        self.assertEqual(by_id['1']['model'],'自定义型号A')
        self.assertEqual((by_id['3']['raw_date'],by_id['3']['days_ago']),('2026-12-24',6))

    def test_timestamp_uses_beijing_date_and_ids_are_deduplicated(self):
        payload=self.payload()
        payload['items'][0]['publishTime']=int(importer.datetime(2026,12,29,17,tzinfo=importer.timezone.utc).timestamp()*1000)
        payload['items'].append(dict(payload['items'][0]));payload['total']=3
        rows,counts=importer.merge_items([],payload)
        self.assertEqual(len(rows),2)
        self.assertEqual(counts['unique_exported'],2)
        self.assertEqual(next(r for r in rows if importer.offer_id(r['url'])=='1')['iso_date'],'2026-12-30')

    def test_reimport_is_idempotent_and_rebuild_keeps_historical_dates(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);source=root/'export.json';csv=root/'arrivals.csv';meta=root/'meta.json'
            source.write_text(json.dumps(self.payload(),ensure_ascii=False),encoding='utf-8')
            csv.write_text('店铺名称,上新时间,价格(元),商品标题,商品链接,图片链接\n店铺C,昨日上新,2,型号C保护套,https://detail.1688.com/offer/3.html,https://example.com/c.jpg\n',encoding='utf-8')
            meta.write_text('{"pulled_at":"2026-12-25 10:43"}',encoding='utf-8')
            importer.import_export(source,csv,meta)
            before=csv.read_bytes()
            before_meta=meta.read_bytes()
            counts=importer.import_export(source,csv,meta)
            self.assertEqual(csv.read_bytes(),before)
            self.assertEqual(meta.read_bytes(),before_meta)
            self.assertEqual(counts['added'],0)
            rows=build.load_csv_rows(csv,date(2026,12,30))
            self.assertEqual(next(r for r in rows if importer.offer_id(r['url'])=='3')['iso_date'],'2026-12-24')
            self.assertEqual(json.loads(meta.read_text(encoding='utf-8'))['pulled_at'],'2026-12-30 18:20')

    def test_invalid_payload_does_not_overwrite_inputs(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);source=root/'export.json';csv=root/'arrivals.csv';meta=root/'meta.json'
            csv.write_text('店铺名称,上新时间,价格(元),商品标题,商品链接,图片链接\n',encoding='utf-8')
            meta.write_text('{"pulled_at":"2026-12-25 10:43"}',encoding='utf-8')
            original=(csv.read_bytes(),meta.read_bytes())
            payload=self.payload();payload['items'][1]['detailUrl']='javascript:alert(1)'
            source.write_text(json.dumps(payload),encoding='utf-8')
            with self.assertRaises(ValueError):importer.import_export(source,csv,meta)
            self.assertEqual((csv.read_bytes(),meta.read_bytes()),original)
