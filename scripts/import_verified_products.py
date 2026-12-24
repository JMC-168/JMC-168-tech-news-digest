"""Explicit offline import of a user-supplied review. Never run by scheduled collection."""
import argparse
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

import new_products as products


def read_baseline(html_path):
    text = Path(html_path).read_text(encoding='utf-8')
    marker = 'var nmData = '
    if marker not in text:
        raise ValueError('Baseline HTML has no model data')
    return json.JSONDecoder().raw_decode(text.split(marker,1)[1])[0]


def merge_review(existing, review, baseline, categories, merge_pairs=()):
    """Exact normalized names/known aliases only. Caller supplies identity merge decisions."""
    rows = review['products']
    if review.get('metadata',{}).get('total_rows',len(rows)) != len(rows):
        raise ValueError('Review row count does not match metadata')
    index = {products.key_for(p['name']):p['id'] for p in baseline}
    result = deepcopy(existing)
    result['schema_version'] = max(2,int(result.get('schema_version',1)))
    records = result['products']
    # Exact stored row names win over another row's display alias on repeat imports.
    for key,record in records.items():
        if record.get('name'):
            index[products.key_for(record['name'])] = key
    for key,record in records.items():
        for alias in record.get('aliases',[]):
            if alias:
                index.setdefault(products.key_for(alias),key)
    category_ids = {name:key for key,name in categories.items()}
    seen=set()
    for row in rows:
        name=row['model_name'];match=products.key_for(name)
        if match in seen:
            raise ValueError('Duplicate review name: '+name)
        seen.add(match)
        if match not in index:
            raise ValueError('Unmatched review model: '+name)
        stage={'即将发布':'upcoming','刚刚发布':'just_released'}.get(row['corrected_stage'])
        if not stage:
            raise ValueError('Unsupported stage: '+row['corrected_stage'])
        category=category_ids.get(row['suggested_category'])
        if category is None and row.get('is_new_hardware') is not False:
            raise ValueError('Unsupported category: '+row['suggested_category'])
        if row['verification_status'] not in ('已核验','早期传闻/待核验','非整机硬件'):
            raise ValueError('Unsupported review status: '+row['verification_status'])
        links=row.get('verification_sources',row.get('verify_links',[]))
        if any(not products.safe_url(link.get('url')) for link in links):
            raise ValueError('Invalid verification URL: '+name)
        key=index[match];record=deepcopy(records.get(key,{}))
        previous_links=record.get('verification_sources',[])
        record.update(name=name,stage=stage,category=category or 'cat-other',
                      release_region=row['release_region'],stage_time=row['stage_time'],
                      dimensions_screen=row['dimensions_screen'],us_opportunity=row['us_opportunity'],
                      preferred_accessories=row['preferred_accessories'],dev_advice=row['dev_advice'],
                      verification_status=row['verification_status'],is_new_hardware=row['is_new_hardware'],
                      suggested_category=row['suggested_category'],duplicate_or_note=row['duplicate_or_note'],
                      import_row_index=row['row_index'])
        if 'product_stage' in record:
            record['product_stage']=stage
        record['verification_sources']=list({link['url']:deepcopy(link) for link in previous_links+links}.values())
        record.setdefault('verification_note','状态来自附件外部核验记录；具体范围以来源为准。')
        records[key]=record
    for alias,target in merge_pairs:
        if products.key_for(alias) not in index or products.key_for(target) not in index:
            raise ValueError('Unknown model in explicit merge pair')
        alias_key,target_key=index[products.key_for(alias)],index[products.key_for(target)]
        if alias_key == target_key:
            continue
        records[alias_key]['merged_into']=target_key
        records[target_key].setdefault('aliases',[])
        records[target_key]['aliases']=list(dict.fromkeys(records[target_key]['aliases']+[alias]))
        records[target_key].setdefault('display_note','已合并同型号称呼：'+' / '.join(records[target_key]['aliases'])+'。')
    products.curated_records(records)  # validate redirects and alias conflicts before writing
    result['external_review']={
        'metadata':deepcopy(review.get('metadata',{})),
        'provided_summary_stats':deepcopy(review.get('summary_stats',{})),
        'stage_corrections':deepcopy(review.get('stage_corrections',[])),
        'imported_rows':len(rows),
    }
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input',type=Path)
    parser.add_argument('--output',type=Path,default=products.OVERRIDES_PATH)
    parser.add_argument('--baseline-html',type=Path,default=products.ROOT/'index.html')
    parser.add_argument('--merge',action='append',default=[],metavar='ALIAS=CANONICAL')
    args=parser.parse_args()
    from update_digest import CAT_NAME_MAP,write_atomic
    raw=args.input.read_bytes();review=json.loads(raw.decode('utf-8-sig'))
    pairs=[]
    for value in args.merge:
        pair=value.split('=',1)
        if len(pair)!=2:
            parser.error('--merge requires ALIAS=CANONICAL')
        pairs.append(pair)
    data=merge_review(products.load_overrides(args.output),review,read_baseline(args.baseline_html),CAT_NAME_MAP,pairs)
    data['external_review']['source_file']=args.input.name
    data['external_review']['sha256']=hashlib.sha256(raw).hexdigest()
    data['external_review']['imported_at']=datetime.now(timezone.utc).isoformat(timespec='seconds')
    write_atomic(args.output,json.dumps(data,ensure_ascii=False,indent=2)+'\n')
    print(f"[IMPORT] {len(review['products'])} review rows matched; {len(pairs)} explicit alias decisions; daily build remains read-only")


if __name__=='__main__':
    main()
