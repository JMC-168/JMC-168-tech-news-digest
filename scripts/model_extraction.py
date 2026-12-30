"""Conservative model extraction from existing article text; no network or inference model."""

import re

COMPARISON = r"\b(?:predecessor|last year|last.gen|older|compared|versus|unlike|in comparison|we previously|for reference)\b"

EVENT = r"\b(?:announc\w*|unveil\w*|launch\w*|releas\w*|introduc\w*|debut\w*|arriv\w*|listed|available|on sale)\b"

def normalized(value):
    return re.sub(r"[^a-z0-9]", "", str(value).casefold().replace("+", " plus "))

def product_id(brand, model):
    return normalized(brand) + ":" + normalized(model)

def model_pattern(model):
    parts = re.findall(r"[A-Za-z0-9]+|\+", model)
    return (r"(?<![A-Za-z0-9])" + r"[\s()_\-‑–]*".join(re.escape(part) for part in parts)
            + r"(?![A-Za-z0-9]|\+|\s+(?:Pro|Max|Plus|Ultra|Lite|mini|FE|Air|SE|View|\d)(?![A-Za-z0-9]))")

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
    known = [make_model(entry["brand"], entry["model"], config) for entry in config["known_products"]
             if any(marker in item.get("url", "") for marker in entry.get("article_ids", []))]
    if known:
        return known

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
