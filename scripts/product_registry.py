"""Model-level aggregation with per-field provenance. No model/API or invented dates."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import hashlib
import html
import json
from pathlib import Path
import re
import time
from urllib.parse import urljoin, urlparse, urlunparse

from bs4 import BeautifulSoup
import requests

from release_dates import DATE_PATTERN, MONTH_DAY_PATTERN, MONTH_PATTERN, MONTHS, extract_release_date, valid_date, valid_month_day

CONFIG_PATH = Path(__file__).resolve().parents[1] / "data/product_config.json"
TARGET_STAGES = {"upcoming", "just_released"}
FUTURE = r"\b(?:will|expected|planned|plans to|set to|due to|scheduled|upcoming|coming|rumou?r|said to|could|might|may(?=\s+(?:be|launch|arrive|come|debut|release|appear|unveil)))\b"
EVENT = r"\b(?:announc\w*|unveil\w*|launch\w*|releas\w*|introduc\w*|debut\w*|arriv\w*|listed|available|on sale)\b"
COMPARISON = r"\b(?:predecessor|last year|last.gen|older|compared|versus|unlike|in comparison|we previously|for reference)\b"
SCREEN = re.compile(r'(\d{1,2}(?:\.\d+)?)\s*[-‑– ]?\s*(?:inch(?:es)?|["″])\s*[^.!?\n]{0,65}?(?:display|screen|panel|OLED|LCD|E.Ink)', re.I)
SCREEN_PT = re.compile(r'\btela\s*(?:de\s*)?(\d{1,2}(?:[.,]\d+)?)\s*["″]', re.I)
SCREEN_BEFORE = re.compile(r'\b(?:(inner|outer|cover|back|secondary)\s+)?(?:screen|display)\s+(?:size\s+)?(?:(?:is|of|at|measures)\s+)?(\d{1,2}(?:\.\d+)?)\s*(?:inch(?:es)?|["″])', re.I)
DIMENSIONS = re.compile(r"(\d{1,3}(?:\.\d+)?)\s*(?:mm)?\s*[×x]\s*(\d{1,3}(?:\.\d+)?)\s*(?:mm)?\s*[×x]\s*(\d{1,3}(?:\.\d+)?)\s*mm\b", re.I)


def load_product_config(path=CONFIG_PATH):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def normalized(value):
    return re.sub(r"[^a-z0-9]", "", str(value).casefold().replace("+", " plus "))


def product_id(brand, model):
    return normalized(brand) + ":" + normalized(model)


def safe_url(value, base=""):
    value = urljoin(base, html.unescape(value or ""))
    parsed = urlparse(value)
    if parsed.scheme not in ("https", "http") or not parsed.hostname or parsed.username or parsed.password:
        return ""
    return urlunparse((parsed.scheme, parsed.netloc, parsed.path, parsed.params, parsed.query, ""))


def links_from_html(content, base=""):
    soup = BeautifulSoup(content, "html.parser")
    return list(dict.fromkeys(safe_url(a.get("href"), base) for a in soup.select("a[href]")))[:250]


def model_pattern(model):
    parts = re.findall(r"[A-Za-z0-9]+|\+", model)
    return (r"(?<![A-Za-z0-9])" + r"[\s()_\-‑–]*".join(re.escape(part) for part in parts)
            + r"(?![A-Za-z0-9]|\+|\s+(?:Pro|Max|Plus|Ultra|Lite|mini|FE|Air|\d)\b)")


def known_entry(config, brand, model):
    key = product_id(brand, model)
    for entry in config["known_products"]:
        if key in {product_id(entry["brand"], value) for value in [entry["model"]] + entry.get("aliases", [])}:
            return entry
    return None


def make_model(brand, model, config):
    model = re.sub(r"\s+", " ", model).strip()
    model = re.sub(r"^" + re.escape(brand) + r"\s+", "", model, flags=re.I)
    if brand == "Motorola":
        model = re.sub(r"^Moto\s+(?=G\d)", "", model, flags=re.I)
    if brand == "FiiO":
        model = re.sub(r"^JadeAudio\s+", "", model, flags=re.I)
    entry = known_entry(config, brand, model)
    if entry:
        brand, model = entry["brand"], entry["model"]
    return {"id": product_id(brand, model), "brand": brand, "model": model, "name": brand + " " + model,
            "aliases": list(dict.fromkeys([model] + (entry.get("aliases", []) if entry else [])))}


def model_matches(product, text):
    return any(re.search(model_pattern(alias), text, re.I) for alias in product["aliases"])


def extract_models(item, text, config):
    title = item.get("title_en") or item.get("title_zh", "")
    for entry in config["known_products"]:
        if any(marker in item.get("url", "") for marker in entry.get("article_ids", [])):
            return [make_model(entry["brand"], entry["model"], config)]

    explicit_brands = {rule["brand"] for rule in config["model_rules"] if re.search(r"\b" + re.escape(rule["brand"]) + r"\b", title, re.I)}
    brand_mentions = [(match.start(), rule["brand"]) for rule in config["model_rules"] for match in re.finditer(r"\b" + re.escape(rule["brand"]) + r"\b", text[:650], re.I)]
    fallback_brands = explicit_brands or ({min(brand_mentions)[1]} if brand_mentions else set())

    def scan(value, context, prefer_title_brand=False):
        found = []
        for rule in config["model_rules"]:
            if prefer_title_brand and fallback_brands and rule["brand"] not in fallback_brands:
                continue
            if not re.search(rule["hint"], context, re.I):
                continue
            for match in re.finditer(r"(?<![A-Za-z0-9])(?:" + rule["pattern"] + r")(?![A-Za-z0-9])", value, re.I):
                # A rival/style comparison is not the subject product.
                if re.match(r"\s*(?:-style|-inspired|rival|competitor|series|lineup|Infinite|Gen\b|[A-Z]{1,3}\d|\d{2}\b)", value[match.end():]):
                    continue
                found.append((match.start(), match.end(), make_model(rule["brand"], match[0], config)))
        # Longest match wins when a model pattern overlaps a shorter one.
        selected = []
        for start, end, product in sorted(found, key=lambda row: (-(row[1]-row[0]), row[0])):
            if any(start < old_end and end > old_start for old_start, old_end, _ in selected):
                continue
            selected.append((start, end, product))
        return sorted(selected, key=lambda row: row[0])

    subject_title = re.split(r"\b(?:versus|vs\.?|compared with|with|powered by|featuring|similar to|hints at)\b", title, maxsplit=1, flags=re.I)[0]
    found = scan(subject_title, title)
    if found:
        products = [product for _, _, product in found]
    else:
        products = []
        if re.search(r"Android\s+\d+\s+gets|upgrades for handhelds", title, re.I):
            return []
        multiple_subjects = bool(re.search(r"\b(?:two|three|four|five|six|[2-6]) (?:(?:new|brand.new|Tandem OLED|gaming|OLED) )*(?:monitors|phones|tablets|models)\b", title, re.I))
        lead = text[:6000 if multiple_subjects else 2600]
        successor = re.search(r"\bNow the company has introduced its successor", lead[:650], re.I)
        if successor:
            lead = lead[successor.start():]
        for paragraph in re.split(r"(?<=[.!?])\s+(?=[A-Z])|\n+", lead):
            paragraph = re.sub(r"^After (?:launching|releasing|unveiling)[^,]+,\s*", "", paragraph, flags=re.I)
            paragraph = re.split(r",\s*(?:less than|after introducing|after launching)\b", paragraph, maxsplit=1, flags=re.I)[0]
            if multiple_subjects:
                paragraph = re.sub(r"^Unlike the other models,\s*", "", paragraph, flags=re.I)
            paragraph = re.split(r",?\s+(?:just like|similar to)\b", paragraph, maxsplit=1, flags=re.I)[0]
            if re.search(COMPARISON, paragraph, re.I) and ',' in paragraph:
                paragraph = paragraph.split(',', 1)[0]
            if re.search(r"\b(?:series|lineup)\b", paragraph, re.I):
                continue
            if re.search(COMPARISON + r"|^Like\b|earlier this year|after releasing|^Less than|^To recap|already|previously", paragraph, re.I):
                continue
            if not re.search(EVENT + r"|\b(?:packs|features|sports|comes with|pairs|reaches|dropped)\b" + (r"|\buses\b" if multiple_subjects else ""), paragraph, re.I):
                continue
            matches = scan(paragraph, title + " " + lead[:650] + " " + paragraph, prefer_title_brand=True)
            if matches:
                products += [product for _, _, product in matches]
                if not multiple_subjects:
                    break
    return list({product["id"]: product for product in products}.values())


def scoped_segments(product, text, models, single=False):
    last_models = set()
    for paragraph in text.splitlines():
        if re.search(COMPARISON, paragraph, re.I):
            continue
        matches = []
        for other in models:
            for alias in other["aliases"]:
                matches += [(m.start(), m.end(), other["id"]) for m in re.finditer(model_pattern(alias), paragraph, re.I)]
        own = [match for match in matches if match[2] == product["id"]]
        if matches:
            last_models = {match[2] for match in matches}
        if own:
            for start, end, _ in own:
                next_other = min([pos for pos, _, key in matches if key != product["id"] and pos > start] or [len(paragraph)])
                previous_other = max([finish for _, finish, key in matches if key != product["id"] and finish < start] or [0])
                yield paragraph[start if previous_other else 0:next_other]
        elif single and not matches and last_models <= {product["id"]} and re.match(r"\s*(?:It\b|The (?:phone|tablet|device|model|handheld|monitor|display)\b)", paragraph, re.I):
            yield paragraph


def references_in_text(text, config, subjects):
    """Identify comparison mentions for scope boundaries, never for additional table rows."""
    references = {product['id']: product for product in subjects}
    for rule in config['model_rules']:
        if not re.search(rule['hint'], text, re.I):
            continue
        for match in re.finditer(r'(?<![A-Za-z0-9])(?:' + rule['pattern'] + r')(?![A-Za-z0-9])', text, re.I):
            product = make_model(rule['brand'], match[0], config)
            references[product['id']] = product
    return list(references.values())


def short_quote(text, start=0):
    return re.sub(r"\s+", " ", text[max(0, start-60):max(0, start-60)+170]).strip()


def extract_specs(text):
    results = []
    section_qualifier = "屏幕"
    for line in text.splitlines():
        section_match = re.fullmatch(r"\s*(Inner|Outer|Cover|Back|Secondary) (?:screen|display)\s*", line, re.I)
        if section_match:
            section_qualifier = {"inner":"内屏", "outer":"外屏", "cover":"外屏", "back":"背屏", "secondary":"背屏"}[section_match[1].lower()]
        if re.search(COMPARISON + r"|rounded corners|actual viewable|standard rectangle|supports? (?:up to )?\dK", line, re.I):
            continue
        for match in SCREEN.finditer(line):
            if re.search(r"\band\b", match[0], re.I):
                continue
            value = match[1] + " 英寸"
            context = match[0]
            qualifier = "外屏" if re.search(r"outer|cover", context, re.I) else "内屏" if re.search(r"inner|internal", context, re.I) else "背屏" if re.search(r"back|secondary|e.ink", context, re.I) else section_qualifier
            results.append({"kind": qualifier, "value": value, "evidence": short_quote(line, match.start())})
        for match in SCREEN_BEFORE.finditer(line):
            qualifier = {"inner":"内屏", "outer":"外屏", "cover":"外屏", "back":"背屏", "secondary":"背屏"}.get((match[1] or "").lower(), "屏幕")
            results.append({"kind": qualifier, "value": match[2] + " 英寸", "evidence": short_quote(line, match.start())})
        for match in SCREEN_PT.finditer(line):
            results.append({"kind": "屏幕", "value": match[1].replace(",", ".") + " 英寸", "evidence": short_quote(line, match.start())})
        for match in DIMENSIONS.finditer(line):
            results.append({"kind": "机身", "value": " × ".join(match.groups()) + " mm", "evidence": short_quote(line, match.start())})
        thick = re.search(r"(\d{1,2}(?:\.\d+)?)\s*mm(?:\s*\([^)]{0,25}\))?\s*thick\b", line, re.I)
        if thick and not re.search(r"camera|lens|bump|driver|woofer|tweeter", line, re.I):
            results.append({"kind": "厚度", "value": thick[1] + " mm", "evidence": short_quote(line, thick.start())})
    # Manufacturer spec sheets often put width, height and depth on separate lines.
    axes = re.compile(r"Width:\s*[^\n]{0,45}?\(([\d.]+)\s*mm\)\s*Height:\s*[^\n]{0,45}?\(([\d.]+)\s*mm\)\s*Depth:\s*[^\n]{0,45}?\(([\d.]+)\s*mm\)", re.I)
    for match in axes.finditer(text):
        prefix = text[max(0, match.start()-50):match.start()]
        qualifier = "折叠" if re.search(r"closed", prefix, re.I) else "展开" if re.search(r"open", prefix, re.I) else "机身"
        results.append({"kind": qualifier, "value": " × ".join(match.groups()) + " mm", "evidence": short_quote(text, match.start())})
    return list({(fact["kind"], fact["value"]): fact for fact in results}.values())[:8]


def extract_timing(product, item, text, analysis_config, official=False):
    release_item = dict(item, title_en=product["name"])
    # Split a trailing consequence clause: "launched on Oct 23, so buyers might..."
    release_text = re.sub(r",\s+so\s+[^.!?\n]+", "", text, flags=re.I)
    found = extract_release_date(release_item, release_text, "article_html", analysis_config)
    facts = []
    if found and not re.search(FUTURE + r"[^.!?\n]{0,100}?" + EVENT, found["release_date_evidence"], re.I):
        value = found["release_date"] or f'{int(found["release_month_day"][:2])}月{int(found["release_month_day"][3:])}日（年份未注明）'
        facts.append({"kind": "首销" if found["release_date_kind"] == "first_sale" else "发布", "value": value, "estimated": False, "evidence": found["release_date_evidence"]})
    for sentence in re.split(r"(?<=[.!?])\s+|\n+", text):
        future_event = re.search(FUTURE + r"[^.!?\n]{0,100}?" + EVENT, sentence, re.I)
        if not future_event or re.search(COMPARISON, sentence, re.I):
            continue
        if not model_matches(product, sentence) and not re.match(r"(?:It|The (?:phone|tablet|device|model|handheld))\b", sentence, re.I):
            continue
        # Past dates before a future/modal clause do not become release forecasts.
        date_clause = sentence[future_event.end():]
        full = next(DATE_PATTERN.finditer(date_clause), None)
        partial = next(MONTH_DAY_PATTERN.finditer(date_clause), None)
        if full:
            if full["iso"]:
                value = full["iso"]
                if not valid_date(value):
                    continue
            else:
                month = MONTHS[(full["month"] or full["month2"]).lower().rstrip(".")]
                if not valid_date(f'{full["year"] or full["year2"]}-{month:02}-{int(full["day"] or full["day2"]):02}'):
                    continue
                value = f'{full["year"] or full["year2"]}年{month}月{int(full["day"] or full["day2"])}日'
        elif partial:
            month = MONTHS[(partial["month"] or partial["month2"]).lower().rstrip(".")]
            if not valid_month_day(f'{month:02}-{int(partial["day"] or partial["day2"]):02}'):
                continue
            value = f'{month}月{int(partial["day"] or partial["day2"])}日（年份未注明）'
        else:
            month = re.search(r"\b(" + MONTH_PATTERN + r")(?:\s+(20\d{2}))?\b", date_clause, re.I)
            if month and month[1].lower().rstrip(".") == "may" and not (month[2] or re.search(r"\b(?:in|by|during|for)\s+May\b", date_clause)):
                month = None
            if month:
                value = (month[2] + "年" if month[2] else "") + str(MONTHS[month[1].lower().rstrip(".")]) + "月"
                if not month[2]:
                    value += "（年份未注明）"
            else:
                period = re.search(r"\b(?:early|late|mid)[ -]?20\d{2}|(?:first|second) half of 20\d{2}|Q[1-4]\s*20\d{2}", date_clause, re.I)
                if not period:
                    continue
                value = period[0] + "（月份未披露）"
        sale = bool(re.search(r"available|on sale", future_event[0], re.I))
        facts.append({"kind": "预计开售" if sale else "预计发布", "value": "预计" + value + ("开售" if sale else "发布"), "estimated": True, "evidence": short_quote(sentence)})
    if official:
        year = re.search(r"Year introduced:\s*(20\d{2})", text, re.I)
        if year:
            facts.append({"kind": "发布", "value": year[1] + "年（引入年份，具体日期未披露）", "estimated": False, "evidence": year[0]})
    return list({(fact["kind"], fact["value"]): fact for fact in facts}.values())[:4]


class ProductRegistry:
    def __init__(self, store=None, config=None, analysis_config=None):
        self.config = config or load_product_config()
        self.analysis_config = analysis_config or json.loads((CONFIG_PATH.parent / "analysis_config.json").read_text(encoding="utf-8"))
        self.original = deepcopy(store or {})
        self.store = deepcopy(store or {"schema_version": 1, "observations": {}, "verification": {}})
        self.store.setdefault("observations", {})
        self.store.setdefault("verification", {})
        self.store["rule_version"] = self.config["rule_version"]

    def candidate(self, item):
        return item.get("product_stage") in TARGET_STAGES

    def needs_body(self, item):
        observation = self.store["observations"].get(item.get("norm_url"), {})
        return self.candidate(item) and (observation.get("rule_version") != self.config["rule_version"] or not observation.get("complete"))

    def observe(self, item, text, source, content=None, complete=False, links=()):
        if not self.candidate(item):
            return
        key = item["norm_url"]
        previous = self.store["observations"].get(key, {})
        if previous.get("complete") and not complete and previous.get("rule_version") == self.config["rule_version"]:
            return
        models = extract_models(item, text, self.config)
        references = references_in_text(text, self.config, models)
        observation = {"rule_version": self.config["rule_version"], "complete": complete, "models": [], "links": []}
        for product in models:
            scoped = "\n".join(scoped_segments(product, item.get("title_en", "") + "\n" + text, references, single=len(models) == 1))
            specs = extract_specs(scoped)
            timing = extract_timing(product, item, scoped, self.analysis_config)
            observation["models"].append(dict(product, specs=specs[:8], timing=timing[:4]))
        candidates = list(links) + (links_from_html(content, item["url"]) if content else [])
        observation["links"] = sorted({url for url in candidates if url and any(self.official_url(product["brand"], url) for product in models)})
        # Content fingerprints are for idempotence; full article text is never stored.
        observation["input_hash"] = hashlib.sha256((text + source).encode()).hexdigest()
        self.store["observations"][key] = observation

    def seed(self, items):
        for item in items:
            if self.store["observations"].get(item.get("norm_url"), {}).get("rule_version") == self.config["rule_version"]:
                continue
            text = "\n".join([item.get("title_en", ""), item.get("summary", "")] + item.get("evidence", []))
            self.observe(item, text, item.get("evidence_source", "title"))

    def official_url(self, brand, value):
        value = safe_url(value)
        parsed = urlparse(value)
        if parsed.scheme != "https":
            return ""
        host = (parsed.hostname or "").lower()
        if any(host == root or host.endswith("." + root) for root in self.config["official_domains"].get(brand, [])):
            return value
        return ""

    def verify(self, items, session, limit=None, now=None):
        now = now or datetime.now(timezone.utc)
        remaining = self.config["verification_limit"] if limit is None else max(0, limit)
        deadline = time.monotonic() + self.config["verification_budget_seconds"]
        products = sorted(self.build(items)["products"], key=lambda product: not bool(known_entry(self.config, product["brand"], product["model"])))
        for product in products:
            known = known_entry(self.config, product["brand"], product["model"])
            urls = (known.get("official_urls", []) if known else []) + product.pop("_official_links", [])
            for url in dict.fromkeys(urls):
                url = self.official_url(product["brand"], url)
                if not url:
                    continue
                cache_key = product["id"] + "|" + url
                previous = self.store["verification"].get(cache_key)
                if previous and previous.get("next_check", "") > now.isoformat(timespec="seconds"):
                    continue
                if remaining <= 0 or deadline - time.monotonic() < 2:
                    return
                remaining -= 1
                record = {"product_id": product["id"], "url": url, "status": "error", "checked_at": now.isoformat(timespec="seconds"), "facts": {"specs": [], "timing": []}}
                try:
                    current = url
                    response = None
                    for _ in range(4):
                        response = session.get(current, timeout=min(self.config["verification_timeout"], max(1, deadline-time.monotonic())), allow_redirects=False)
                        if response.status_code not in (301, 302, 303, 307, 308):
                            break
                        current = self.official_url(product["brand"], urljoin(current, response.headers.get("Location", "")))
                        if not current:
                            raise ValueError("Redirect outside manufacturer domains")
                    record["status"] = "blocked" if response.status_code in (403, 429) else "error"
                    if response.status_code == 200:
                        content = response.content[:2_000_000]
                        soup = BeautifulSoup(content, "html.parser")
                        identity = " ".join(node.get_text(" ", strip=True) for node in soup.select("title, h1"))
                        if not model_matches(product, identity):
                            record["status"] = "model_mismatch"
                        else:
                            body = soup.select_one("main") or soup.select_one("article") or soup
                            text = body.get_text("\n", strip=True)[:60000]
                            record["status"] = "matched"
                            record["facts"] = {"specs": extract_specs(text), "timing": extract_timing(product, {"date": product["last_seen"]}, text, self.analysis_config, official=True)}
                except (requests.RequestException, ValueError, TypeError):
                    pass
                delay = timedelta(days=self.config["verification_recheck_days"]) if record["status"] == "matched" else timedelta(hours=self.config["verification_retry_hours"])
                record["next_check"] = (now + delay).isoformat(timespec="seconds")
                self.store["verification"][cache_key] = record

    def build(self, items):
        active = {item["norm_url"]: item for item in items if self.candidate(item)}
        self.store["observations"] = {key: value for key, value in self.store["observations"].items() if key in active}
        products, unresolved = {}, []
        for key, item in active.items():
            observation = self.store["observations"].get(key, {})
            if not observation.get("models"):
                unresolved.append({"url": item["url"], "title": item.get("title_zh") or item["title_en"], "source": item["source"], "date": item["date"]})
            for model in observation.get("models", []):
                product = products.setdefault(model["id"], {**{field: model[field] for field in ("id", "brand", "model", "name", "aliases")}, "discoveries": [], "specs": [], "timing": [], "verification": [], "stage": item["product_stage"], "last_seen": item["date"], "_official_links": []})
                product["last_seen"] = max(product["last_seen"], item["date"])
                product["discoveries"].append({"key": key, "url": item["url"], "titleZh": item.get("title_zh") or item["title_en"], "titleEn": item["title_en"], "source": item["source"], "date": item["date"], "region": item.get("region", "美国"), "category": item["category"], "lifecycle": item["lifecycle"]})
                for kind in ("specs", "timing"):
                    product[kind] += [dict(fact, url=item["url"], source=item["source"], source_type="report") for fact in model.get(kind, [])]
                product["_official_links"] += [url for url in observation.get("links", []) if self.official_url(model["brand"], url)]
        ids = set(products)
        self.store["verification"] = {key: value for key, value in self.store["verification"].items() if value["product_id"] in ids}
        for verification in self.store["verification"].values():
            product = products[verification["product_id"]]
            product["verification"].append({key: verification[key] for key in ("url", "status", "checked_at")})
            if verification["status"] == "matched":
                for kind in ("specs", "timing"):
                    product[kind] += [dict(fact, url=verification["url"], source="官方页面", source_type="official") for fact in verification["facts"][kind]]
        for product in products.values():
            for kind in ("specs", "timing"):
                ordered = sorted(product[kind], key=lambda fact: (fact["source_type"] != "official", fact["value"], fact["url"]))
                product[kind] = list({(fact["kind"], fact["value"], fact["url"]): fact for fact in ordered}.values())
            if any(not fact.get("estimated") for fact in product["timing"]):
                product["stage"] = "just_released"
            elif any(fact.get("estimated") for fact in product["timing"]):
                product["stage"] = "upcoming"
        self.store["products"] = sorted(products.values(), key=lambda product: (product["last_seen"], product["name"]), reverse=True)
        for product in self.store["products"]:
            product["_official_links"] = sorted(set(product["_official_links"]))
        self.store["unresolved"] = sorted(unresolved, key=lambda item: (item["date"], item["url"]), reverse=True)
        return self.store

    def changed(self):
        if not self.original and not self.store["observations"] and not self.store["verification"]:
            return False
        return self.original != self.store


def render_products(data):
    """Static, escaped rows also work without JavaScript; filters read compact row metadata."""
    esc = lambda value: html.escape(str(value), quote=True)

    def link(url, label):
        url = safe_url(url)
        return f'<a href="{esc(url)}" target="_blank" rel="noopener noreferrer">{esc(label)}</a>' if url else esc(label)

    def facts_cell(facts):
        grouped = {}
        for fact in facts:
            grouped.setdefault((fact["kind"], fact["value"]), []).append(fact)
        output = []
        for (kind, value), sources in grouped.items():
            official = any(fact["source_type"] == "official" for fact in sources)
            badge = '<span class="product-official">官方资料</span>' if official else '<span class="product-reported">报道信息</span>'
            proofs = ''.join(f'<li>{link(fact["url"], fact["source"])}：{esc(fact["evidence"][:180])}</li>' for fact in sources)
            output.append(f'<details class="product-fact"><summary>{esc(kind)}：{esc(value)} {badge}</summary><ul>{proofs}</ul></details>')
        return ''.join(output)

    rows = []
    for product in data.get("products", []):
        discoveries = product["discoveries"]
        meta = {key: product[key] for key in ("id", "name", "stage", "discoveries")}
        meta["search"] = ' '.join([product["name"]] + [fact["value"] for kind in ("timing", "specs") for fact in product[kind]]
                                  + [d["titleZh"] + ' ' + d["titleEn"] + ' ' + d["source"] for d in discoveries])
        sources = ''.join(f'<li>{link(d["url"], d["source"] + " · " + d["date"])}<span class="product-article-title">{esc(d["titleZh"])}</span></li>' for d in discoveries)
        verified = []
        for check in product["verification"]:
            if check["status"] == "matched":
                kinds = sorted({fact["kind"] for key in ("specs", "timing") for fact in product[key] if fact["source_type"] == "official" and fact["url"] == check["url"]})
                label = "已核对：" + '、'.join(kinds) if kinds else "型号一致，未提取到发布时间或尺寸"
                verified.append(f'<li>{link(check["url"], "官方页面")}<span class="product-article-title">{esc(label)} · 核对于 {esc(check["checked_at"][:10])}</span></li>')
        check_html = '<ul class="product-sources">' + ''.join(verified) + '</ul>' if verified else '<span class="product-muted">尚无已核对的官方资料</span>'
        rows.append(f'<tr class="product-row" data-product-meta="{esc(json.dumps(meta, ensure_ascii=False, separators=(",", ":")))}">'
                    f'<th scope="row"><span class="product-name">{esc(product["name"])}</span><span class="product-muted">合并 {len(discoveries)} 篇报道</span></th>'
                    f'<td>{facts_cell(product["timing"])}</td><td>{facts_cell(product["specs"])}</td>'
                    f'<td><details class="product-source-fold"><summary>{len(discoveries)} 篇发现来源</summary><ul class="product-sources">{sources}</ul></details></td><td>{check_html}</td></tr>')
    unresolved = data.get("unresolved", [])
    pending = ''.join(f'<li>{link(item["url"], item["title"])}<span class="product-muted">{esc(item["source"])} · {esc(item["date"])}</span></li>' for item in unresolved)
    return ('<div class="product-table-scroll" role="region" aria-label="产品发布时间及尺寸表格，可横向滚动" tabindex="0">'
            '<table class="product-table"><caption class="sr-only">按产品型号合并的发布时间、尺寸和来源</caption>'
            '<thead><tr><th scope="col">产品型号</th><th scope="col">发布时间 / 预计月份</th><th scope="col">尺寸 / 屏幕</th><th scope="col">发现来源</th><th scope="col">核验来源</th></tr></thead>'
            '<tbody>' + ''.join(rows) + '</tbody></table></div>'
            '<p class="product-empty is-hidden" id="product-empty" role="status">暂无符合条件的产品型号，请调整筛选条件。</p>'
            f'<details class="product-unresolved"><summary>待补型号的报道（{len(unresolved)} 篇）</summary><p>尚未提取到完整型号，暂不合并为产品条目；原报道继续保留在原有类目中。本列表不随产品表格筛选。</p><ul>{pending}</ul></details>')
