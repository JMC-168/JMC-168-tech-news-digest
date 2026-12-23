#!/usr/bin/env python3
"""Measure article access and RSS fallback using five samples per source."""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import time
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import requests
import trafilatura
from bs4 import BeautifulSoup

from update_digest import (
    CACHE_PATH,
    RSS_SOURCES,
    SOURCES_ORDER,
    TECH_ADVISOR_URL,
    USER_AGENT,
    classify_lifecycle,
    clean_text,
    norm_url,
    parse_pubdate,
)


SAMPLE_TYPES = {
    "launch": r"\b(launch\w*|announc\w*|unveil\w*|pre-order|goes official)\b",
    "leak": r"\b(leak\w*|rumou?r\w*|certif\w*|upcoming)\b",
    "review": r"\b(review|hands-on|teardown|tested)\b",
    "update": r"\b(update|firmware|patch|rollout)\b",
    "deal": r"\b(deal|discount|sale|coupon|bundle)\b",
}


def request_page(session, url, timeout):
    started = time.monotonic()
    try:
        response = session.get(url, timeout=timeout)
        return response, round(time.monotonic() - started, 2), ""
    except requests.RequestException as exc:
        return None, round(time.monotonic() - started, 2), type(exc).__name__


def parse_feed(content):
    root = ET.fromstring(content)
    items = []
    for entry in root.findall(".//item"):
        url = (entry.findtext("link") or "").strip()
        if not url.startswith(("https://", "http://")):
            continue
        full_html = entry.findtext("{http://purl.org/rss/1.0/modules/content/}encoded") or ""
        items.append({
            "url": url,
            "title_en": clean_text(entry.findtext("title") or "", max_len=300),
            "published_raw": entry.findtext("pubDate") or "",
            "date": parse_pubdate(entry.findtext("pubDate"))[0] if entry.findtext("pubDate") else "",
            "rss_summary": clean_text(entry.findtext("description") or "", max_len=0),
            "rss_content": clean_text(full_html, max_len=0),
        })
    return items


def select_samples(candidates, count=5):
    """Include an available example for each event type, then fill by date."""
    ordered = sorted(candidates, key=lambda item: item.get("date", ""), reverse=True)
    chosen = {}
    for pattern in SAMPLE_TYPES.values():
        match = next((item for item in ordered if norm_url(item["url"]) not in chosen
                      and re.search(pattern, item.get("title_en", ""), re.I)), None)
        if match:
            chosen[norm_url(match["url"])] = match
        if len(chosen) == count:
            return list(chosen.values())
    for item in ordered:
        chosen.setdefault(norm_url(item["url"]), item)
        if len(chosen) == count:
            break
    return list(chosen.values())


def load_sample_manifest(path):
    samples = json.loads(path.read_text(encoding="utf-8"))["articles"]
    expected = Counter({source: 5 for source in SOURCES_ORDER})
    if Counter(item["source"] for item in samples) != expected:
        raise ValueError("Sample manifest must contain five articles per source.")
    if len({norm_url(item["url"]) for item in samples}) != 20:
        raise ValueError("Sample manifest must contain twenty distinct article URLs.")
    return samples


def discover_samples(session, source, cached_items, timeout, fixed_samples=None):
    candidates = {norm_url(item["url"]): dict(item) for item in cached_items
                  if item.get("source") == source and item.get("url")}
    fixed_source = [item for item in (fixed_samples or []) if item["source"] == source]
    for item in fixed_source:
        candidates.setdefault(norm_url(item["url"]), dict(item))
    discovery = []
    feeds = dict(RSS_SOURCES)
    feeds["Tech Advisor"] = "https://www.techadvisor.com/feed"
    response, elapsed, error = request_page(session, feeds[source], timeout)
    record = {"url": feeds[source], "http_status": response.status_code if response is not None else None,
              "elapsed_seconds": elapsed, "error": error, "items": 0}
    if response is not None and response.status_code == 200:
        try:
            feed_items = parse_feed(response.content)
            record["items"] = len(feed_items)
            for item in feed_items:
                key = norm_url(item["url"])
                candidates[key] = {**candidates.get(key, {}), **item}
        except ET.ParseError:
            record["error"] = "invalid_rss_xml"
    discovery.append(record)
    if source == "Tech Advisor" and len(candidates) < 5:
        response, elapsed, error = request_page(session, TECH_ADVISOR_URL, timeout)
        record = {"url": TECH_ADVISOR_URL, "http_status": response.status_code if response is not None else None,
                  "elapsed_seconds": elapsed, "error": error, "items": 0}
        if response is not None and response.status_code == 200:
            soup = BeautifulSoup(response.text, "html.parser")
            for anchor in soup.select("h2 a[href], h3 a[href]"):
                url = requests.compat.urljoin(TECH_ADVISOR_URL, anchor["href"])
                if "/article/" in url and "techadvisor.com/" in url:
                    candidates.setdefault(norm_url(url), {"url": url, "title_en": anchor.get_text(" ", strip=True)})
                    record["items"] += 1
        discovery.append(record)
    if fixed_source:
        return [candidates[norm_url(item["url"])] for item in fixed_source], discovery
    return select_samples(list(candidates.values())), discovery


def inspect_html(html):
    soup = BeautifulSoup(html, "html.parser")
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    challenge = bool(re.search(r"just a moment|access denied|verify you are human|attention required|captcha", title, re.I))
    challenge = challenge or soup.select_one("#challenge-form, #cf-challenge-running") is not None
    if challenge:
        return {"html_quality": "challenge_page", "html_characters": 0, "html_excerpt": ""}
    text = trafilatura.extract(html, include_comments=False, include_tables=False) or ""
    return {
        "html_quality": "text_candidate" if len(text) >= 200 else "short_or_missing",
        "html_characters": len(text),
        "html_excerpt": text[:180],
    }


def fallback_result(item, html_quality):
    """Report where evidence is available without treating length as completeness."""
    if item.get("rss_content"):
        return "rss_content_candidate", item["rss_content"][:180]
    if html_quality == "text_candidate":
        return "article_html_candidate", ""
    summary = item.get("rss_summary") or item.get("summary") or ""
    if summary:
        return "summary", summary[:180]
    return "title", item.get("title_en", "")[:180]


def probe_article(session, source, item, timeout):
    response, elapsed, error = request_page(session, item["url"], timeout)
    result = {
        "source": source,
        "url": item["url"],
        "title": item.get("title_en", ""),
        "date": item.get("date", ""),
        "published_raw": item.get("published_raw", ""),
        "http_status": response.status_code if response is not None else None,
        "final_url": response.url if response is not None else "",
        "elapsed_seconds": elapsed,
        "error": error,
        "html_quality": "not_available",
        "html_characters": 0,
        "html_excerpt": "",
        "rss_content_characters": len(item.get("rss_content", "")),
        "rss_summary_characters": len(item.get("rss_summary", "")),
        "cached_summary_available": bool(item.get("summary")),
    }
    if response is not None and response.status_code == 200:
        result.update(inspect_html(response.text))
    result["evidence_source"], result["evidence_excerpt"] = fallback_result(item, result["html_quality"])
    if result["evidence_source"] == "article_html_candidate":
        result["evidence_excerpt"] = result["html_excerpt"]
    result["rule_label"] = classify_lifecycle(item.get("title_en", ""), item.get("rss_summary") or item.get("summary", ""))
    result["review_required"] = True
    return result


def write_reports(output, report):
    output.mkdir(parents=True, exist_ok=True)
    (output / "results.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    rows = report["articles"]
    if rows:
        with (output / "results.csv").open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    lines = ["# 新闻源抓取验证", "", f"运行环境：{report['environment']}。预期 20 条，实际 {len(rows)} 条。", "",
             "正文候选需要人工检查短摘录与原文，字符数仅用于初筛。RSS content 也需要核验是否截断。", "",
             "| 来源 | 样本/目标 | HTTP 200 | HTML 正文候选 | RSS content 候选 | 摘要/标题兜底 |",
             "|---|---:|---:|---:|---:|---:|"]
    for source in SOURCES_ORDER:
        samples = [row for row in rows if row["source"] == source]
        evidence = Counter(row["evidence_source"] for row in samples)
        lines.append(f"| {source} | {len(samples)}/5 | {sum(row['http_status'] == 200 for row in samples)} | "
                     f"{sum(row['html_quality'] == 'text_candidate' for row in samples)} | "
                     f"{evidence['rss_content_candidate']} | {evidence['summary'] + evidence['title']} |")
    lines.extend(["", "## 样本与访问结果", "", "| 来源 | 链接 | HTTP | HTML 提取 | 证据来源 |", "|---|---|---:|---|---|"])
    for row in rows:
        lines.append(f"| {row['source']} | [原文]({row['url']}) | {row['http_status'] or row['error']} | "
                     f"{row['html_quality']} | {row['evidence_source']} |")
    lines.extend(["", "发现阶段的状态、样本不足原因和短摘录见 results.json。该测试的规则标签是现有逻辑的初判结果。"])
    (output / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--timeout", type=int, default=20)
    parser.add_argument("--samples-file", type=Path, help="Replay a fixed set of twenty article URLs.")
    args = parser.parse_args()
    fixed_samples = load_sample_manifest(args.samples_file) if args.samples_file else None
    cached_items = json.loads(CACHE_PATH.read_text(encoding="utf-8")).get("items", [])
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT})
    report = {
        "environment": "github_actions" if os.environ.get("GITHUB_ACTIONS") == "true" else "local",
        "started_at": datetime.now(timezone.utc).isoformat(),
        "discovery": {},
        "articles": [],
        "samples": [],
    }
    source_samples = {}
    for source in SOURCES_ORDER:
        samples, discovery = discover_samples(session, source, cached_items, args.timeout, fixed_samples)
        report["discovery"][source] = {"requests": discovery, "selected": len(samples), "shortfall": 5 - len(samples)}
        source_samples[source] = samples
        report["samples"].extend({"source": source, "url": item["url"], "title_en": item.get("title_en", "")} for item in samples)
    write_reports(args.output_dir, report)
    for source in SOURCES_ORDER:
        for item in source_samples[source]:
            time.sleep(1.5)
            row = probe_article(session, source, item, args.timeout)
            report["articles"].append(row)
            write_reports(args.output_dir, report)
            print(f"{source}: HTTP {row['http_status']} / {row['html_quality']} / {row['evidence_source']}", flush=True)
    report["finished_at"] = datetime.now(timezone.utc).isoformat()
    write_reports(args.output_dir, report)
    print(f"Results: {args.output_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
