"""Conservative product-event dates; article publication dates are never substituted."""
from datetime import date
import re

from model_extraction import model_matches


DATE_FIELDS = ("release_date", "release_date_kind", "release_date_source", "release_date_evidence", "release_date_precision", "release_month_day")
SOURCES = {"article_html", "rss_fulltext", "rss_summary", "title"}
MONTHS = {name: index for index, names in enumerate((
    ("january", "jan"), ("february", "feb"), ("march", "mar"), ("april", "apr"),
    ("may",), ("june", "jun"), ("july", "jul"), ("august", "aug"),
    ("september", "sep", "sept"), ("october", "oct"), ("november", "nov"), ("december", "dec"),
), 1) for name in names}
MONTH_PATTERN = "(?:" + "|".join(sorted(MONTHS, key=len, reverse=True)) + r")\.?"
DATE_PATTERN = re.compile(
    r"\b(?:(?P<iso>\d{4}-\d{2}-\d{2})|"
    r"(?P<month>" + MONTH_PATTERN + r")\s+(?P<day>\d{1,2})(?:st|nd|rd|th)?(?:\s*,\s*|\s+)(?P<year>\d{4})|"
    r"(?P<day2>\d{1,2})(?:st|nd|rd|th)?\s+(?P<month2>" + MONTH_PATTERN + r")(?:\s*,\s*|\s+)(?P<year2>\d{4}))\b", re.I)
MONTH_DAY_PATTERN = re.compile(
    r"\b(?:(?P<month>" + MONTH_PATTERN + r")\s+(?P<day>\d{1,2})(?:st|nd|rd|th)?|"
    r"(?P<day2>\d{1,2})(?:st|nd|rd|th)?\s+(?P<month2>" + MONTH_PATTERN + r"))\b", re.I)

TABLE_TIMING_VERSION = 'release-clues-v1'
PRELAUNCH = re.compile(r"\b(?:unannounced|upcoming|pre.launch|leaks?|leaked|rumou?rs?|renders?|not (?:yet )?(?:official|announced|launched)|ahead of[^.!?\n]{0,100}(?:launch|release|debut|CES|MWC)|poses? for real[-‑– ]life photos|when (?:it|the phone) launches)\b", re.I)
FORWARD = re.compile(r"\b(?:will|would|expected|scheduled|planned|set to|getting ready|due to|could|might|said to|not yet|has not|hasn't|before|ahead of|when (?:it|the phone) launches)\b", re.I)
ACTION = re.compile(r"\b(?:launch\w*|releas\w*|unveil\w*|announc\w*|introduc\w*|debut\w*|arriv\w*|available|show off|showcase\w*|confirm\w*)\b", re.I)


def timing_sentences(item, text, model):
    """Scope new table clues to the subject, excluding unrelated models and metadata."""
    title = item.get('title_en') or item.get('title_zh','')
    named_title = model_matches(model, title)
    parts = [title] + re.split(r'(?<=[.!?])\s+(?=[A-Z])|\n+|;\s*', text)
    for index, sentence in enumerate(parts):
        sentence = sentence.strip()
        if not sentence or re.search(r'\b(?:predecessor|last year|previously|compared|versus|unlike|firmware|coupon|discount)\b', sentence, re.I):
            continue
        direct = model_matches(model, sentence)
        # Only the immediate lead may use a pronoun/the brand after a named headline.
        coreference = named_title and index <= 2 and re.match(r'(?:It\b|The (?:phone|device|tablet|model)\b|' + re.escape(model['brand']) + r'\s+(?:is|has|will)\b)', sentence, re.I)
        if direct or coreference:
            yield sentence


def release_signals(item, text, model):
    sentences = list(timing_sentences(item, text, model))
    prelaunch = bool(PRELAUNCH.search((item.get('title_en') or '') + '\n' + '\n'.join(sentences)))
    confirmed = False
    for sentence in sentences:
        if FORWARD.search(sentence) or re.search(r"\b(?:not|never|unannounced)\b", sentence, re.I):
            continue
        if re.search(r'\b(?:launch|release|debut) (?:date|schedule|event)\b',sentence,re.I):
            continue
        brand = re.escape(model['brand'])
        explicit = (r'\bofficially (?:announced|launched|unveiled|released|introduced)\b|\b' + brand
                    + r'\s+(?:(?:has|just|now|officially)\s+)*(?:announced|launched|unveiled|released|introduced|announces|launches|unveils)\b')
        if re.search(explicit, sentence, re.I):
            confirmed = True
    return {'prelaunch':prelaunch, 'confirmed':confirmed}


def calendar_clues(sentence):
    """Parse full dates and month-days without supplying an absent year."""
    full = list(DATE_PATTERN.finditer(sentence))
    matches = [(m,False) for m in full] + [(m,True) for m in MONTH_DAY_PATTERN.finditer(sentence) if not any(m.start()<f.end() and m.end()>f.start() for f in full)]
    for match, partial in matches:
        try:
            if not partial and match['iso']:
                found = date.fromisoformat(match['iso'])
            else:
                month = MONTHS[(match['month'] or match['month2']).lower().rstrip('.')]
                found = date(2000 if partial else int(match['year'] or match['year2']),month,int(match['day'] or match['day2']))
        except (ValueError,KeyError):
            continue
        value = f'{found.month}月{found.day}日（原文未注明年份）' if partial else found.isoformat()
        yield match.start(), match.end(), value


def window_clues(sentence):
    for match in re.finditer(r'\b(CES|MWC)\s+(20\d{2})\b',sentence,re.I):
        yield match.start(),match.end(),match[1].upper()+' '+match[2]
    for match in re.finditer(r'\bQ([1-4])(?:\s*[-–—]\s*Q?([1-4]))?\s+(20\d{2})\b',sentence,re.I):
        if match[2] and int(match[2]) < int(match[1]):
            continue
        yield match.start(),match.end(),match[3]+' Q'+match[1]+('–Q'+match[2] if match[2] else '')
    for match in re.finditer(r'\b(20\d{2})\s+Q([1-4])\b',sentence,re.I):
        yield match.start(),match.end(),match[1]+' Q'+match[2]
    for match in re.finditer(r'\b(early|mid|late)[ -]?(20\d{2})\b',sentence,re.I):
        yield match.start(),match.end(),match[1].lower()+' '+match[2]
    for match in re.finditer(r'\bafter Chinese New Year(?:\s+(?:in\s+)?(20\d{2}))?\b',sentence,re.I):
        yield match.start(),match.end(),(match[1]+' ' if match[1] else '')+'春节后'+('（原文未注明年份）' if not match[1] else '')


def extract_timing_clues(item, text, source, config, model):
    """Additional table-only forecasts; never write estimates into confirmed DATE_FIELDS."""
    if source not in SOURCES:
        return []
    signals = release_signals(item,text,model)
    results = []
    for sentence in timing_sentences(item,text,model):
        actions = list(ACTION.finditer(sentence))
        windows = list(window_clues(sentence))
        if not actions and not (windows and (signals['prelaunch'] or item.get('product_stage') == 'upcoming')):
            continue
        # Reject publication / listing dates, not the product's dated launch clause.
        if re.search(r'\b(?:published|publication|updated on|posted on|written on|listing dated)\b',sentence,re.I):
            continue
        if re.search(r"\b(?:will not|won't|might not|may not|not expected to|no plans to)\b",sentence,re.I):
            continue
        estimated = bool(FORWARD.search(sentence) or PRELAUNCH.search(sentence) or (item.get('product_stage')=='upcoming' and not signals['confirmed']))
        # "set to be unveiled" is a forecast even when the legacy rule retained a day.
        if estimated:
            qualifier = '爆料' if item.get('event_type')=='leak' or re.search(r'\b(?:leaks?|leaked|rumou?rs?|unannounced)\b',sentence,re.I) else '未官宣'
            official_schedule = bool(re.search(r'\bofficially confirmed\b|\b'+re.escape(model['brand'])+r'\s+(?:has\s+)?confirmed\b',sentence,re.I))
            clues = [(start,end,value,False) for start,end,value in calendar_clues(sentence)] + [(start,end,value,True) for start,end,value in windows]
            for start,end,value,window in clues:
                if not window:
                    attached = False
                    for action in actions:
                        if action.end() <= start:
                            gap = sentence[action.end():start]
                            attached |= len(gap)<=100 and not re.search(config['release_dates']['gap_reject_pattern']+r'|\b(?:certification|certified|listing)\b',gap,re.I)
                        elif end <= action.start():
                            # "December 23 launch" is valid; "Dec 11, then it will launch..." is not.
                            gap = sentence[end:action.start()]
                            attached |= len(gap)<=35 and bool(re.fullmatch(r"[\s,.'’–-]*(?:(?:global|official|planned|expected)\s+)?",gap,re.I))
                    if not attached:
                        continue
                # A past launch followed by a future/modal consequence is not a forecast.
                future = FORWARD.search(sentence)
                if future and future.start() > end and re.search(r'\b(?:launched|unveiled|released)\b',sentence[:start],re.I):
                    continue
                label = '官方预告' if official_schedule else '未官宣' if window else qualifier
                results.append({'text':f'预计 {value}（{label}）','estimated':True,'evidence':sentence[max(0,start-70):max(0,start-70)+180]})
        else:
            confirmed_item = dict(item,title_en=model['name'])
            found = extract_release_date(confirmed_item,sentence,source,config)
            if found:
                value = found['release_date'] or f'{int(found["release_month_day"][:2])}月{int(found["release_month_day"][3:])}日（原文未注明年份）'
                results.append({'text':('首销：' if found['release_date_kind']=='first_sale' else '发布：')+value,'estimated':False,'evidence':found['release_date_evidence']})
    return list({(r['text'],r['estimated']):r for r in results}.values())


def valid_month_day(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{2}-\d{2}", value):
        return ""
    try:
        date.fromisoformat("2000-" + value)
        return value
    except ValueError:
        return ""


def valid_date(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return ""
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        return ""


def date_display(data):
    """Only evidence-backed dates belonging to a just-released product are displayable."""
    if (data.get("product_stage") != "just_released"
            or data.get("release_date_kind") not in ("launch", "first_sale")
            or data.get("release_date_source") not in SOURCES
            or not data.get("release_date_evidence")):
        return ""
    full = valid_date(data.get("release_date"))
    if full:
        return full
    partial = valid_month_day(data.get("release_month_day"))
    if data.get("release_date_precision") == "month_day" and partial and not data.get("release_date"):
        month, day = map(int, partial.split("-"))
        return f"{month}月{day}日"
    return ""


def extract_release_date(item, text, source, config):
    if source not in SOURCES or not valid_date(item.get("date")):
        return {}
    settings = config["release_dates"]
    stop_words = set(settings["subject_stop_words"].split())
    title = item.get("title_en") or item.get("title_zh", "")
    if re.search(settings["future_title_pattern"], title, re.I):
        return {}
    terms = set(re.findall(r"[a-z0-9]+", title.lower())) - stop_words
    models = {word for word in terms if re.search(r"[a-z]\d", word)}
    numbers = {word for word in terms if re.fullmatch(r"\d{1,3}", word)}
    sentences = [part.strip() for part in re.split(r"(?<=[.!?])\s+(?=[A-Z])|\n+", text) if part.strip()]
    aliases = []
    normalized_text = re.sub(r"\s+", " ", text).casefold()
    if not models and not re.search(settings["subject_alias_pattern"], title):
        for lead in re.split(r"(?<=[.!?])\s+(?=[A-Z])|\n+", text[:1000]):
            if re.search(settings["reject_pattern"], lead, re.I) or not re.search(settings["event_pattern"], lead, re.I):
                continue
            aliases = [re.sub(r"\s+", " ", alias).casefold() for alias in re.findall(settings["subject_alias_pattern"], lead)]
            aliases = [alias for alias in aliases if len(re.findall(r"\b" + re.escape(alias) + r"\b", normalized_text)) >= 2]
            if aliases:
                break
    candidates = {"launch": {}, "first_sale": {}}
    inputs = [(title, "title")] + [(part, source) for part in sentences]
    for sentence, provenance in inputs:
        words = set(re.findall(r"[a-z0-9]+", sentence.lower()))
        related = bool(models & words) if models else len(terms & words) >= 2 and (not numbers or bool(numbers & words))
        if not models and aliases and provenance != "title":
            normalized = re.sub(r"\s+", " ", sentence).casefold()
            related = any(re.search(r"\b" + re.escape(alias) + r"\b", normalized) for alias in aliases)
        if not related or re.search(settings["reject_pattern"], sentence, re.I):
            continue
        # Multiple named model codes can indicate a competitor/comparison date.
        if models and {word for word in words if re.search(r"[a-z]\d", word)} - models:
            continue
        full_matches = list(DATE_PATTERN.finditer(sentence))
        date_matches = [(match, False) for match in full_matches] + [
            (match, True) for match in MONTH_DAY_PATTERN.finditer(sentence)
            if not any(match.start() < full.end() and match.end() > full.start() for full in full_matches)
        ]
        for match, partial in date_matches:
            try:
                if not partial and match["iso"]:
                    found = date.fromisoformat(match["iso"])
                else:
                    month = (match["month"] or match["month2"]).lower().rstrip(".")
                    year = 2000 if partial else int(match["year"] or match["year2"])
                    found = date(year, MONTHS[month], int(match["day"] or match["day2"]))
            except (ValueError, KeyError):
                continue
            reference = date.fromisoformat(item["date"])
            if (not partial and found > reference) or (partial and (found.month, found.day) > (reference.month, reference.day)):
                continue
            for event in re.finditer(settings["event_pattern"], sentence, re.I):
                if event.end() <= match.start():
                    gap = sentence[event.end():match.start()]
                elif match.end() <= event.start():
                    if not re.search(r"\bon\s*$", sentence[:match.start()], re.I):
                        continue
                    gap = sentence[match.end():event.start()]
                else:
                    continue
                if len(gap) > 80 or re.search(settings["gap_reject_pattern"], gap, re.I):
                    continue
                kind = "first_sale" if event["first_sale"] else "launch"
                start = max(0, match.start() - 120)
                evidence = sentence[start:start + min(180, config["evidence_chars"])].strip()
                key = "--" + found.strftime("%m-%d") if partial else found.isoformat()
                candidates[kind].setdefault(key, {
                    "release_date": "" if partial else found.isoformat(), "release_date_kind": kind,
                    "release_date_source": provenance, "release_date_evidence": evidence,
                    "release_date_precision": "month_day" if partial else "day",
                    "release_month_day": found.strftime("%m-%d") if partial else "",
                })
    for kind in ("launch", "first_sale"):
        if len(candidates[kind]) > 1:
            full = [info for info in candidates[kind].values() if info["release_date"]]
            month_days = {key[5:] if not key.startswith("--") else key[2:] for key in candidates[kind]}
            if len(full) == 1 and len(month_days) == 1:
                return full[0]
            return {}
        if candidates[kind]:
            return next(iter(candidates[kind].values()))
    return {}


def attach_release_date(item, text, source, config):
    info = extract_release_date(item, text, source, config) if item.get("product_stage") == "just_released" else {}
    item.update({key: info.get(key, "") for key in DATE_FIELDS})
    if info:
        quote = info["release_date_evidence"]
        item["evidence"] = list(dict.fromkeys([quote] + item.get("evidence", [])))[:config["evidence_limit"]]
    return bool(info)
