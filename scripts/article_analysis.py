"""Configured first-stage extraction, lifecycle rules and bounded evidence."""

from __future__ import annotations

import hashlib
import json
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
import trafilatura
from bs4 import BeautifulSoup
from release_dates import DATE_FIELDS, attach_release_date


CONFIG_PATH = Path(__file__).resolve().parents[1] / "data" / "analysis_config.json"
ANALYSIS_FIELDS = ("product_stage", "event_type", "evidence_source", "evidence", "reason_zh", "provisional") + DATE_FIELDS
STOP_WORDS = set("a an the is are of to for and or in on with new best phone smartphone tablet laptop watch review price specs specifications support display".split())


def load_config(path=CONFIG_PATH):
    config = json.loads(Path(path).read_text(encoding="utf-8"))
    if not 1 <= config["evidence_limit"] <= 2 or not 1 <= config["evidence_chars"] <= 180:
        raise ValueError("Evidence must be limited to two excerpts of at most 180 characters.")
    return config


def migrate_legacy(item):
    defaults = {
        "product_stage": "unknown", "event_type": "other", "evidence_source": "legacy_rule",
        "evidence": [], "reason_zh": "历史缓存尚未补做本阶段分析，暂沿用原有分类。", "provisional": True,
        "fetch_status": "not_requested",
    }
    for key, value in defaults.items():
        item.setdefault(key, value)


def analyze_article(item, text, source, config):
    title = item.get("title_en") or item.get("title_zh", "")
    hardware = bool(re.search(config["hardware_pattern"], title, re.I))
    software = bool(re.search(config["software_pattern"], title, re.I)) and not hardware
    rules = config["rules"]
    selected = next((rule for rule in rules if re.search(rule["pattern"], title, re.I)), None)
    terms = set(re.findall(r"[a-z0-9]+", title.lower())) - STOP_WORDS
    models = {term for term in terms if re.search(r"[a-z]\d", term)}
    related = []
    normalized_title = re.sub(r"\W+", " ", title).strip().lower()
    for sentence in re.split(r"(?<=[.!?。！？])\s+|\n+", text):
        sentence = sentence.strip()
        words = set(re.findall(r"[a-z0-9]+", sentence.lower()))
        subject_match = bool(models & words) if models else len(terms & words) >= 2
        if not subject_match or re.search(config["background_pattern"], sentence, re.I):
            continue
        if re.sub(r"\W+", " ", sentence).strip().lower() == normalized_title:
            continue
        rule = next((rule for rule in rules if re.search(rule["pattern"], sentence, re.I)), None)
        if rule:
            related.append((rule, sentence))
    conflict = False
    if not selected and related:
        stages = {rule["stage"] for rule, _ in related}
        conflict = len(stages) > 1
        if not conflict:
            selected = related[0][0]
    evidence = [sentence for rule, sentence in related if selected and rule["event"] == selected["event"]]
    if source == "title":
        evidence = [title] if title else []
    elif not evidence:
        evidence = [part.strip() for part in re.split(r"(?<=[.!?。！？])\s+|\n+", text) if part.strip()][:1]
    evidence = list(dict.fromkeys(evidence))[:config["evidence_limit"]]
    evidence = [quote[:config["evidence_chars"]].rstrip() for quote in evidence]
    result = {
        "lifecycle": item.get("lifecycle", "other"), "product_stage": "unknown", "event_type": "other",
        "evidence_source": source, "evidence": evidence,
        "reason_zh": "缺少一致的产品阶段线索，保留原分类并标记待复核。", "provisional": True,
    }
    if software:
        result.update(lifecycle="other", event_type="other", reason_zh="主要报道软件或 AI 服务，归为非硬件资讯。")
    elif selected:
        result.update(product_stage=selected["stage"], event_type=selected["event"], reason_zh=selected["reason"])
        if selected["lifecycle"] and (selected["lifecycle"] != "new" or hardware):
            result["lifecycle"] = selected["lifecycle"]
        elif selected["lifecycle"] == "new":
            result.update(product_stage="unknown", reason_zh="发布线索的硬件主体尚未确认，保留原分类。")
        direct_support = any(rule["event"] == selected["event"] for rule, _ in related)
        result["provisional"] = source in ("rss_summary", "title", "legacy_rule") or not direct_support or result["product_stage"] == "unknown"
    decisive_text = title + " " + " ".join(evidence)
    if re.search(config["negation_pattern"], decisive_text, re.I) or conflict:
        result.update(lifecycle=item.get("lifecycle", "other"), product_stage="unknown", provisional=True,
                      reason_zh="存在否定表达或相互冲突的阶段线索，保留原分类并等待复核。")
    if source in ("article_html", "rss_fulltext") and len(text) < config["minimum_body_chars"]:
        result["provisional"] = True
    dated = dict(item, **result)
    attach_release_date(dated, text, source, config)
    result.update({key: dated[key] for key in DATE_FIELDS})
    result["evidence"] = dated["evidence"]
    return result


def extract_body(content, config):
    soup = BeautifulSoup(content, "html.parser")
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    if re.search(r"just a moment|access denied|verify you are human|captcha", title, re.I) or soup.select_one("#challenge-form, #cf-challenge-running"):
        return "", "blocked"
    text = trafilatura.extract(content, include_comments=False, include_tables=False) or ""
    return (text, "ok") if len(text) >= config["minimum_body_chars"] else ("", "missing")


def is_due(retry, now):
    try:
        return not retry.get("next_at") or datetime.fromisoformat(retry["next_at"]) <= now
    except (TypeError, ValueError):
        return True


def record_failure(item, retry, status, now, config):
    attempts = retry.get("attempts", 0) + 1
    state = {"attempts": attempts, "last_status": status}
    if attempts <= len(config["retry_hours"]):
        state["next_at"] = (now + timedelta(hours=config["retry_hours"][attempts - 1])).isoformat(timespec="seconds")
    else:
        state["exhausted"] = True
    item["retry"] = state


def enrich_articles(items, config, session, now=None, new_urls=(), html_limit=None, budget_seconds=None, product_registry=None):
    now = now or datetime.now(timezone.utc)
    limit = config["html_limit"] if html_limit is None else html_limit
    budget = config["budget_seconds"] if budget_seconds is None else budget_seconds
    deadline = time.monotonic() + budget
    new_urls = set(new_urls)
    date_version = config["release_dates"]["rule_version"]
    ordered = sorted(items, key=lambda item: (item.get("norm_url") in new_urls, item.get("product_stage") == "just_released" and (item.get("analysis_meta") or {}).get("release_date_rule_version") != date_version, item.get("date", "")), reverse=True)
    blocked_sources = set()
    requests_made = 0
    changed = 0
    cutoff = (now - timedelta(days=config["window_days"])).date().isoformat()
    for item in ordered:
        before = json.dumps({key: value for key, value in item.items() if not key.startswith("_rss_")}, sort_keys=True, ensure_ascii=False)
        fresh = "_rss_fulltext" in item or "_rss_summary" in item
        fulltext = item.pop("_rss_fulltext", "")
        summary = item.pop("_rss_summary", "")
        product_links = item.pop("_rss_links", [])
        article_html = None
        migrate_legacy(item)
        if item.get("date", "") < cutoff:
            item.pop("retry", None)
            continue
        policy = config["sources"].get(item.get("source"), {})
        if not fresh and policy.get("html"):
            summary = item.get("summary", "")
        input_text = fulltext or summary or item.get("title_en") or item.get("title_zh", "")
        input_source = "rss_fulltext" if fulltext else ("rss_summary" if summary else "title")
        discovery_hash = hashlib.sha256((item.get("title_en", "") + "\n" + input_text).encode("utf-8")).hexdigest() if fresh else ""
        meta = item.get("analysis_meta") or {}
        retry = item.get("retry") or {}
        has_html = item["evidence_source"] == "article_html"
        same_discovery = not fresh or meta.get("discovery_hash") == discovery_hash
        current = meta.get("rule_version") == config["rule_version"]
        dates_current = meta.get("release_date_rule_version") == date_version
        if item["product_stage"] == "just_released" and not dates_current:
            retained = dict(item)
            if attach_release_date(retained, "\n".join(item.get("evidence", [])), item["evidence_source"], config):
                item.update({key: retained[key] for key in DATE_FIELDS})
                item["evidence"] = retained["evidence"]
                meta = dict(meta, release_date_rule_version=date_version)
                item["analysis_meta"] = meta
                dates_current = True
        needs_date_body = item["product_stage"] == "just_released" and not dates_current
        needs_product_body = product_registry is not None and product_registry.needs_body(item)
        can_html = policy.get("html", False) and not fulltext and (needs_date_body or needs_product_body or not (has_html and current and same_discovery))
        attempted = False
        if can_html and is_due(retry, now) and retry.get("attempts", 0) <= len(config["retry_hours"]) and item.get("source") not in blocked_sources and requests_made < limit and deadline - time.monotonic() > 2:
            requests_made += 1
            attempted = True
            try:
                response = session.get(item["url"], timeout=min(config["request_timeout"], max(1, deadline - time.monotonic() - 1)))
                status = "blocked" if response.status_code in (403, 429) else "error"
                body = ""
                if response.status_code == 200:
                    article_html = response.content
                    body, status = extract_body(response.content, config)
                if status == "blocked":
                    blocked_sources.add(item.get("source"))
                item["fetch_status"] = status
                if body:
                    input_text, input_source = body, "article_html"
                    item.pop("retry", None)
                else:
                    record_failure(item, retry, status, now, config)
            except (requests.RequestException, ValueError, TypeError) as exc:
                item["fetch_status"] = "error"
                record_failure(item, retry, type(exc).__name__, now, config)
            time.sleep(min(config["request_delay"], max(0, deadline - time.monotonic())))
        if fulltext or (fresh and not policy.get("html", False)):
            item["fetch_status"] = "ok"
            item.pop("retry", None)
        preserve_html = has_html and input_source != "article_html"
        should_analyze = input_source == "article_html" or fresh or (attempted and item["evidence_source"] == "legacy_rule")
        analyzed = False
        if should_analyze and not preserve_html:
            fingerprint = hashlib.sha256((config["rule_version"] + input_source + item.get("title_en", "") + input_text).encode("utf-8")).hexdigest()
            if fingerprint != meta.get("input_hash"):
                item.update(analyze_article(item, input_text, input_source, config))
                item["analysis_meta"] = {"rule_version": config["rule_version"], "input_hash": fingerprint, "discovery_hash": discovery_hash}
                analyzed = True
        if item["product_stage"] == "just_released" and not preserve_html and (input_source == "article_html" or fresh):
            if not analyzed:
                attach_release_date(item, input_text, input_source, config)
            item.setdefault("analysis_meta", {})["release_date_rule_version"] = date_version
        if product_registry is not None:
            product_registry.observe(item, input_text, input_source, content=article_html,
                                     complete=input_source in ("article_html", "rss_fulltext"), links=product_links)
        after = json.dumps(item, sort_keys=True, ensure_ascii=False)
        changed += before != after
    return {"changed": changed, "html_requests": requests_made}
