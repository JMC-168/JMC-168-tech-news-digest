"""Product-analysis cards plus read-only saved Amazon search results."""
import html
import json
from pathlib import Path
import re
from urllib.parse import urlencode, urlparse

ROOT = Path(__file__).resolve().parents[1]
MARKET_PATH = ROOT / 'data/amazon_us_listings.json'
esc = lambda value: html.escape(str(value or ''), quote=True)


def load_market_results(path=MARKET_PATH):
    path = Path(path)
    if not path.exists():
        return {'schema_version': 1, 'results': {}}
    data = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(data.get('results'), dict):
        raise ValueError('Amazon results must be keyed by stable model ID')
    return data


def market_for(product, saved):
    pending = {'state':'pending', 'label':'尚未查询', 'detail':'新收录型号尚未完成美国亚马逊查询。', 'links':[]}
    raw = saved.get('results', {}).get(product['id'], {})
    if not isinstance(raw, dict) or raw.get('state') not in ('found','family','accessory','not_found','pending'):
        result = dict(pending)
    else:
        result = {key:str(raw.get(key) or pending.get(key, '')) for key in ('state','label','detail')}
        links = []
        for item in raw.get('links') or []:
            if not isinstance(item, dict):
                continue
            url = str(item.get('url') or '')
            match = re.fullmatch(r'https://(?:www\.)?amazon\.com/dp/([A-Z0-9]{10})/?', url)
            if match:
                links.append({'url':'https://www.amazon.com/dp/'+match[1], 'asin':match[1],
                              'label':str(item.get('label') or '查看商品'), 'title':str(item.get('title') or '')})
        result['links'] = links if result['state'] in ('found','family','accessory') else []
        if result['state'] in ('found','family','accessory') and not result['links']:
            result = dict(pending, detail='现有链接不足以确认对应商品，等待补充查询结果。')
    result['search_url'] = 'https://www.amazon.com/s?' + urlencode({'k':product['name']})
    return result


def safe_url(value):
    parsed = urlparse(value or '')
    return value if parsed.scheme in ('https', 'http') and parsed.hostname and not parsed.username else ''


def context_for(p):
    text = (p['name'] + ' ' + p['dimensions'] + ' ' + p['preferred_accessories']).lower()
    if any(x in text for x in ('ring ', '智能戒指')):
        return ('ring', '保护套', 'Protective Cover', '保護カバー', '核对戒指各尺码的内径、外径、宽度与传感器位置；确认保护套是否影响佩戴和充电。充电配件另核对触点、适配尺码与供电规格，索取实机充电视频。')
    if p['category_id'] == 'cat-wearable' and any(x in text for x in ('watch', 'band ', '手表', '手环')):
        return ('watch', '钢化膜', 'Screen Protector', '保護フィルム', '核对屏幕可视区、弧度、膜片尺寸和开孔；确认不同尺寸/地区版本是否共用刀模。表带核对接口宽度与连接结构；底座核对触点、极性和供电规格，索取实贴与充电视频。')
    if p['category_id'] == 'cat-phone':
        extra = '折叠机另核对展开/折叠状态、铰链活动范围及内外屏膜的覆盖区域。' if any(x in text for x in ('fold', 'foldable', 'flex', 'duo', '折叠')) else '核对不同地区、Pro/标准版的壳膜兼容性；有散热风道或肩键的机型另检查遮挡。'
        return ('phone', '手机壳', 'Case', 'ケース', '索取三围、镜头模组与侧键/充电口尺寸，以及对应型号的实机装配照片。' + extra + '不要仅凭系列名称判断共模。')
    if p['category_id'] == 'cat-gaming' and any(x in text for x in ('pocket', 'anbernic', 'ayaneo', '掌机', 'magicx', 'retroid')):
        return ('handheld', '掌机收纳包', 'Carrying Case', '収納ケース', '区分平背、凸背及加装握把/保护壳的状态；核对包内净空、摇杆与扳机受压情况。索取内腔尺寸、闭合实拍、安装视频和公模编号，先拿样再判断适配。')
    if any(x in text for x in ('keyboard', 'mkb', '键盘')):
        return ('keyboard', '键盘收纳包', 'Keyboard Carrying Case', 'キーボード ケース', '核对键盘布局、外形长宽高、旋钮/接口和脚撑突出量；包具须确认最高键帽净空，防尘罩须核对具体布局。索取带尺实拍与公模适配清单。')
    if p['category_id'] == 'cat-pc' and any(x in text for x in ('monitor', 'prodesigner', '45gx', '显示器')):
        return ('monitor', '显示器保护膜', 'Monitor Screen Protector', 'モニター 保護フィルム', '核对面板实际宽高、曲率、边框与可视区；支架臂另确认 VESA 孔距、承重、重心和接口位置。视频线核对分辨率/刷新率、协议与供电能力，不能只按标称英寸适配。')
    if p['category_id'] == 'cat-pc':
        return ('laptop', '内胆包', 'Laptop Sleeve', 'パソコン ケース', '核对整机长宽厚、脚垫与转轴突出量，不能只按屏幕英寸选择内胆包；键盘膜须核对地区布局。保护壳/支架须确认进出风口、接口与开合范围，索取实机适配照片。')
    if p['category_id'] == 'cat-tablet':
        return ('tablet', '平板保护套', 'Tablet Case', 'タブレット ケース', '核对机身三围、屏幕弧度、镜头/扬声器/充电口开孔和磁吸位置；确认键盘触点、手写笔充电及折叠支架是否被遮挡。不同代际与尺寸分别拿样确认。')
    if p['category_id'] == 'cat-audio':
        return ('audio', '耳机收纳包', 'Headphone Carrying Case', 'ヘッドホン ケース', '先确认耳机、音箱等具体形态与正式型号。耳机包核对折叠状态、耳罩与头梁净空；保护套核对按键、麦克风和充电口。索取实物照片与尺寸后再判断是否存在通用公模。')
    return ('other', '配件', 'Accessories', 'アクセサリー', '先确认正式型号、硬件形态和可获取的实物尺寸，再核对配件安装位置、接口、承重/散热与使用限制。要求供应商提供对应型号的实装照片、适配声明和样品，避免按外观猜测共模。')


def link(label, url, kind):
    url = safe_url(url)
    if not url:
        return ''
    return f'<a class="pa-source-link" href="{esc(url)}" target="_blank" rel="noopener noreferrer" title="{esc(label)}"><span class="pa-source-kind">{kind}</span>{esc(label)} ↗</a>'


def card(p, a):
    sources = []
    seen = set()
    for item in p['verify_links']:
        if item['url'] not in seen:
            sources.append(link(item.get('label','核验资料'),item['url'],'核验'));seen.add(item['url'])
    for item in p['sources'][:2]:
        if item['url'] not in seen:
            sources.append(link(item['source']+' · '+item['date'],item['url'],'报道'));seen.add(item['url'])
    all_discoveries = ''.join(link(s['source']+' · '+s['date'],s['url'],'发现') for s in p['sources'])
    region = f'<small class="pa-note">{esc(p["region_suffix"])}</small>' if p['region_suffix'] else ''
    note = f'<small>{esc(p["notes"])}</small>' if p['notes'] else ''
    specs_note = f'<small>{esc(p["specs_note"])}</small>' if p['specs_note'] else ''
    accessories = ''.join(f'<span class="pa-accessory">{esc(v.strip())}</span>' for v in re.split(r'[、，；;]',p['preferred_accessories']) if v.strip())
    queries = ''.join(f'<div class="pa-query"><span>{esc(site)}</span><button type="button" data-pa-query="{esc(p["id"])}" data-query-index="{i}" title="复制检索词">{esc(q)}</button></div>' for i,(site,q) in enumerate(a['queries']))
    status_class = 'nm-ver-ok' if p['verified'] else 'nm-ver-pending'
    amazon = a['amazon']
    amazon_links = ''.join(f'<a class="pa-amazon-link" href="{esc(item["url"])}" target="_blank" rel="noopener noreferrer" title="{esc(item["title"])}">{esc(item["label"])} ↗</a>' for item in amazon['links'])
    amazon_html = f'<div class="pa-row pa-amazon-row" data-amazon-state="{esc(amazon["state"])}"><div class="pa-label">美国亚马逊</div><div class="pa-detail"><div class="pa-amazon-main"><span class="pa-amazon-status pa-amazon-{esc(amazon["state"])}">{esc(amazon["label"])}</span>{amazon_links}<a class="pa-amazon-search" href="{esc(amazon["search_url"])}" target="_blank" rel="noopener noreferrer" title="按型号重新搜索；配送地区沿用你浏览器的设置">按型号搜索 ↗</a></div><small>{esc(amazon["detail"])}</small></div></div>'
    return f'''<article class="pa-card" data-pa-id="{esc(p['id'])}" aria-label="{esc(p['name'])} 产品分析">
<header class="pa-card-head"><div><h3 class="pa-product">{esc(p['name'])}</h3><div class="pa-product-meta"><span class="pa-category">{esc(p['category'])}</span><span>{len(p['sources'])} 篇发现报道</span><span>型号汇总资料</span></div></div><div class="pa-stage-block"><span class="pa-stage {esc(p['stage'])}">{esc(p['stage_label'])}</span><span class="nm-ver-badge {status_class}" title="已保存的产品资料核验状态">{esc(p['verification_label'])}</span></div></header>
<div class="pa-row"><div class="pa-label">市场与时间</div><div class="pa-detail" title="发布地区：{esc(p['release_region'])}">{esc(p['timing'])}{region}{note}</div></div>
<div class="pa-row"><div class="pa-label">美国机会</div><div class="pa-detail">{esc(p['us_opportunity'])}</div></div>
{amazon_html}
<div class="pa-row"><div class="pa-label">尺寸 / 屏幕</div><div class="pa-detail">{esc(p['dimensions'])}{specs_note}</div></div>
<div class="pa-row"><div class="pa-label">建议配件</div><div class="pa-detail">{accessories}</div></div>
<div class="pa-row"><div class="pa-label">开发依据</div><div class="pa-detail">{esc(p['development_advice'])}<small>开发方向参考；共模、实物适配及库存需另核实。</small></div></div>
<div class="pa-source-box"><div class="pa-source-heading">原始链接</div><div class="pa-source-items">{''.join(sources) or '<span class="pa-source-note">暂无可靠直链，待补核验来源。</span>'}</div><div class="pa-source-note">产品资料与发现来源；配件实物适配和供应商现货需独立核实。</div></div>
<div class="pa-queries"><div class="pa-query-label">检索词 · 可复制</div><div class="pa-query-items">{queries}</div></div>
<div class="pa-row"><div class="pa-label">询价重点</div><div class="pa-detail">{esc(a['inquiry'])}<small>按硬件形态生成的询价建议，尚未向供应商询价或获得实测结果。</small></div></div>
<div class="pa-foot"><details class="pa-evidence"><summary>查看判断范围与全部发现来源（{len(p['sources'])} 篇）</summary><div class="pa-evidence-body"><p><b>产品资料核验状态：</b>{esc(p['verification_label'])}。{esc(p['verify_note'])}</p><p><b>地区完整记录：</b>{esc(p['release_region'])}</p><p><b>判断边界：</b>日期、尺寸和开发方向型号汇总资料；检索词与询价问题为模板建议。商品页面存在不等于已上架销售、现货或适配通过；缺失信息不补猜测。</p><p><b>全部发现来源：</b></p><div class="pa-extra-links">{all_discoveries or '当前窗口暂无报道。'}</div></div></details><div class="pa-actions"><button class="pa-action" data-pa-copy="{esc(p['id'])}" type="button">⧉ 复制分析</button><button class="pa-action" data-pa-review="{esc(p['id'])}" type="button" aria-pressed="false">＋ 加入复核</button></div></div>
</article>'''


def build_analyses(products, saved=None):
    saved = load_market_results() if saved is None else saved
    analyses = {}
    for product in products:
        shape, zh, en, ja, inquiry = context_for(product)
        analyses[product['id']] = {
            'shape': shape,
            'queries': [['1688', product['name']+' '+zh], ['Amazon US', product['name']+' '+en],
                        ['Amazon JP', product['name']+' '+ja]],
            'inquiry': inquiry+' 通用询价项：样品、50/100/500 套阶梯报价、MOQ、现货/生产周期及交期。',
            'amazon': market_for(product, saved),
        }
    return analyses


def render_cards(products, analyses=None):
    analyses = build_analyses(products) if analyses is None else analyses
    return ''.join(card(product, analyses[product['id']]) for product in products)

