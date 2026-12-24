"""Conservative product-event dates; article publication dates are never substituted."""
from datetime import date
import re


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
