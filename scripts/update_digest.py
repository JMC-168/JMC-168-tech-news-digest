#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
每 12 小时科技资讯 HTML 汇总自动更新脚本（GitHub Actions 版）
------------------------------------------------------
- 抓取策略：RSS 优先 + data/cache.json 增量合并 + 优雅兜底
  1. Notebookcheck : https://www.notebookcheck.net/News.152.100.html (RSS 2.0, ~500 条 / ~7.66 天)
  2. PhoneArena    : https://www.phonearena.com/feed (RSS 2.0, ~50 条 / ~3.78 天)
  3. Android Headlines: https://www.androidheadlines.com/feed (RSS 2.0, ~35 条 / ~1.13 天，含 content:encoded)
  4. Tech Advisor  : https://www.techadvisor.com/news/tablets (HTML 列表兜底；若遇 403/拦截优雅跳过并保留缓存)
- 零 Key 可用；若设置环境变量 GEMINI_API_KEY，仅对新增且无中文标题的文章调用 Gemini API 批量翻译。
- 从 template.html 渲染生成根目录 index.html，并同步更新 data/cache.json 与 data/version.txt。
"""

from __future__ import annotations

import argparse
import email.utils
import html
import json
import os
import re
import sys
import tempfile
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import requests
from bs4 import BeautifulSoup

from article_analysis import SOURCE_LABELS, enrich_articles

BASE_DIR = Path(__file__).resolve().parent.parent
TEMPLATE_PATH = BASE_DIR / "template.html"
CACHE_PATH = BASE_DIR / "data" / "cache.json"
VERSION_PATH = BASE_DIR / "data" / "version.txt"
DEFAULT_OUTPUT = BASE_DIR / "index.html"

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)

RSS_SOURCES = [
    ("Notebookcheck", "https://www.notebookcheck.net/News.152.100.html"),
    ("PhoneArena", "https://www.phonearena.com/feed"),
    ("Android Headlines", "https://www.androidheadlines.com/feed"),
    ("Tech Advisor", "https://www.techadvisor.com/feed"),
]
TECH_ADVISOR_URL = "https://www.techadvisor.com/news/tablets"

CAT_ORDER = [
    ("cat-phone", "手机", "Smartphones & Mobile"),
    ("cat-wearable", "手表与穿戴", "Wearables & Smartwatches"),
    ("cat-tablet", "平板与阅读器", "Tablets & E-Readers"),
    ("cat-audio", "音频与耳机", "Audio & Headphones"),
    ("cat-pc", "笔记本与 PC 硬件", "Laptops & PC Hardware"),
    ("cat-gaming", "游戏与主机", "Gaming & Consoles"),
    ("cat-ai-soft", "AI、系统与软件", "AI, OS & Software"),
    ("cat-deals-carrier", "促销与运营商", "Deals & Carriers"),
    ("cat-home-mobility", "电视、影像与智能硬件", "TV, Imaging & Smart Hardware"),
    ("cat-other", "其他科技资讯", "Other Tech News"),
]
CAT_NAME_MAP = {cid: cname for cid, cname, _ in CAT_ORDER}

SITE_CLASS_MAP = {
    "PhoneArena": "site-pa",
    "Notebookcheck": "site-nc",
    "Android Headlines": "site-ah",
    "Tech Advisor": "site-ta",
}

LC_META = {
    "new": ("lc-upcoming", "新品 / 即将发布"),
    "old": ("lc-existing", "老产品 / 现有产品"),
    "other": ("lc-other", "非硬件 / 其他"),
}

SOURCES_ORDER = ["PhoneArena", "Notebookcheck", "Android Headlines", "Tech Advisor"]


def norm_url(url: str) -> str:
    return (url or "").strip().lower().rstrip("/")


def clean_text(raw: str, max_len: int = 240) -> str:
    if not raw:
        return ""
    txt = BeautifulSoup(html.unescape(raw), "html.parser").get_text(" ", strip=True)
    txt = re.sub(r"\s+", " ", txt).strip()
    if max_len and len(txt) > max_len:
        txt = txt[: max_len - 1].rstrip() + "…"
    return txt


def parse_pubdate(raw: str) -> tuple[str, str, bool]:
    """返回 (YYYY-MM-DD, display_date, is_cet_boundary)."""
    if not raw:
        today = datetime.now(timezone(timedelta(hours=-8))).strftime("%Y-%m-%d")
        return today, today, False
    try:
        dt = email.utils.parsedate_to_datetime(raw.strip())
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        is_cet = dt.utcoffset() == timedelta(hours=1)
        d_str = dt.strftime("%Y-%m-%d")
        disp = f"{d_str} CET" if is_cet else d_str
        return d_str, disp, is_cet
    except Exception:
        m = re.search(r"(\d{4}-\d{2}-\d{2})", raw)
        d_str = m.group(1) if m else datetime.now().strftime("%Y-%m-%d")
        return d_str, d_str, False


def classify_category(title_en: str, summary: str = "", source: str = "") -> str:
    text = f"{title_en} {summary}".lower()
    if source == "Tech Advisor" and re.search(r"\b(tablet|ipad|tab|kindle|e-?reader)\b", text):
        return "cat-tablet"
    # 汽车/电动车明确归入其他科技资讯
    if re.search(r"\b(ev|electric vehicle|tesla|byd|bmw|mercedes|audi|ford|rivian|car|suv|scooter|e-bike)\b", text):
        return "cat-other"
    if re.search(r"\b(deal|deals|discount|save \$|off at|sale|bundle|humble bundle|coupon|promo|carrier|t-mobile|verizon|at&t|mint mobile|plan)\b", text):
        return "cat-deals-carrier"
    if re.search(r"\b(game|gaming|gta|playstation|ps5|xbox|nintendo|switch|steam|epic games|free game|handheld|rpg|dlc)\b", text):
        return "cat-gaming"
    if re.search(r"\b(watch|garmin|fitbit|casio|g-shock|smartwatch|band|ring|wearable|whoop|amazfit|suunto)\b", text):
        return "cat-wearable"
    if re.search(r"\b(tablet|ipad|galaxy tab|kindle|kobo|boox|e-?reader|remarkable)\b", text):
        return "cat-tablet"
    if re.search(r"\b(earbud|headphone|airpods|buds|speaker|soundbar|anc|audio|wh-1000|wf-1000)\b", text):
        return "cat-audio"
    if re.search(r"\b(laptop|notebook|macbook|thinkpad|dell|lenovo|hp |asus|acer|ryzen|intel|nvidia|rtx|gpu|cpu|ssd|ram|monitor|mini pc|pc |desktop|keyboard|mouse)\b", text):
        return "cat-pc"
    if re.search(r"\b(tv|oled tv|projector|camera|drone|vacuum|robovac|robot|smart home|echo|router|nas|power station|anker|bluetti|ecoflow|3d printer)\b", text):
        return "cat-home-mobility"
    if re.search(r"\b(ios|android \d+|one ui|windows|macos|linux|chrome|safari|ai |gemini|chatgpt|openai|claude|llm|app |software|browser|security|breach|settlement|lawsuit|patent|privacy)\b", text):
        return "cat-ai-soft"
    if re.search(r"\b(phone|smartphone|iphone|galaxy|pixel|oneplus|xiaomi|redmi|oppo|vivo|motorola|razr|fold|flip|nothing phone|honor|realme|snapdragon|exynos|dimensity|pixel \d+)\b", text):
        return "cat-phone"
    return "cat-other"


def classify_lifecycle(title_en: str, summary: str = "") -> str:
    text = f"{title_en} {summary}".lower()
    # 优先级 1：更新/促销/降价/拆解/召回/安全预警 -> old
    if re.search(r"\b(update|firmware|patch|rollout|deal|discount|sale|off|price drop|save \$|coupon|bundle|teardown|recall|vulnerability|bug fix|security flaw)\b", text):
        return "old"
    # 优先级 2：爆料/泄露/现身/认证/预售/即将发布/新款升级 -> new
    if re.search(r"\b(leak|leaked|rumor|rumour|renders|hands-on|unboxing|teaser|teases|upcoming|set to launch|confirmed|launch|announces|announced|unveils|unveiled|certification|fcc|geekbench|customs|first look|preview|next-gen|to feature|reportedly|spotted)\b", text):
        return "new"
    # 优先级 3：非硬件、运营商、AI/软件、游戏、诉讼等 -> other
    if re.search(r"\b(lawsuit|settlement|patent|court|judge|attorney|ftc|fcc|ai |chatgpt|gemini|openai|app |game|gta|epic games|steam|dlc|trailer|netflix|movie|show|carrier|outage|privacy|breach|hack)\b", text):
        return "other"
    # 优先级 4：其余归为老产品/现有产品
    return "old"


def extract_first_img(html_fragment: str) -> str:
    if not html_fragment:
        return ""
    soup = BeautifulSoup(html_fragment, "html.parser")
    img = soup.find("img")
    if img and img.get("src", "").startswith("http"):
        return img["src"].strip()
    return ""


def fetch_rss(source_name: str, url: str, timeout: int = 25) -> tuple[list[dict[str, Any]], str | None]:
    headers = {"User-Agent": USER_AGENT, "Accept": "application/rss+xml, application/xml, text/xml;q=0.9, */*;q=0.8"}
    try:
        resp = requests.get(url, headers=headers, timeout=timeout)
        if resp.status_code != 200:
            return [], f"HTTP {resp.status_code}"
        root = ET.fromstring(resp.content)
    except Exception as exc:
        return [], str(exc)

    ns = {
        "content": "http://purl.org/rss/1.0/modules/content/",
        "media": "http://search.yahoo.com/mrss/",
    }
    items_out: list[dict[str, Any]] = []
    for item in root.findall(".//item"):
        title_en = clean_text(item.findtext("title") or "", max_len=300)
        link = (item.findtext("link") or "").strip()
        if not title_en or not link.startswith("http"):
            continue
        pub_raw = item.findtext("pubDate") or ""
        date_iso, date_disp, _ = parse_pubdate(pub_raw)
        desc_raw = item.findtext("description") or ""
        content_encoded = item.findtext("content:encoded", default="", namespaces=ns) or ""

        # 提取缩略图：enclosure > media:content > content:encoded <img> > description <img>
        img_url = ""
        enc = item.find("enclosure")
        if enc is not None and enc.get("url", "").startswith("http"):
            etype = (enc.get("type") or "").lower()
            if not etype or etype.startswith("image/"):
                img_url = enc.get("url").strip()
        if not img_url:
            mc = item.find("media:content", ns)
            if mc is not None and mc.get("url", "").startswith("http"):
                img_url = mc.get("url").strip()
        if not img_url:
            mt = item.find("media:thumbnail", ns)
            if mt is not None and mt.get("url", "").startswith("http"):
                img_url = mt.get("url").strip()
        if not img_url:
            img_url = extract_first_img(content_encoded) or extract_first_img(desc_raw)

        # 提取导语摘要
        raw_sum = content_encoded if (source_name == "Android Headlines" and content_encoded) else desc_raw
        summary = clean_text(raw_sum, max_len=200)
        cat_id = classify_category(title_en, summary, source=source_name)
        lc = classify_lifecycle(title_en, summary)

        items_out.append({
            "url": link,
            "norm_url": norm_url(link),
            "title_zh": "",
            "title_en": title_en,
            "summary": summary,
            "_rss_summary": clean_text(desc_raw, max_len=0),
            "_rss_content": clean_text(content_encoded, max_len=0),
            "date": date_iso,
            "date_display": date_disp,
            "region": "美国",
            "source": source_name,
            "category": cat_id,
            "category_name": CAT_NAME_MAP[cat_id],
            "lifecycle": lc,
            "is_featured": False,
            "img": img_url,
        })
    return items_out, None


def fetch_tech_advisor(timeout: int = 25) -> tuple[list[dict[str, Any]], str | None]:
    headers = {"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml"}
    try:
        resp = requests.get(TECH_ADVISOR_URL, headers=headers, timeout=timeout)
        if resp.status_code != 200:
            return [], f"HTTP {resp.status_code}"
        soup = BeautifulSoup(resp.text, "html.parser")
    except Exception as exc:
        return [], str(exc)

    items_out: list[dict[str, Any]] = []
    seen = set()
    cards = soup.select("article, .card, .item, li.river-item, .article-item")
    print(f"[INFO] Tech Advisor HTTP {resp.status_code}: matched {len(cards)} candidate DOM nodes")
    for card in cards:
        a = card.select_one("h2 a[href], h3 a[href], a[href*='/article/'], a[href*='/news/']")
        if not a:
            continue
        href = a.get("href", "").strip()
        if href.startswith("/"):
            href = "https://www.techadvisor.com" + href
        if not href.startswith("http") or href.rstrip("/") == TECH_ADVISOR_URL.rstrip("/"):
            continue
        nurl = norm_url(href)
        if nurl in seen:
            continue
        seen.add(nurl)
        title_en = clean_text(a.get_text(" ", strip=True), max_len=300)
        if len(title_en) < 12:
            continue
        img = card.select_one("img")
        img_url = ""
        if img:
            cand = img.get("data-src") or img.get("src") or ""
            if cand.startswith("http"):
                img_url = cand.strip()
        time_el = card.select_one("time[datetime]")
        date_iso, date_disp, _ = parse_pubdate(time_el.get("datetime", "") if time_el else "")
        desc_el = card.select_one("p, .excerpt")
        summary = clean_text(desc_el.get_text(" ", strip=True) if desc_el else "", max_len=200)
        cat_id = classify_category(title_en, summary, source="Tech Advisor")
        lc = classify_lifecycle(title_en, summary)
        items_out.append({
            "url": href,
            "norm_url": nurl,
            "title_zh": "",
            "title_en": title_en,
            "summary": summary,
            "date": date_iso,
            "date_display": date_disp,
            "region": "美国",
            "source": "Tech Advisor",
            "category": cat_id,
            "category_name": CAT_NAME_MAP[cat_id],
            "lifecycle": lc,
            "is_featured": False,
            "img": img_url,
        })
    return items_out, None


def translate_with_gemini(new_items: list[dict[str, Any]], api_key: str) -> int:
    """使用 Gemini REST API 批量翻译新增文章的中文标题（失败时优雅降级）。"""
    if not new_items or not api_key:
        return 0
    translated = 0
    endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent?key={api_key}"
    batch_size = 25
    for start in range(0, len(new_items), batch_size):
        batch = new_items[start : start + batch_size]
        lines = [f"{i}. {it['title_en']}" for i, it in enumerate(batch, 1)]
        prompt = (
            "请把以下科技新闻英文标题翻译成简洁自然的简体中文标题，"
            "保留品牌和型号原文（如 iPhone 18、Galaxy S27 Ultra、Razr Flex 27），"
            "只返回 JSON 数组，每项格式为 {\"i\": 序号, \"zh\": \"中文标题\"}，不要输出多余文字：\n\n"
            + "\n".join(lines)
        )
        try:
            resp = requests.post(
                endpoint,
                json={"contents": [{"parts": [{"text": prompt}]}]},
                timeout=45,
            )
            if resp.status_code != 200:
                print(f"[WARN] Gemini API HTTP {resp.status_code}, skipping translation batch.")
                continue
            text = (
                resp.json()
                .get("candidates", [{}])[0]
                .get("content", {})
                .get("parts", [{}])[0]
                .get("text", "")
            )
            m = re.search(r"\[.*\]", text, re.S)
            if not m:
                continue
            arr = json.loads(m.group(0))
            for obj in arr:
                idx = int(obj.get("i", 0)) - 1
                zh = (obj.get("zh") or "").strip()
                if 0 <= idx < len(batch) and zh:
                    batch[idx]["title_zh"] = zh
                    translated += 1
        except Exception as exc:
            print(f"[WARN] Gemini translation batch failed: {exc}")
    return translated


def esc(s: str) -> str:
    return html.escape(s or "", quote=True)

def split_mixed_title(title_zh: str, title_en: str) -> tuple[str, str]:
    """若中文标题末尾误拼接了整段英文原题（如 `中文（English...）`），自动拆分为独立中/英文。"""
    tz = (title_zh or "").strip()
    te = (title_en or "").strip()
    m = re.match(r"^(.*?)（([A-Za-z0-9][^（）]{18,})）\s*$", tz)
    if m:
        cn_part = m.group(1).strip()
        en_part = m.group(2).strip()
        ascii_ratio = sum(1 for ch in en_part if ord(ch) < 128) / max(len(en_part), 1)
        if cn_part and ascii_ratio > 0.85 and re.search(r"[\u4e00-\u9fff]", cn_part):
            if not te or te == tz:
                return cn_part, en_part
            if en_part.lower() in te.lower() or te.lower() in en_part.lower():
                return cn_part, te
    return tz or te, te


def build_dup_lookup(items: list[dict[str, Any]], clusters: list[dict[str, Any]]) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    by_url = {it["norm_url"]: it for it in items}
    active_clusters = []
    dup_by_url: dict[str, dict[str, Any]] = {}
    for c_idx, c in enumerate(clusters):
        c_urls = [norm_url(u) for u in c.get("urls", [])]
        matched = [by_url[u] for u in c_urls if u in by_url]
        if len(matched) < 2:
            continue
        matched.sort(key=lambda x: x.get("date", ""), reverse=True)
        sources = sorted({x["source"] for x in matched if x.get("source")})
        cross = len(sources) > 1
        active_clusters.append({
            "title": c.get("title", "热点事件"),
            "urls": [x["url"] for x in matched],
        })
        panel_id = f"dup-panel-{c_idx}"
        for it in matched:
            others = [x for x in matched if x["norm_url"] != it["norm_url"]]
            dup_by_url[it["norm_url"]] = {
                "panel_id": f"{panel_id}-{abs(hash(it['norm_url'])) % 100000}",
                "count": len(matched),
                "cross": cross,
                "title": c.get("title", "热点事件"),
                "others": others,
            }
    return dup_by_url, active_clusters


def render_dup_html(dup: dict[str, Any] | None) -> tuple[str, str, str]:
    if not dup:
        return "", "", ""
    cls = "dup-badge dup-cross" if dup["cross"] else "dup-badge dup-same"
    label = f"同款 ×{dup['count']}"
    kind = "跨站点事件" if dup["cross"] else "同站连续报道"
    attrs = f' data-dup-count="{dup["count"]}" data-dup-label="{esc(label)}"'
    btn = (
        f'<button aria-expanded="false" class="{cls}" data-dup-target="{esc(dup["panel_id"])}" '
        f'title="事件：{esc(dup["title"])}" type="button">{esc(label)}</button>'
    )
    li_parts = []
    for o in dup["others"]:
        scls = SITE_CLASS_MAP.get(o["source"], "site-nc")
        t_disp = o["title_zh"] or o["title_en"]
        li_parts.append(
            f'<li><span class="site-pill {scls} dup-site">{esc(o["source"])}</span>'
            f'<span class="dup-date">{esc(o["date"])}</span>'
            f'<a class="dup-link" href="{esc(o["url"])}" rel="noopener noreferrer" target="_blank">{esc(t_disp)}</a></li>'
        )
    panel = (
        f'<div class="dup-panel is-hidden" id="{esc(dup["panel_id"])}">'
        f'<div class="dup-panel-title">事件：{esc(dup["title"])}（共 {dup["count"]} 篇，{kind}）：</div>'
        f'<ul class="dup-list">{"".join(li_parts)}</ul></div>'
    )
    return attrs, btn, panel


def render_analysis(it: dict[str, Any]) -> str:
    analysis = it.get("analysis") or {}
    if not analysis.get("rule_version"):
        return ""
    source = SOURCE_LABELS.get(analysis.get("evidence_source"), "待补充")
    quotes = "".join(f'<blockquote>{esc(text)}</blockquote>' for text in analysis.get("evidence", [])[:2])
    return (
        f'<details class="article-analysis"><summary>判断依据 · {esc(source)} · 规则初判</summary>'
        f'<p>{esc(analysis.get("reason_zh", ""))}</p>{quotes}'
        f'<small>分析时间 {esc(analysis.get("analyzed_at", ""))}</small></details>'
    )


def analysis_attributes(it: dict[str, Any]) -> str:
    return ' data-analysis="' + esc(json.dumps(it.get("analysis") or {}, ensure_ascii=False)) + '"'


def render_feat_card(it: dict[str, Any], dup: dict[str, Any] | None) -> str:
    lc_cls, lc_lbl = LC_META.get(it["lifecycle"], LC_META["other"])
    s_cls = SITE_CLASS_MAP.get(it["source"], "site-nc")
    t_zh, t_en = split_mixed_title(it.get("title_zh", ""), it.get("title_en", ""))
    attrs, dup_btn, dup_panel = render_dup_html(dup)
    media = (
        f'<div class="feat-media"><img alt="{esc(t_zh)}" class="feat-img" loading="lazy" '
        f'referrerpolicy="no-referrer" src="{esc(it["img"])}"/></div>'
        if it.get("img")
        else '<div class="feat-media feat-media-empty"><div class="img-placeholder">暂无配图</div></div>'
    )
    sum_html = f'<p class="feat-sum">{esc(it["summary"])}</p>' if it.get("summary") else ""
    en_html = f'<div class="feat-en">{esc(t_en)}</div>' if t_en and t_en != t_zh else ""
    return (
        f'<article class="feat-card" data-date="{esc(it["date"])}" data-fav-key="{esc(it["norm_url"])}" '
        f'data-lifecycle="{esc(it["lifecycle"])}" data-region="{esc(it["region"])}" data-source="{esc(it["source"])}"{attrs}{analysis_attributes(it)}>'
        f'{media}<div class="feat-body"><div class="meta-row">'
        f'<span class="pill-featured">详稿</span><span class="lc-pill {lc_cls}">{esc(lc_lbl)}</span>'
        f'<span class="site-pill {s_cls}">{esc(it["source"])}</span>'
        f'<span class="meta-date">{esc(it.get("date_display") or it["date"])}</span>'
        f'<button aria-pressed="false" class="fav-btn" data-fav-key="{esc(it["norm_url"])}" '
        f'title="收藏/取消收藏（保存在当前浏览器）" type="button">☆ 收藏</button>{dup_btn}</div>'
        f'<h3 class="feat-title"><a class="feat-title-link" href="{esc(it["url"])}" rel="noopener noreferrer" target="_blank">{esc(t_zh)}</a></h3>'
        f'{en_html}{sum_html}{render_analysis(it)}'
        f'<div class="feat-foot"><a class="read-more" href="{esc(it["url"])}" rel="noopener noreferrer" target="_blank">原文 ↗</a></div>'
        f'{dup_panel}</div></article>'
    )


def render_row_item(it: dict[str, Any], dup: dict[str, Any] | None) -> str:
    lc_cls, lc_lbl = LC_META.get(it["lifecycle"], LC_META["other"])
    s_cls = SITE_CLASS_MAP.get(it["source"], "site-nc")
    t_zh, t_en = split_mixed_title(it.get("title_zh", ""), it.get("title_en", ""))
    attrs, dup_btn, dup_panel = render_dup_html(dup)
    thumb = (
        f'<img alt="{esc(t_zh)}" class="row-thumb" loading="lazy" referrerpolicy="no-referrer" src="{esc(it["img"])}"/>'
        if it.get("img")
        else '<span class="row-thumb row-thumb-empty">无图</span>'
    )
    en_html = f'<div class="row-en">{esc(t_en)}</div>' if t_en and t_en != t_zh else ""
    return (
        f'<li class="row-item" data-date="{esc(it["date"])}" data-fav-key="{esc(it["norm_url"])}" '
        f'data-lifecycle="{esc(it["lifecycle"])}" data-region="{esc(it["region"])}" data-source="{esc(it["source"])}"{attrs}{analysis_attributes(it)}>'
        f'{thumb}<div class="row-main"><a class="row-title" href="{esc(it["url"])}" rel="noopener noreferrer" target="_blank">{esc(t_zh)}</a>'
        f'{en_html}{render_analysis(it)}</div><div class="row-meta"><span class="lc-pill {lc_cls}">{esc(lc_lbl)}</span>'
        f'<span class="site-pill {s_cls}">{esc(it["source"])}</span>'
        f'<span class="meta-date">{esc(it.get("date_display") or it["date"])}</span>'
        f'<button aria-pressed="false" class="fav-btn" data-fav-key="{esc(it["norm_url"])}" '
        f'title="收藏/取消收藏（保存在当前浏览器）" type="button">☆ 收藏</button>{dup_btn}</div>{dup_panel}</li>'
    )


def render_html(items: list[dict[str, Any]], clusters: list[dict[str, Any]], version: int, output_path: Path) -> None:
    tpl = TEMPLATE_PATH.read_text(encoding="utf-8")
    items_sorted = sorted(items, key=lambda x: (x.get("date", ""), 1 if x.get("is_featured") else 0), reverse=True)

    total = len(items_sorted)
    feat_count = sum(1 for x in items_sorted if x.get("is_featured"))
    arch_count = total - feat_count
    img_count = sum(1 for x in items_sorted if x.get("img"))
    img_pct = (img_count / total * 100) if total else 0.0

    src_counts = Counter(x["source"] for x in items_sorted)
    date_counts = Counter(x["date"] for x in items_sorted if x.get("date"))
    cat_counts = Counter(x["category"] for x in items_sorted)

    dates_sorted = sorted(date_counts.keys())
    min_d = dates_sorted[0] if dates_sorted else datetime.now().strftime("%Y-%m-%d")
    max_d = dates_sorted[-1] if dates_sorted else min_d
    non_cet_dates = [d for d in dates_sorted if not any(x["date"] == d and "CET" in x.get("date_display", "") for x in items_sorted)]
    main_max = non_cet_dates[-1] if non_cet_dates else max_d
    has_cet = max_d != main_max

    short_range = f"{min_d} 至 {main_max[5:]}"
    kicker = f"{min_d} 至 {main_max}" + (f" · 含 {max_d[5:]} CET 边界" if has_cet else "")
    src_summary = " · ".join(f"{s} {src_counts.get(s, 0)} 篇" for s in SOURCES_ORDER if src_counts.get(s, 0) > 0)
    hero_sub = (
        f"共 {total} 篇（{src_summary}） · {len(CAT_ORDER)} 大产品/主题类目 · "
        f'<span class="nowrap-phrase">实图 {img_count} 张（{img_pct:.1f}%）</span>'
    )
    analysis_counts = Counter((item.get("analysis") or {}).get("evidence_source", "legacy") for item in items_sorted)
    hero_sub += (
        f'<br><span class="analysis-overview">规则分析依据 · 原文正文 {analysis_counts["article_html"]} · '
        f'RSS 正文 {analysis_counts["rss_content"]} · 摘要/标题 {analysis_counts["rss_summary"] + analysis_counts["title"]} · '
        f'待补分析 {analysis_counts["legacy"]}</span>'
    )

    # Fold stats table
    by_date_src: dict[str, Counter[str]] = defaultdict(Counter)
    for x in items_sorted:
        by_date_src[x["date"]][x["source"]] += 1
    rows_stats = []
    for d in sorted(by_date_src.keys(), reverse=True):
        c = by_date_src[d]
        d_total = sum(c.values())
        rows_stats.append(
            f"<tr><td>{esc(d)}</td><td>{c.get('PhoneArena', 0)}</td><td>{c.get('Notebookcheck', 0)}</td>"
            f"<td>{c.get('Android Headlines', 0)}</td><td>{c.get('Tech Advisor', 0)}</td><td><b>{d_total}</b></td></tr>"
        )
    fold_stats_body = (
        '<table class="mini-table"><tr><th>日期</th><th>PhoneArena</th><th>Notebookcheck</th>'
        f'<th>Android Headlines</th><th>Tech Advisor</th><th>合计</th></tr>{"".join(rows_stats)}</table>'
    )

    # Sidebar date buttons
    date_btns = [
        f'<button aria-pressed="true" class="date-btn side-date-btn is-active" data-date-filter="all" type="button">'
        f'<span>全部时间</span><span class="nav-count">{total}</span></button>'
    ]
    for d in sorted(date_counts.keys(), reverse=True):
        lbl = f"{d} CET" if (has_cet and d == max_d) else d
        date_btns.append(
            f'<button aria-pressed="false" class="date-btn side-date-btn" data-date-filter="{esc(d)}" type="button">'
            f'<span>{esc(lbl)}</span><span class="nav-count">{date_counts[d]}</span></button>'
        )
    side_date_list = "".join(date_btns)

    # Sidebar region/source tree (all 4 sites under 美国)
    src_btns = []
    for s in SOURCES_ORDER:
        sc = src_counts.get(s, 0)
        if sc == 0:
            continue
        src_btns.append(
            f'<button aria-pressed="false" class="geo-btn side-geo-btn side-source-btn" '
            f'data-region-filter="美国" data-source-filter="{esc(s)}" type="button">'
            f'<span>{esc(s)}</span><span class="nav-count">{sc}</span></button>'
        )
    side_region_list = (
        f'<button aria-pressed="true" class="geo-btn side-geo-btn is-active" data-region-filter="all" data-source-filter="all" type="button">'
        f'<span>全部地区 / 网站</span><span class="nav-count">{total}</span></button>'
        f'<div class="geo-tree">'
        f'<button aria-pressed="false" class="geo-btn side-geo-btn side-region-btn" data-region-filter="美国" data-source-filter="all" type="button">'
        f'<span>美国</span><span class="nav-count">{total}</span></button>'
        f'<div class="geo-children">{"".join(src_btns)}</div></div>'
    )

    # Sidebar category nav links
    side_cat_list = "".join(
        f'<a class="nav-link" href="#{cid}"><span>{esc(cname)}</span><span class="nav-count">{cat_counts.get(cid, 0)}</span></a>'
        for cid, cname, _ in CAT_ORDER
    )

    # Dup lookup & clusters
    dup_by_url, active_clusters = build_dup_lookup(items_sorted, clusters)

    # Category sections HTML
    cat_sections = []
    for cid, cname, cen in CAT_ORDER:
        c_items = [x for x in items_sorted if x["category"] == cid]
        feats = [x for x in c_items if x.get("is_featured")]
        archs = [x for x in c_items if not x.get("is_featured")]
        c_imgs = sum(1 for x in c_items if x.get("img"))
        feat_html = f'<div class="feat-grid">{"".join(render_feat_card(x, dup_by_url.get(x["norm_url"])) for x in feats)}</div>' if feats else ""
        arch_html = f'<ul class="row-list">{"".join(render_row_item(x, dup_by_url.get(x["norm_url"])) for x in archs)}</ul>' if archs else ""
        cat_sections.append(
            f'<section class="cat-section" id="{cid}">'
            f'<div class="cat-head"><div class="cat-title-wrap"><h2>{esc(cname)}</h2><span class="cat-en">{esc(cen)}</span></div>'
            f'<div class="cat-meta">{len(c_items)} 篇 · {len(feats)} 篇详稿 · {c_imgs} 张实图</div></div>'
            f'{feat_html}{arch_html}</section>'
        )

    ver_label = f"当前版本：V{version}"
    bj_now = datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M")
    updated_bj_label = f"最近更新：{bj_now}（北京时间）"
    footer_text = (
        f"PhoneArena · Notebookcheck · Android Headlines · Tech Advisor · "
        f"{min_d} 至 {main_max}" + (f"（含 {max_d[5:]} CET 边界）" if has_cet else "")
        + f' · 极简分类图文版（离线纯静态 HTML） · <span class="nowrap-phrase" id="footer-version-tag">{ver_label}</span>'
        + f' · <span class="nowrap-phrase" id="footer-updated-tag">{updated_bj_label}</span>'
    )

    # Dynamic lifecycle counts (100% synced with actual items)
    lc_counts = Counter(x.get("lifecycle", "other") for x in items_sorted)
    n_new = lc_counts.get("new", 0)
    n_old = lc_counts.get("old", 0)
    n_other = lc_counts.get("other", 0)
    p_new = (n_new / total * 100) if total else 0.0
    p_old = (n_old / total * 100) if total else 0.0
    p_other = (n_other / total * 100) if total else 0.0

    # Top 3 categories with most "new" articles
    new_by_cat = Counter(x["category"] for x in items_sorted if x.get("lifecycle") == "new")
    top3_new = "、".join(f"{CAT_NAME_MAP.get(cid, cid)} {cnt}" for cid, cnt in new_by_cat.most_common(3)) or "暂无"

    # Latest full day (prefer latest non-CET date; fallback to max_d)
    latest_day = main_max
    latest_day_items = [x for x in items_sorted if x.get("date") == latest_day]
    latest_day_new = sum(1 for x in latest_day_items if x.get("lifecycle") == "new")

    # Top 5 hot clusters summary
    cluster_rows = []
    uniq_hot_urls = set()
    cross_cluster_cnt = 0
    cross_urls = set()
    by_url_map = {x["norm_url"]: x for x in items_sorted}
    for idx, c in enumerate(active_clusters):
        c_matched = [by_url_map[norm_url(u)] for u in c.get("urls", []) if norm_url(u) in by_url_map]
        srcs = sorted({x["source"] for x in c_matched if x.get("source")})
        is_cross = len(srcs) > 1
        for x in c_matched:
            uniq_hot_urls.add(x["norm_url"])
            if is_cross:
                cross_urls.add(x["norm_url"])
        if is_cross:
            cross_cluster_cnt += 1
        if idx < 5:
            kind_cls = "hb-kind-cross" if is_cross else "hb-kind-same"
            kind_lbl = "跨站" if is_cross else "同站"
            src_txt = " · ".join(srcs)
            cluster_rows.append(
                f'<button class="hb-topic-item" data-hot-idx="{idx}" type="button">'
                f'<span class="hb-kind {kind_cls}">{kind_lbl}</span>'
                f'<span class="hb-topic-main">'
                f'<span class="hb-topic-title">{esc(c.get("title", "热点事件"))}</span>'
                f'<span class="hb-topic-sub">{esc(src_txt)}</span>'
                f'</span><span class="hb-topic-num">{len(c_matched)} 篇</span></button>'
            )

    home_brief_inner = (
        f'<div class="hb-header"><span class="hb-title">重点数据简报</span>'
        f'<button class="hb-all-hot-btn" id="hb-all-hot-btn" type="button">查看全部热点 →</button></div>'
        f'<div class="hb-grid">'
        f'<div class="hb-col hb-col-lc">'
        f'<div class="hb-subhead">产品阶段占比与最新动态</div>'
        f'<button class="hb-stat-row" data-brief-lc="new" type="button">'
        f'<div class="hb-stat-top"><span class="hb-stat-name">新品 / 即将发布</span><span class="hb-stat-val hb-val-new">{n_new} 篇 · {p_new:.1f}%</span></div>'
        f'<div class="hb-bar"><span class="hb-bar-fill hb-fill-new" style="width:{p_new:.1f}%"></span></div>'
        f'<div class="hb-stat-note">新品前三类目：{esc(top3_new)}</div></button>'
        f'<button class="hb-stat-row" data-brief-lc="old" type="button">'
        f'<div class="hb-stat-top"><span class="hb-stat-name">老产品 / 现有产品</span><span class="hb-stat-val">{n_old} 篇 · {p_old:.1f}%</span></div>'
        f'<div class="hb-bar"><span class="hb-bar-fill hb-fill-old" style="width:{p_old:.1f}%"></span></div></button>'
        f'<button class="hb-stat-row" data-brief-lc="other" type="button">'
        f'<div class="hb-stat-top"><span class="hb-stat-name">非硬件 / 其他</span><span class="hb-stat-val">{n_other} 篇 · {p_other:.1f}%</span></div>'
        f'<div class="hb-bar"><span class="hb-bar-fill hb-fill-other" style="width:{p_other:.1f}%"></span></div></button>'
        f'<button class="hb-stat-row hb-latest-row" data-brief-date="{esc(latest_day)}" type="button">'
        f'<span class="hb-stat-name">最新一日动态（{esc(latest_day)}）</span>'
        f'<span class="hb-latest-val">{len(latest_day_items)} 篇（新品 {latest_day_new}）→</span></button>'
        f'</div>'
        f'<div class="hb-col hb-col-hot">'
        f'<div class="hb-subhead">多站/多次报道热点 Top 5 <span class="hb-subhead-meta">共 {len(active_clusters)} 簇 · 去重 {len(uniq_hot_urls)} 篇（跨站 {cross_cluster_cnt} 簇 / {len(cross_urls)} 篇）</span></div>'
        f'<div class="hb-topic-list">{"".join(cluster_rows)}</div>'
        f'</div></div>'
    )

    hq_lc_row = (
        f'<button class="hq-lc-btn is-active" data-home-lc="all" type="button"><span>全部资讯</span><span class="hq-lc-num">{total}</span></button>'
        f'<button class="hq-lc-btn" data-home-lc="new" type="button"><span>新品 / 即将发布</span><span class="hq-lc-num hq-num-new">{n_new}</span></button>'
        f'<button class="hq-lc-btn" data-home-lc="old" type="button"><span>老产品 / 现有产品</span><span class="hq-lc-num">{n_old}</span></button>'
        f'<button class="hq-lc-btn" data-home-lc="other" type="button"><span>非硬件 / 其他</span><span class="hq-lc-num">{n_other}</span></button>'
    )

    hq_cat_tiles = []
    for cid, cname, _ in CAT_ORDER:
        c_items = [x for x in items_sorted if x["category"] == cid]
        c_feat = sum(1 for x in c_items if x.get("is_featured"))
        c_img = sum(1 for x in c_items if x.get("img"))
        meta_txt = f"{c_feat} 篇详稿 · {c_img} 图" if c_feat > 0 else f"{c_img} 张实图"
        hq_cat_tiles.append(
            f'<button class="home-cat-tile" data-cat-target="{cid}" type="button">'
            f'<div class="home-cat-top"><span class="home-cat-name">{esc(cname)}</span><span class="home-cat-num">{len(c_items)}</span></div>'
            f'<div class="home-cat-meta">{meta_txt}</div></button>'
        )
    hq_cat_grid = "".join(hq_cat_tiles)

    replacements = {
        "__DATE_RANGE_SHORT__": short_range,
        "__HOME_BRIEF_INNER__": home_brief_inner,
        "__HQ_LC_ROW__": hq_lc_row,
        "__HQ_CAT_GRID__": hq_cat_grid,
        "__HERO_KICKER__": kicker,
        "__HERO_SUB__": hero_sub,
        "__KPI_TOTAL__": str(total),
        "__KPI_FEAT__": str(feat_count),
        "__KPI_ARCH__": str(arch_count),
        "__KPI_IMG__": str(img_count),
        "__KPI_CATS__": str(len(CAT_ORDER)),
        "__HOT_CLUSTER_COUNT__": str(len(active_clusters)),
        "__HOME_VERSION_TAG__": ver_label,
        "{{LAST_UPDATED_BJ}}": bj_now,
        "__FOOTER_TEXT__": footer_text,
        "__FOLD_STATS_BODY__": fold_stats_body,
        "__SIDE_DATE_LIST__": side_date_list,
        "__SIDE_REGION_LIST__": side_region_list,
        "__SIDE_CAT_LIST__": side_cat_list,
        "__CAT_SECTIONS_HTML__": "\n".join(cat_sections),
        "__SEMANTIC_CLUSTERS_JSON__": json.dumps(active_clusters, ensure_ascii=False),
    }

    out = tpl
    for k, v in replacements.items():
        out = out.replace(k, v)
    out = re.sub(r"^<!DOCTYPE html>\s*<html", "<!DOCTYPE html>\n<html", out, flags=re.I)

    write_atomic(output_path, out)


def write_atomic(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as handle:
        temporary = Path(handle.name)
        handle.write(content)
    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="Update tech news digest HTML via RSS + incremental cache.")
    parser.add_argument("--dry-run", action="store_true", help="跳过外网抓取，仅用 data/cache.json 渲染验证")
    parser.add_argument("--force-bump", action="store_true", help="即使没有新增文章也强制将版本号 +1")
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT), help="输出 HTML 文件路径（默认根目录 index.html）")
    parser.add_argument("--cache-file", type=Path, default=CACHE_PATH, help="文章缓存路径")
    parser.add_argument("--version-file", type=Path, default=VERSION_PATH, help="版本文件路径")
    parser.add_argument("--analysis-limit", type=int, default=100, help="每轮最多请求多少篇 HTML 正文")
    parser.add_argument("--analysis-budget", type=int, default=360, help="正文分析工作时间预算（秒）")
    args = parser.parse_args()
    if args.analysis_limit < 0 or args.analysis_budget < 0:
        parser.error("分析数量和时间预算必须为非负数")

    if not args.cache_file.exists():
        print(f"[ERROR] Missing cache file: {args.cache_file}", file=sys.stderr)
        return 1
    if not TEMPLATE_PATH.exists():
        print(f"[ERROR] Missing template file: {TEMPLATE_PATH}", file=sys.stderr)
        return 1

    cache = json.loads(args.cache_file.read_text(encoding="utf-8"))
    cached_items: list[dict[str, Any]] = cache.get("items", [])
    clusters: list[dict[str, Any]] = cache.get("clusters", [])
    version = int(args.version_file.read_text(encoding="utf-8").strip()) if args.version_file.exists() else 15

    by_url = {norm_url(it.get("norm_url") or it.get("url", "")): it for it in cached_items if it.get("url")}
    new_items: list[dict[str, Any]] = []
    warnings: list[str] = []
    ta_rss_found = False
    analysis_stats = {"analysis_changed": 0, "html_requests": 0}

    if not args.dry_run:
        # 1. RSS sources
        for sname, surl in RSS_SOURCES:
            fetched, err = fetch_rss(sname, surl)
            if err:
                warnings.append(f"{sname} RSS 抓取受阻（{err}），已保留缓存。")
                print(f"[WARN] {sname}: {err}")
                continue
            added = 0
            if sname == "Tech Advisor":
                ta_rss_found = bool(fetched)
            for it in fetched:
                nu = it["norm_url"]
                if nu in by_url:
                    # 补齐缓存中可能缺失的配图或摘要
                    if not by_url[nu].get("img") and it.get("img"):
                        by_url[nu]["img"] = it["img"]
                    if not by_url[nu].get("summary") and it.get("summary"):
                        by_url[nu]["summary"] = it["summary"]
                    by_url[nu]["_rss_content"] = it.get("_rss_content", "")
                    by_url[nu]["_rss_summary"] = it.get("_rss_summary", "")
                    continue
                by_url[nu] = it
                new_items.append(it)
                added += 1
            print(f"[OK] {sname} RSS: fetched={len(fetched)}, new={added}")

        # 2. Tech Advisor HTML fallback
        ta_items, ta_err = ([], None) if ta_rss_found else fetch_tech_advisor()
        if ta_err:
            warnings.append(f"Tech Advisor 板块页受阻（{ta_err}），已保留缓存。")
            print(f"[WARN] Tech Advisor: {ta_err}")
        else:
            added = 0
            for it in ta_items:
                nu = it["norm_url"]
                if nu in by_url:
                    continue
                by_url[nu] = it
                new_items.append(it)
                added += 1
            print(f"[OK] Tech Advisor HTML: fetched={len(ta_items)}, new={added}")

        # 3. 裁切到近 7 天窗口（宽容 1 天 CET 边界，避免丢最新欧洲日期）
        all_dates = sorted(x["date"] for x in by_url.values() if x.get("date"))
        if all_dates:
            latest_dt = datetime.strptime(all_dates[-1], "%Y-%m-%d")
            cutoff_str = (latest_dt - timedelta(days=7)).strftime("%Y-%m-%d")
            kept = {k: v for k, v in by_url.items() if (v.get("date") or "") >= cutoff_str}
            dropped = len(by_url) - len(kept)
            by_url = kept
            if dropped:
                print(f"[INFO] Pruned {dropped} items older than {cutoff_str}")

        session = requests.Session()
        session.headers.update({"User-Agent": USER_AGENT})
        with session:
            analysis_stats = enrich_articles(
                list(by_url.values()), session, new_urls=[item["norm_url"] for item in new_items],
                limit=args.analysis_limit, budget_seconds=args.analysis_budget,
            )
        print(f"[ANALYSIS] {json.dumps(analysis_stats)}")

        # 可选：只有本地明确配置密钥时才进行标题翻译。
        api_key = os.environ.get("GEMINI_API_KEY", "").strip()
        need_trans = [x for x in new_items if not x.get("title_zh") and x["norm_url"] in by_url]
        if api_key and need_trans:
            t_cnt = translate_with_gemini(need_trans, api_key)
            print(f"[OK] Gemini translated {t_cnt}/{len(need_trans)} new titles")
        elif need_trans:
            print(f"[INFO] GEMINI_API_KEY not set; {len(need_trans)} new items kept with English titles + rule classification")

        # 5. 版本号自动递增
        if new_items or args.force_bump or analysis_stats["analysis_changed"]:
            version += 1

        # 保存更新后的缓存
        cache["last_updated"] = datetime.now(timezone(timedelta(hours=-8))).isoformat(timespec="seconds")
        cache["last_status"] = (
            f"新增 {len(new_items)} 篇；分析更新 {analysis_stats['analysis_changed']} 篇；"
            f"正文请求 {analysis_stats['html_requests']} 次；警告：{'; '.join(warnings) if warnings else '无'}"
        )
        cache["items"] = sorted(by_url.values(), key=lambda x: x.get("date", ""), reverse=True)
        cache["schema_version"] = 2
    else:
        print(f"[DRY-RUN] Skipping network fetch. Using {len(by_url)} cached items, version V{version}.")

    items_final = list(by_url.values())
    missing_img = sum(1 for x in items_final if not x.get("img"))
    out_path = Path(args.output)
    render_html(items_final, clusters, version, out_path)
    if not args.dry_run:
        write_atomic(args.cache_file, json.dumps(cache, ensure_ascii=False, indent=2))
        write_atomic(args.version_file, f"{version}\n")
    print(f"[DONE] Rendered {out_path} ({out_path.stat().st_size} bytes) | items={len(items_final)} | missing_img={missing_img} | version=V{version}")
    if warnings:
        print("[WARNINGS] " + " | ".join(warnings))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
