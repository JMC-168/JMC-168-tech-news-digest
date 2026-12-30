"""Daily, conditional source checks for upcoming models; curated dates are read-only.

This free rule-based check finds dated launch/shipping clues and source changes.
It never equates a news timestamp, HTTP 200, or a rumor with a verified release.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re

from bs4 import BeautifulSoup
import requests
import new_products
from model_extraction import model_matches
from release_dates import extract_timing_clues

ROOT = Path(__file__).resolve().parents[1]
STATE_PATH = ROOT / 'data/release_review.json'
CONFIG = json.loads((ROOT / 'data/analysis_config.json').read_text(encoding='utf-8'))


def signature(record):
    fields = {key:record.get(key) for key in ('name','stage','product_stage','stage_time','release_region','verification_sources','aliases')}
    return hashlib.sha256(json.dumps(fields,sort_keys=True,ensure_ascii=False).encode()).hexdigest()


def date_clues(record, text, day):
    model = {'name':record['name'], 'brand':record['name'].split()[0],
             'aliases':list(dict.fromkeys([record['name']] + record.get('aliases',[])))}
    item = {'title_en':record['name'],'date':day,'product_stage':'upcoming','event_type':'other'}
    clues = [c['text'] for c in extract_timing_clues(item,text,'article_html',CONFIG,model)]
    # Preserve explicitly written Chinese dates; never infer a missing year.
    for line in text.splitlines():
        if model_matches(model,line) and re.search(r'发布|上市|开售|预购|预售|发货',line):
            for match in re.finditer(r'(?:(20\d{2})年)?(\d{1,2})月(\d{1,2})日',line):
                try:
                    datetime(int(match[1] or 2000),int(match[2]),int(match[3]))
                except ValueError:
                    continue
                clues.append(('来源日期线索：'+f'{match[1]}-{int(match[2]):02d}-{int(match[3]):02d}') if match[1]
                             else f'来源日期线索：{int(match[2])}月{int(match[3])}日（原文未注明年份）')
    return list(dict.fromkeys(clues))[:8]


def already_maintained(clue, maintained):
    def days(text):
        found = {(m[1],int(m[2]),int(m[3])) for m in re.finditer(r'(20\d{2})-(\d{2})-(\d{2})',text)}
        found.update((m[1] or '',int(m[2]),int(m[3])) for m in re.finditer(r'(?:(20\d{2})年)?(\d{1,2})月(\d{1,2})日',text))
        return found
    dates = days(clue)
    if dates:
        existing = days(maintained)
        return all(any(m==em and d==ed and (not year or year==eyear) for eyear,em,ed in existing)
                   for year,m,d in dates)
    windows = re.findall(r'(?:CES|MWC)\s*20\d{2}',clue,re.I)
    return bool(windows) and all(re.sub(r'\s+','',w).lower() in re.sub(r'\s+','',maintained).lower() for w in windows)


def check_source(url, previous, get):
    headers = {'User-Agent':'JMC-tech-news-date-review/1.0', 'Accept':'text/html'}
    for field,header in (('etag','If-None-Match'),('last_modified','If-Modified-Since')):
        if previous.get(field):
            headers[header] = previous[field]
    try:
        response = get(url,headers=headers,timeout=8)
        if response.status_code == 304:
            if previous.get('content_hash'):
                return dict(previous,status='not_modified'), None
            return {'status':'error','error':'304 without a cached source'}, None
        if response.status_code != 200:
            return {'status':'blocked' if response.status_code in (403,429) else 'error','http_status':response.status_code},None
        if len(response.content) > 2_000_000:
            return {'status':'error','error':'Page exceeds size limit'},None
        soup = BeautifulSoup(response.content,'html.parser')
        title = soup.title.get_text(' ',strip=True) if soup.title else ''
        if re.search(r'just a moment|access denied|captcha|verify you are human',title,re.I):
            return {'status':'blocked'},None
        for tag in soup.select('script,style,nav,header,footer,time'):
            tag.decompose()
        body = soup.find('article') or soup.find('main') or soup.body or soup
        text = body.get_text('\n',strip=True)[:100_000]
        if len(text) < 120:
            return {'status':'unreadable'},None
        return {'status':'ok','content_hash':hashlib.sha256(text.encode()).hexdigest(),
                'etag':str(response.headers.get('ETag') or ''),
                'last_modified':str(response.headers.get('Last-Modified') or '')}, text
    except (requests.RequestException,ValueError,TypeError) as exc:
        return {'status':'error','error':type(exc).__name__},None


def review(products, previous=None, day=None, get=None, workers=4):
    day = day or datetime.now(timezone(timedelta(hours=8))).date().isoformat()
    previous = previous or {'schema_version':1,'models':{}}
    # Resolve aliases first: shared model names must not cause duplicate checks.
    records,_ = new_products.curated_records(products)
    upcoming = {key:r for key,r in records.items() if new_products.record_stage(r)=='upcoming'
                and not r.get('hidden') and new_products.terminal_hardware(r['name'],r)}
    old_models = previous.get('models',{})
    result = {'schema_version':1,'policy':'all_upcoming_daily_beijing; curated dates read-only','models':{}}
    due = {}
    for key,r in upcoming.items():
        old = old_models.get(key,{})
        if old.get('checked_on')==day and old.get('record_signature')==signature(r):
            result['models'][key] = old
        else:
            due[key] = r
    urls = {}
    for key,r in due.items():
        links = [s['url'] for s in r.get('verification_sources',[]) if new_products.safe_url(s.get('url'))][:2]
        for url in links:
            urls.setdefault(url,{})
            for old in old_models.values():
                source = old.get('sources',{}).get(url,{})
                if source.get('content_hash'):
                    urls[url] = source
                    break
    get = get or requests.get
    def fetch(pair):
        url,old = pair
        return url,check_source(url,old,get)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        fetched = dict(pool.map(fetch,urls.items()))
    for key,r in due.items():
        old = old_models.get(key,{})
        sources = {}
        clues = []
        for url in [s['url'] for s in r.get('verification_sources',[]) if s.get('url') in fetched][:2]:
            state,text = fetched[url]
            source = dict(state)
            if text is not None:
                source['date_clues'] = date_clues(r,text,day)
            elif state['status']=='not_modified':
                source['date_clues'] = old.get('sources',{}).get(url,{}).get('date_clues',[])
            else:
                source['date_clues'] = []
            sources[url] = source
            clues.extend(source['date_clues'])
        clues = list(dict.fromkeys(clues))
        unmatched = [clue for clue in clues if not already_maintained(clue,r.get('stage_time',''))]
        successful = any(s['status'] in ('ok','not_modified') for s in sources.values())
        result['models'][key] = {'name':r['name'],'checked_on':day,'record_signature':signature(r),
            'maintained_stage_time':r.get('stage_time') or '发布时间暂未知',
            'status':('new_date_clues' if unmatched else 'checked') if successful else 'unavailable',
            'date_clues':clues,'unconfirmed_date_clues':unmatched,'sources':sources,
            'note':'仅复核日期线索；不以网页更新时间代替发布日期，不自动覆盖已核验日期。' if successful
                   else '本轮来源未能可靠读取，保留原日期；不代表发布日期已获确认。'}
    return result, {'models':len(upcoming),'checked':len(due),'reused':len(upcoming)-len(due),'requests':len(urls)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state-file',type=Path,default=STATE_PATH)
    parser.add_argument('--products-file',type=Path,default=new_products.OVERRIDES_PATH)
    args = parser.parse_args()
    products = new_products.load_overrides(args.products_file)['products']
    old = json.loads(args.state_file.read_text(encoding='utf-8')) if args.state_file.exists() else None
    updated,counts = review(products,old)
    if updated != old:
        args.state_file.parent.mkdir(exist_ok=True,parents=True)
        args.state_file.write_text(json.dumps(updated,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print('[DATE REVIEW]',json.dumps(counts,ensure_ascii=False))
    print('Curated product dates unchanged; new_date_clues require confirmation, unavailable retains existing dates.')
    if os.environ.get('GITHUB_STEP_SUMMARY'):
        labels={'checked':'来源已读，日期不覆盖','new_date_clues':'有日期线索待确认','unavailable':'来源不可用，保留原日期'}
        lines=['## 即将发布：每日日期复核','',f'本轮 {counts["checked"]} 款，同日复用 {counts["reused"]} 款；请求 {counts["requests"]} 个来源。',
               '', '规则检查仅提供线索，不等于官方日期核验。','', '| 型号 | 原时间 | 本轮结果 | 日期线索 |','|---|---|---|---|']
        for record in updated['models'].values():
            cells=[record['name'],record['maintained_stage_time'],labels[record['status']], '；'.join(record.get('unconfirmed_date_clues',[])) or '无新增可确认日期']
            lines.append('| '+' | '.join(c.replace('|','/').replace('\n',' ') for c in cells)+' |')
        with open(os.environ['GITHUB_STEP_SUMMARY'],'a',encoding='utf-8') as summary:
            summary.write('\n'.join(lines)+'\n')


if __name__=='__main__':
    main()
