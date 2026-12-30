"""Merge a local 1688 exporter JSON into the existing CSV without dropping history."""
import argparse
import csv
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import io
import json
from pathlib import Path
import re

import build_1688_page as build

BEIJING = timezone(timedelta(hours=8))
FIELDS = ['店铺名称', '上新时间', '价格(元)', '商品标题', '商品链接', '图片链接', '型号', 'offerId']


def offer_id(url):
    match = re.fullmatch(r'https?://detail\.1688\.com/offer/(\d+)\.html(?:[?#].*)?', str(url))
    if not match:
        raise ValueError('Invalid 1688 product URL')
    return match[1]


def export_time(payload):
    value = datetime.fromisoformat(payload['exportedAt'].replace('Z', '+00:00'))
    if value.tzinfo is None:
        raise ValueError('exportedAt must include a timezone')
    return value.astimezone(BEIJING)


def merge_items(existing, payload):
    pulled = export_time(payload)
    day = pulled.date()
    incoming = payload.get('items')
    if not isinstance(incoming, list) or not incoming:
        raise ValueError('Export has no product items')
    if 'total' in payload and payload['total'] != len(incoming):
        raise ValueError('Export total does not match items')
    merged = {offer_id(row['url']): dict(row) for row in existing}
    previous_ids = set(merged)
    imported_ids = set()
    for raw in incoming:
        url = raw.get('detailUrl') or raw.get('link') or ''
        key = offer_id(url)
        if str(raw.get('offerId') or key) != key:
            raise ValueError('offerId and URL disagree')
        title = str(raw.get('offerName') or raw.get('title') or '').strip()
        shop = str(raw.get('shopName') or '').strip()
        if not title or not shop:
            raise ValueError('Missing title or shop')
        price = Decimal(str(raw.get('price', '')))
        if not price.is_finite() or price < 0:
            raise ValueError('Invalid product price')
        if raw.get('publishTime'):
            published = datetime.fromtimestamp(int(raw['publishTime']) / 1000, BEIJING).date()
        else:
            iso, _ = build.parse_date(str(raw.get('dateTag') or ''), day)
            published = datetime.strptime(iso, '%Y-%m-%d').date()
        if published > day:
            raise ValueError('Product date is after export date')
        old = merged.get(key, {})
        model = old.get('model') if old.get('title') == title else ''
        merged[key] = {
            'shop': shop, 'raw_date': published.isoformat(), 'iso_date': published.isoformat(),
            'days_ago': (day - published).days, 'price': float(price.quantize(Decimal('.01'))),
            'model': model or build.extract_model(title), 'title': title,
            'url': f'https://detail.1688.com/offer/{key}.html',
            'img': build.safe_web_url(raw.get('offerPicUrl') or raw.get('img')) or old.get('img', ''),
        }
        imported_ids.add(key)
    for row in merged.values():
        # Existing dates were resolved using the previous snapshot, not today's.
        date = datetime.strptime(row['iso_date'], '%Y-%m-%d').date()
        row['raw_date'] = date.isoformat()
        row['days_ago'] = (day - date).days
    rows = sorted(merged.values(), key=lambda row: (row['days_ago'], row['shop'], row['url']))
    return rows, {
        'exported_rows': len(incoming), 'unique_exported': len(imported_ids),
        'added': len(imported_ids - previous_ids), 'refreshed': len(imported_ids & previous_ids),
        'retained_history': len(previous_ids - imported_ids), 'total': len(rows),
        'shops': len({row['shop'] for row in rows}),
    }


def import_export(source, csv_path=build.CSV_PATH, meta_path=build.META_PATH):
    data = source.read_bytes()
    payload = json.loads(data.decode('utf-8-sig'))
    meta = json.loads(meta_path.read_text(encoding='utf-8'))
    previous_day = datetime.strptime(meta['pulled_at'][:10], '%Y-%m-%d').date()
    existing = build.load_csv_rows(csv_path, previous_day)
    rows, counts = merge_items(existing, payload)
    if export_time(payload).replace(tzinfo=None) < datetime.strptime(meta['pulled_at'], '%Y-%m-%d %H:%M'):
        raise ValueError('Export is older than the current snapshot')
    stream = io.StringIO(newline='')
    writer = csv.DictWriter(stream, fieldnames=FIELDS)
    writer.writeheader()
    for row in rows:
        writer.writerow(dict(zip(FIELDS, [row['shop'], row['iso_date'], f"{row['price']:.2f}",
            row['title'], row['url'], row['img'], row['model'], offer_id(row['url'])])))
    csv_bytes = stream.getvalue().encode('utf-8-sig')
    source_hash = hashlib.sha256(data).hexdigest()
    if meta.get('source_sha256') == source_hash and csv_path.read_bytes() == csv_bytes:
        return counts
    meta.update({
        'pulled_at': export_time(payload).strftime('%Y-%m-%d %H:%M'), 'timezone': '北京时间',
        'source_file': source.name, 'source_sha256': source_hash,
        'last_import': counts,
        'note': '插件导出与历史数据按商品ID合并；日期已固定为绝对日期。拉取时间独立于主站日报自动更新。',
    })
    # Validate the entire payload before changing either tracked input file.
    csv_path.write_bytes(csv_bytes)
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('export', type=Path)
    args = parser.parse_args()
    print(json.dumps(import_export(args.export), ensure_ascii=False))


if __name__ == '__main__':
    main()
