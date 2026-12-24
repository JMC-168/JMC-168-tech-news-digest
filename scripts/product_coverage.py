"""Coverage of displayed data, not a claim that every linked fact is manufacturer-confirmed."""
import re


def time_reference(text):
    return bool(re.search(r'20\d{2}|\d{1,2}月\d{1,2}日|\b(?:CES|MWC|Q[1-4])\b|春节',text,re.I))


def release_window(text):
    if not time_reference(text):
        return False
    # A date of a news report or a trade record alone is not a product release window.
    if re.search(r'报道提及|现身贸易记录',text) and not re.search(r'预计\s*20\d{2}',text):
        return False
    if re.search(r'20\d{2}-\d{2}-\d{2}\s*报道即将',text):
        return False
    return bool(re.search(r'预计|发布(?!时间|日|地区)|开售|上市|发货|预购|预售|首发|官宣|亮相',text))


def specs_or_form(text):
    if text.startswith('不适用'):
        return False
    return bool(re.search(r'\d\s*(?:mm|cm|["″]|英寸)|\d+\s*Hz\s*高刷屏|\b(?:OLED|AMOLED|LCD|IPS|LTPS|LTPO)\b|无屏幕|数显表壳|掌机',text,re.I))


def coverage(rows):
    total=len(rows)
    counts={
        'with_verification_links':sum(bool(p.get('verify_links')) for p in rows),
        'with_time_reference':sum(time_reference(p.get('timing','')) for p in rows),
        'with_release_date_or_window':sum(release_window(p.get('timing','')) for p in rows),
        'with_specs_or_form_clue':sum(specs_or_form(p.get('dimensions','')) for p in rows),
        'with_explicit_region':sum(bool(p.get('release_region')) and not p['release_region'].startswith('发布地区未注明') for p in rows),
        'verified_records':sum(bool(p.get('verified')) for p in rows),
        'verified_with_metric_size':sum(bool(p.get('verified')) and bool(re.search(r'\d\s*(?:mm|cm)\b',p.get('dimensions',''),re.I)) for p in rows),
    }
    return {'total':total,'counts':counts,'percent':{key:round(value/total*100,1) if total else 0 for key,value in counts.items()}}
