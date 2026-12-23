"""Source-aware article extraction and auditable, provisional lifecycle rules."""

from __future__ import annotations

import hashlib
import re
import time
from datetime import datetime, timedelta, timezone

import requests
import trafilatura
from bs4 import BeautifulSoup


RULE_VERSION = "evidence-rules-1"
HTML_SOURCES = {"Notebookcheck", "Tech Advisor"}
SOURCE_LABELS = {
    "article_html": "原文正文",
    "rss_content": "RSS 正文",
    "rss_summary": "RSS 摘要",
    "title": "文章标题",
}
EVENT_RULES = (
    ("software_update", "old", r"\b(?:firmware|patch|updates?)\b", "报道已上市设备的软件或固件更新"),
    ("non_hardware", "other", r"\b(?:lawsuit|settlement|patent|court|carrier outage|data breach|ios \d|one ui \d|windows \d|chatgpt|openai)\b", "报道软件或行业事件"),
    ("rumor", "new", r"\b(?:leaks?|leaked|rumou?rs?|upcoming|certification|customs|geekbench|fcc)\b", "报道产品爆料、认证或待发布信息"),
    ("launch", "new", r"\b(?:announces?|announced|unveils?|unveiled|launch(?:es|ed|ing)?|goes official|pre-orders?|first sale)\b", "报道产品发布、预告或首次开售"),
    ("review", None, r"\b(?:review|hands-on|unboxing|teardown|tested)\b", "报道评测或上手，产品首次发布日期仍需核实"),
    ("promotion", "old", r"\b(?:deals?|discount|sale|coupons?|bundle)\b|\d+%\s+off", "报道已有产品的促销活动"),
)
HARDWARE = r"\b(?:phone|smartphone|iphone|galaxy|pixel|laptop|tablet|watch|earbuds?|headphones?|router|camera|gpu|ssd|keyboard|monitor|ring|foldable|razr|garmin|redmi)\b"
NEGATED = r"\b(?:won't|will not|isn't|is not|not going to|no plans to|has not|hasn't)\b"
BACKGROUND = r"\b(?:last year|previous generation|predecessor)\b"
STOP_WORDS = set("the a an and or for to of in on with new best phone smartphone tablet laptop watch review update launches launch announced leak leaks deal discount".split())


def analyze_text(item, text, evidence_source, now):
    title = item.get("title_en", "")
    title_lower = title.lower()
    subject_terms = set(re.findall(r"[a-z0-9]+", title_lower)) - STOP_WORDS
    sentences = [part.strip() for part in re.split(r"(?<=[.!?])\s+|\n+", text) if part.strip()]
    selected = None
    for rule in EVENT_RULES:
        if re.search(rule[2], title_lower):
            selected = rule
            break
    evidence = ""
    selected_source = evidence_source
    related_events = []
    model_terms = {term for term in subject_terms if re.search(r"[a-z]\d", term)}
    for sentence in sentences:
        if re.sub(r"\W+", " ", sentence).strip().lower() == re.sub(r"\W+", " ", title).strip().lower():
            continue
        terms = set(re.findall(r"[a-z0-9]+", sentence.lower()))
        related = bool(model_terms & terms) if model_terms else len(subject_terms & terms) >= 2
        if not related or re.search(BACKGROUND, sentence, re.I):
            continue
        rule = next((rule for rule in EVENT_RULES if re.search(rule[2], sentence, re.I)), None)
        if rule:
            related_events.append((rule, sentence))
    if selected:
        evidence = next((sentence for rule, sentence in related_events if rule[0] == selected[0]), "")
    elif related_events:
        labels = {rule[1] for rule, _ in related_events if rule[1]}
        if len(labels) == 1:
            selected, evidence = related_events[0]
    if not evidence:
        evidence = title
        selected_source = "title"
    label = item.get("lifecycle", "other")
    reason = "缺少一致的产品事件证据，保留已有分类并等待进一步核验。"
    event = "unknown"
    if selected:
        event, proposed_label, _, explanation = selected
        reason = explanation + "，本结果为规则初判。"
        if re.search(NEGATED, title, re.I) or re.search(NEGATED, evidence, re.I):
            event = "uncertain"
            reason = "事件表达包含否定或不确定信息，保留已有分类并等待核验。"
        elif proposed_label:
            if proposed_label != "new" or re.search(HARDWARE, title, re.I):
                label = proposed_label
            elif item.get("category") == "cat-ai-soft":
                label = "other"
                event = "non_hardware"
                reason = "主要报道软件或 AI 产品发布，归为非硬件资讯。"
            else:
                reason = "发布表达的硬件主体尚未确认，保留已有分类。"
    return {
        "status": "provisional",
        "method": "keyword_rules",
        "lifecycle": label,
        "event_type": event,
        "evidence_source": selected_source,
        "evidence": [evidence[:180]] if evidence else [],
        "reason_zh": reason,
        "input_hash": hashlib.sha256((title + "\n" + text).encode("utf-8")).hexdigest(),
        "rule_version": RULE_VERSION,
        "analyzed_at": now.isoformat(timespec="seconds"),
    }


def extract_article(html):
    soup = BeautifulSoup(html, "html.parser")
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    if re.search(r"just a moment|access denied|verify you are human|captcha", title, re.I):
        return "", "challenge_page"
    if soup.select_one("#challenge-form, #cf-challenge-running"):
        return "", "challenge_page"
    text = trafilatura.extract(html, include_comments=False, include_tables=False) or ""
    return (text, "extracted") if len(text) >= 200 else ("", "short_or_missing")


def enrich_articles(items, session, new_urls=(), limit=100, budget_seconds=360, now=None):
    """Retain short evidence and retry state. Full inputs stay in memory only."""
    now = now or datetime.now(timezone.utc)
    deadline = time.monotonic() + budget_seconds
    new_urls = set(new_urls)
    ordered = sorted(items, key=lambda item: (item.get("norm_url") in new_urls, item.get("date", "")), reverse=True)
    requests_made = 0
    changed = 0
    blocked_sources = set()
    for item in ordered:
        previous = item.get("analysis") or {}
        rss_text = item.pop("_rss_content", "")
        summary = item.pop("_rss_summary", "") or item.get("summary", "")
        source = item.get("source", "")
        text = rss_text or summary
        kind = "rss_content" if rss_text else "rss_summary"
        if not text:
            text, kind = item.get("title_en", ""), "title"
        eligible = source in HTML_SOURCES and not rss_text
        retry = item.get("body_retry") or {}
        next_at = retry.get("next_at", "")
        try:
            due = not next_at or datetime.fromisoformat(next_at) <= now
        except (TypeError, ValueError):
            due = True
        current = previous.get("rule_version") == RULE_VERSION
        if current and previous.get("body_status") == "extracted" and not due:
            continue
        body_status = "rss_available" if rss_text else previous.get("body_status", "summary_only")
        can_request = eligible and due and retry.get("attempts", 0) < 3 and source not in blocked_sources
        remaining = deadline - time.monotonic()
        if can_request and requests_made < limit and remaining > 2:
            requests_made += 1
            try:
                response = session.get(item["url"], timeout=min(12, max(1, remaining - 1)))
                body_status = f"http_{response.status_code}"
                if response.status_code == 200:
                    article_text, body_status = extract_article(response.text)
                    if article_text:
                        text, kind = article_text, "article_html"
                if response.status_code in (403, 429):
                    blocked_sources.add(source)
            except requests.RequestException as exc:
                body_status = type(exc).__name__
            except (ValueError, TypeError) as exc:
                body_status = "extraction_" + type(exc).__name__
            attempts = 0 if body_status == "extracted" else retry.get("attempts", 0) + 1
            hours = 72 if body_status == "extracted" else (12, 24, 72)[min(attempts - 1, 2)]
            item["body_retry"] = {
                "attempts": attempts,
                "next_at": (now + timedelta(hours=hours)).isoformat(timespec="seconds"),
                "last_error": None if body_status == "extracted" else body_status,
            }
            time.sleep(min(1.0, max(0, deadline - time.monotonic())))
        candidate = analyze_text(item, text, kind, now)
        candidate["body_status"] = body_status
        if current and previous.get("body_status") == "extracted" and body_status != "extracted":
            # Retain the last useful evidence when a later request fails.
            continue
        comparable = {key: value for key, value in candidate.items() if key != "analyzed_at"}
        old_comparable = {key: value for key, value in previous.items() if key != "analyzed_at"}
        if comparable != old_comparable:
            item["analysis"] = candidate
            item["lifecycle"] = candidate["lifecycle"]
            changed += 1
    return {"analysis_changed": changed, "html_requests": requests_made}
