"""Read-only curated overrides + deterministic article aggregation for the nine-column table."""
from collections import Counter
from copy import deepcopy
import csv
import hashlib
import html
import io
import json
from pathlib import Path
import re
from urllib.parse import urlparse

from model_extraction import extract_models, model_matches, normalized
from release_dates import SOURCES, TABLE_TIMING_VERSION, calendar_clues, date_display, extract_timing_clues, release_signals, valid_date, valid_month_day

ROOT = Path(__file__).resolve().parents[1]
OVERRIDES_PATH = ROOT / 'data/new_products.json'
MODEL_CONFIG_PATH = ROOT / 'data/model_config.json'
HEADERS = ['产品', '产品类目', '阶段/时间', '美国机会', '尺寸/屏幕', '首选配件', '开发建议', '发现来源', '核验来源']
CSV_HEADERS = HEADERS + ['发布地区']
STAGES = {'upcoming':'即将发布', 'just_released':'刚刚发布'}
PENDING = '暂未官方确认（待核验）'
NO_DIMENSIONS = '暂无可靠整机尺寸'
UNKNOWN_TIME = '发布时间暂未知'
UNKNOWN_REGION = '发布地区未注明'
REVIEW_VERSION = 'curated-region-alias-v2'
SITE_SHORT = {'Notebookcheck':'NC', 'PhoneArena':'PA', 'Android Headlines':'AH', 'Tech Advisor':'TA'}


def load_overrides(path=OVERRIDES_PATH):
    path = Path(path)
    data = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {'schema_version':1, 'products':{}}
    if not isinstance(data.get('products'), dict) or not all(isinstance(v, dict) for v in data['products'].values()):
        raise ValueError('new_products.json products must be an object keyed by stable model ID')
    return data


def safe_url(value):
    value = str(value or '').strip()
    parsed = urlparse(value)
    return value if parsed.scheme in ('http','https') and parsed.hostname and not parsed.username and not parsed.password else ''


def key_for(value):
    return ':'.join(normalized(part) for part in str(value).split(':'))


def record_stage(record):
    value = record.get('stage', record.get('product_stage'))
    return {'即将发布':'upcoming','刚刚发布':'just_released'}.get(value,value)


def curated_records(curated):
    """Resolve explicit redirects only; keep original imported rows untouched on disk."""
    raw = {key_for(key):record for key,record in curated.items()}
    if len(raw) != len(curated):
        raise ValueError('Duplicate normalized curated model IDs')
    def canonical(key):
        visited = set()
        while raw[key].get('merged_into'):
            if key in visited:
                raise ValueError('Cyclic curated model redirect: '+key)
            visited.add(key)
            key = key_for(raw[key]['merged_into'])
            if key not in raw:
                raise ValueError('Missing curated redirect target: '+key)
        return key
    destinations = {key:canonical(key) for key in raw}
    effective = {key:deepcopy(record) for key,record in raw.items() if destinations[key]==key}
    alias_index = {}
    for key,record in raw.items():
        target = destinations[key]
        for alias in [key,record.get('name','')] + record.get('aliases',[]):
            if not alias:
                continue
            alias_key = key_for(alias)
            if alias_key in alias_index and alias_index[alias_key] != target:
                raise ValueError('Conflicting curated model aliases: '+alias)
            alias_index[alias_key] = target
        if target != key:
            primary = effective[target]
            links = primary.get('verification_sources',[]) + record.get('verification_sources',[])
            primary['verification_sources'] = list({link['url']:link for link in links}.values())
    return effective,alias_index


def terminal_hardware(name, record):
    if record.get('is_new_hardware') is False or record.get('verification_status') == '非整机硬件':
        return False
    return not re.search(r'\b(?:Exynos|Snapdragon|Dimensity)\s+(?:Modem\s+)?[A-Z0-9]+|\b(?:SoC|chipset|modem)\b',name,re.I)


def unknown_timing(text):
    return bool(re.search(r'(?:发布|上市)(?:时间|日期|日)?(?:与地区)?(?:暂)?(?:未知|未注明|未定|未明确|未官宣)|未官宣(?:发布)?(?:地区与)?日期',text))


def unknown_region(text):
    return bool(re.search(r'地区(?:与(?:价格|日期))?(?:暂)?(?:未知|未注明|未定|未明确|未官宣)|未官宣(?:发布)?地区',text))


def clean_timing(value):
    """Normalize presentation only; never rewrite the curated source record."""
    parts = list(dict.fromkeys(part.strip() for part in re.split(r'[；;\r\n]+',str(value or '')) if part.strip()))
    context = '；'.join(part for part in parts if part not in (UNKNOWN_TIME,UNKNOWN_REGION,'全球'))
    parts = [part for part in parts if not (
        (part == UNKNOWN_TIME and unknown_timing(context)) or
        (part == UNKNOWN_REGION and unknown_region(context)) or
        (part == '全球' and re.search(r'美国|中国|日本|欧洲|巴西|印度|英国|全球',context)))]
    timing = '；'.join(parts) or UNKNOWN_TIME
    if not unknown_timing(timing) and not re.search(r'20\d{2}|\d{1,2}月\d{1,2}日|\b(?:CES|MWC|Q[1-4])\b|春节|明年|今年|春季|夏季|秋季|冬季|年初|年中|年末',timing,re.I) and not any(calendar_clues(timing)):
        timing += '；'+UNKNOWN_TIME
    return timing


def region_suffix(timing, region):
    """Do not repeat geography already present in the maintained stage/time text."""
    if region in timing:
        return ''
    core = re.split(r'[（(]',region,maxsplit=1)[0].strip()
    if core and core in timing:
        return ''
    if core.startswith(UNKNOWN_REGION):
        return '' if unknown_region(timing) else UNKNOWN_REGION
    places = re.findall(r'美国|全球|中国|日本|欧洲|巴西|印度|英国|巴基斯坦|南亚|海外|国际',core)
    if places:
        # A generic global scope is not an extra launch location. Keep the full
        # maintained value in the tooltip and CSV; supplement specific places only.
        specific_place = re.search(r'美国|中国|日本|欧洲|巴西|印度|英国|巴基斯坦|南亚',timing)
        return '/'.join(dict.fromkeys(place for place in places if place not in timing and not (place == '全球' and specific_place)))
    return region


def discovery_key(item):
    # Different slugs for one Notebookcheck article ID represent one discovery link.
    match = re.search(r'(\d+\.\d+)\.html', item['url']) if item.get('source') == 'Notebookcheck' else None
    return 'notebookcheck:' + match[1] if match else item.get('norm_url', item['url']).strip().lower().rstrip('/')


def candidate(item):
    return (item.get('product_stage') in STAGES and item.get('event_type') not in ('deal','update','regional_launch')
            and item.get('category') not in ('cat-ai-soft','cat-deals-carrier')
            and item.get('lifecycle') != 'old')


def article_date(item, model, only_model):
    """Reuse the existing date validator and its precision; never use publication time."""
    value = date_display(item)
    if not value:
        return ''
    proof = item.get('release_date_evidence', '')
    if not model_matches(model, proof) and not only_model:
        return ''
    # A named unrelated model must not donate a date even in a one-model extraction.
    if not model_matches(model, proof):
        return ''
    suffix = '（原文未注明年份）' if not item.get('release_date') else ''
    return ('首销：' if item.get('release_date_kind') == 'first_sale' else '发布：') + value + suffix


def recommendations(name, category, verified):
    name = name.lower()
    advice = '先核对实物尺寸与接口，暂不开硬壳模' if not verified else '先打样核对实物、公差与开孔，再评估开模'
    if re.search(r'exynos|modem|chipset|processor', name):
        return '芯片非整机，暂不推荐外壳配件', '等待采用该芯片的具体整机型号'
    if category == 'cat-phone':
        return ('折叠壳、外屏膜、内屏软膜' if re.search(r'razr|duo|fold|flip', name) else '手机壳、屏幕膜、镜头膜'), advice
    if category == 'cat-wearable':
        if 'ring' in name:
            return '戒指保护套、充电底座收纳', '先核对外径、充电方式和佩戴公差'
        if 'pin' in name or 'sensor' in name:
            return '夹扣、挂绳、收纳袋', '先确认佩戴方式及固定结构，暂不开模'
        return '表带、表壳、屏幕膜', advice
    if category == 'cat-tablet':
        return '保护套、屏幕膜、键盘套', advice
    if category == 'cat-audio':
        return ('耳机收纳包、防尘罩' if re.search(r'headphone|wh\d', name) else '收纳包、保护套'), advice
    if category == 'cat-pc':
        if re.search(r'\b(?:pg|xg)\d|ultragear|\d{2}gx', name):
            return '防尘罩、线材收纳', '先核对支架接口与外形，暂不做结构件'
        if re.search(r'fnph|mini.?pc', name):
            return '防尘罩、桌面支架', advice
        return '内胆包、屏幕膜', advice
    if category == 'cat-gaming':
        if re.search(r'keyboard|mkb', name):
            return '键盘防尘罩、收纳包', advice
        return '收纳包、屏幕膜、防滑贴', advice
    if category == 'cat-home-mobility':
        return '收纳包、安装支架（需确认形态）', advice
    return '先确认硬件形态，再评估配件', advice


def manual_time(record):
    parts = []
    if 'release_time' in record:
        parts.append(str(record['release_time'] or ''))
    elif valid_date(record.get('release_date')):
        parts.append(('预计发布：' if record.get('release_date_estimated') else '发布：') + record['release_date'])
    elif valid_month_day(record.get('release_month_day')):
        month, day = map(int, record['release_month_day'].split('-'))
        parts.append(f'发布：{month}月{day}日（原文未注明年份）')
    for field,label in (('preorder_date','预购'),('availability_date','上市')):
        if valid_date(record.get(field)):
            parts.append(label+'：'+record[field])
    return '；'.join(part for part in parts if part)


def build_products(items, overrides, categories, config=None):
    config = config or json.loads(MODEL_CONFIG_PATH.read_text(encoding='utf-8'))
    timing_config = json.loads((ROOT / 'data/analysis_config.json').read_text(encoding='utf-8'))
    records,alias_index = curated_records(overrides['products'])
    products, unresolved = {}, []
    for item in items:
        if not candidate(item):
            continue
        text = '\n'.join([item.get('summary','')] + item.get('evidence',[]))
        models = extract_models(item, text, config)
        if not models:
            unresolved.append({'url':item['url'], 'title_zh':item.get('title_zh',''),
                               'title':item.get('title_en') or item.get('title',''), 'source':item.get('source','')})
        for model in models:
            key = alias_index.get(key_for(model['id']), alias_index.get(key_for(model['name']), model['id']))
            if not terminal_hardware(model['name'],records.get(key,{})):
                continue
            product = products.setdefault(key, {'id':key, 'name':model['name'], 'stage':item['product_stage'], 'categories':[], 'sources':{}, 'times':[], 'clues':[], 'signals':[]})
            product['categories'].append(item['category'])
            if item['product_stage'] == 'just_released':
                product['stage'] = 'just_released'
            link = safe_url(item['url'])
            if link:
                product['sources'].setdefault(discovery_key(item), {'url':link, 'source':item.get('source',''), 'date':item.get('date',''), 'title':item.get('title_en') or item.get('title_zh','')})
            timing = article_date(item, model, len(models)==1)
            if timing:
                product['times'].append(timing)
            product['signals'].append(release_signals(item,text,model))
            source = item.get('evidence_source','title')
            product['clues'].extend(extract_timing_clues(item,text if source in SOURCES else '',source if source in SOURCES else 'title',timing_config,model))
    # Curated entries survive the rolling article window unless explicitly hidden.
    for key, record in records.items():
        if key not in products and record.get('name') and record.get('include_without_articles',True) and record_stage(record) in STAGES and terminal_hardware(record['name'],record):
            products[key] = {'id':key, 'name':record['name'], 'stage':record_stage(record), 'categories':[], 'sources':{}, 'times':[], 'clues':[], 'signals':[]}
    result = []
    for key, product in products.items():
        record = records.get(key,{})
        if record.get('hidden') or not terminal_hardware(product['name'],record):
            continue
        product['name'] = record.get('name') or product['name']
        category = record.get('category') or (Counter(product['categories']).most_common(1)[0][0] if product['categories'] else 'cat-other')
        product['category_id'] = category if category in categories else 'cat-other'
        product['category'] = categories[product['category_id']]
        all_prelaunch = bool(product['signals']) and all(s['prelaunch'] and not s['confirmed'] for s in product['signals'])
        if all_prelaunch:
            product['stage'] = 'upcoming'
        elif any(s['confirmed'] for s in product['signals']):
            product['stage'] = 'just_released'
        product['stage'] = record_stage(record) if record_stage(record) in STAGES else product['stage']
        product['stage_label'] = STAGES[product['stage']]
        product['times'] = list(dict.fromkeys(product['times']))
        # Explicit empty curated values intentionally suppress an automatic value.
        if 'stage_time' in record:
            product['timing'] = str(record['stage_time'] or '')
        elif any(field in record for field in ('release_time','release_date','release_month_day','preorder_date','availability_date')):
            product['timing'] = manual_time(record)
        else:
            clues = [clue for clue in product['clues'] if clue['estimated'] or not all_prelaunch]
            confirmed = ([] if all_prelaunch else product['times']) + [clue['text'] for clue in clues if not clue['estimated']]
            forecasts = [clue['text'] for clue in clues if clue['estimated']]
            product['timing'] = '；'.join(dict.fromkeys(confirmed or forecasts))
        product['timing'] = clean_timing(product['timing'])
        product['release_region'] = str(record.get('release_region') or UNKNOWN_REGION).strip() or UNKNOWN_REGION
        product['region_suffix'] = region_suffix(product['timing'],product['release_region'])
        product['notes'] = str(record.get('display_note') or '')
        product['sources'] = sorted(product['sources'].values(), key=lambda s:(s['date'],s['source'],s['url']), reverse=True)
        product['verify_links'] = [dict(v,url=safe_url(v.get('url'))) for v in record.get('verification_sources',[]) if safe_url(v.get('url'))]
        product['verification_status'] = str(record.get('verification_status') or 'pending')
        product['verified'] = product['verification_status'] in ('verified','已核验') and bool(product['verify_links'])
        product['verification_label'] = '已核验' if product['verified'] else ('早期传闻/待核验' if product['verification_status']=='早期传闻/待核验' else PENDING)
        product['verified_fields'] = record.get('verified_fields',[]) if product['verified'] else []
        product['verify_note'] = str(record.get('verification_note','')) if product['verified'] else PENDING
        dimensions = str(record.get('dimensions') or NO_DIMENSIONS) if product['verified'] else NO_DIMENSIONS
        screen = str(record.get('screen') or '') if product['verified'] else ''
        product['dimensions'] = str(record['dimensions_screen'] or NO_DIMENSIONS) if 'dimensions_screen' in record else dimensions + ('；'+screen if screen else '')
        product['specs_note'] = '外部资料中的爆料或参考线索，未作为已确认整机尺寸。' if 'dimensions_screen' in record and not product['verified'] else ''
        product['us_opportunity'] = str(record.get('us_opportunity') or '★★☆☆☆（仅作适配观察，美国上市未确认）')
        accessories, advice = recommendations(product['name'], product['category_id'], product['verified'])
        product['preferred_accessories'] = str(record.get('preferred_accessories', accessories))
        product['development_advice'] = str(record.get('dev_advice', record.get('development_advice', advice)))
        product['csv_cells'] = csv_cells(product)
        product['search'] = ' '.join(product['csv_cells'] + [s['title'] for s in product['sources']]).lower()
        del product['categories']
        del product['clues'], product['signals']
        result.append(product)
    return {'products':sorted(result,key=lambda p:(p['stage']!='just_released',p['name'].casefold())), 'unresolved':unresolved}


def render_unresolved(items):
    esc = lambda value: html.escape(str(value or ''), quote=True)
    rows = []
    for item in items:
        url = safe_url(item.get('url'))
        if not url:
            continue
        original = str(item.get('title_en') or item.get('title') or '').strip()
        translated = str(item.get('title_zh') or '').strip()
        display = translated or original
        tooltip = f' title="{esc(original)}"' if original and original != display else ''
        rows.append(f'<li><a href="{esc(url)}" target="_blank" rel="noopener noreferrer"{tooltip}>{esc(display)}</a> · {esc(item.get("source", ""))}</li>')
    return ''.join(rows)


def csv_cells(product):
    status = product['verification_label']
    verification = status + ('；'+product['verify_note'] if product['verify_note'] and product['verify_note'] != status else '')
    verification += '\n'+'\n'.join(s.get('label','核验来源')+' '+s['url'] for s in product['verify_links'])
    return [product['name'], product['category'], product['stage_label']+('；'+product['timing'] if product['timing'] else ''), product['us_opportunity'], product['dimensions'], product['preferred_accessories'], product['development_advice'], '\n'.join(s['source']+' · '+s['date']+' '+s['url'] for s in product['sources']), verification.strip(), product['release_region']]


def export_csv(products):
    output = io.StringIO(newline='')
    writer = csv.writer(output, lineterminator='\r\n')
    writer.writerow(CSV_HEADERS)
    for product in products:
        writer.writerow(["'"+value if value[:1] in ('=','+','-','@') else value for value in product['csv_cells']])
    return '\ufeff'+output.getvalue()


def fingerprint(overrides, config=None):
    config = config or json.loads(MODEL_CONFIG_PATH.read_text(encoding='utf-8'))
    return hashlib.sha256(json.dumps([overrides,config,TABLE_TIMING_VERSION,REVIEW_VERSION],ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def script_json(value):
    return json.dumps(value,ensure_ascii=False,separators=(',',':')).replace('&','\\u0026').replace('<','\\u003c').replace('>','\\u003e')


def render_rows(products):
    esc = lambda value: html.escape(str(value),quote=True)
    def link(source,label,cls=''):
        return f'<a class="{cls}" href="{esc(source["url"])}" target="_blank" rel="noopener noreferrer" title="{esc(source.get("title",source.get("label","")))}">{esc(label)}</a>'
    rows=[]
    for product in products:
        sources=product['sources']
        if len(sources)==1:
            source_html=link(sources[0],sources[0]['source']+' · '+sources[0]['date']+' ↗','np-src-single')
        elif sources:
            inner=''.join(link(s,s['source']+' · '+s['date']+' ↗')+f'<span>{esc(s["title"])}</span>' for s in sources)
            sites=' · '.join(dict.fromkeys(SITE_SHORT.get(s['source'],s['source']) for s in sources))
            source_html=f'<details class="np-src-fold"><summary class="np-src-sum">发现来源 ({len(sources)} 篇) <span aria-hidden="true">▾</span></summary><div class="np-src-body">{inner}</div></details><div class="nm-src-site-meta">{esc(sites)}</div>'
        else:
            source_html='<span class="nm-muted">暂无当前窗口报道</span>'
        verify_class='nm-ver-ok' if product['verified'] else 'nm-ver-pending'
        verify_label=product['verification_label']
        verification=f'<span class="nm-ver-badge {verify_class}">{verify_label}</span>'
        if product['verified_fields']:
            verification+=f'<small>已核对：{esc("、".join(product["verified_fields"]))}</small>'
        if product['verified'] and product['verify_note']:
            verification+=f'<small>{esc(product["verify_note"])}</small>'
        verification+=''.join(link(v,v.get('label','核验来源')+' ↗','nm-ver-link') for v in product['verify_links'])
        region_html=f'<small class="nm-release-region">{esc(product["region_suffix"])}</small>' if product['region_suffix'] else ''
        note_html=f'<small class="nm-curation-note">{esc(product["notes"])}</small>' if product['notes'] else ''
        spec_html=f'<small class="nm-spec-note">{esc(product["specs_note"])}</small>' if product['specs_note'] else ''
        rows.append(f'<tr data-nm-id="{esc(product["id"])}"><td><strong class="nm-model-name">{esc(product["name"])}</strong><small>{len(sources)} 篇 / {len({s["source"] for s in sources})} 站</small>{note_html}</td><td><span class="nm-cat-pill">{esc(product["category"])}</span></td><td><span class="nm-stage-badge nm-stage-{product["stage"]}">{product["stage_label"]}</span><div title="发布地区：{esc(product["release_region"])}">{esc(product["timing"])}</div>{region_html}</td><td>{esc(product["us_opportunity"])}</td><td>{esc(product["dimensions"])}{spec_html}</td><td>{esc(product["preferred_accessories"])}</td><td>{esc(product["development_advice"])}</td><td>{source_html}</td><td>{verification}</td></tr>')
    return ''.join(rows)
