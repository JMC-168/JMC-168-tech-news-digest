#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
每天两次科技资讯 HTML 汇总自动更新脚本（GitHub Actions 版）
------------------------------------------------------
- 抓取策略：RSS 优先 + data/cache.json 增量合并 + 优雅兜底
  1. Notebookcheck : https://www.notebookcheck.net/News.152.100.html (RSS 2.0, ~500 条 / ~7.66 天)
  2. PhoneArena    : https://www.phonearena.com/feed (RSS 2.0, ~50 条 / ~3.78 天)
  3. Android Headlines: https://www.androidheadlines.com/feed (RSS 2.0, ~35 条 / ~1.13 天，含 content:encoded)
  4. Tech Advisor  : https://www.techadvisor.com/feed (RSS 完整摘要，不请求文章 HTML)
- 零 Key 可用；若设置环境变量 GEMINI_API_KEY，仅对新增且无中文标题的文章调用 Gemini API 批量翻译。
- 从 template.html 渲染生成根目录 index.html，并同步更新 data/cache.json 与 data/version.txt。
"""

from __future__ import annotations

import argparse
import hashlib
import email.utils
import html
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import requests
from bs4 import BeautifulSoup
from article_analysis import ANALYSIS_FIELDS, enrich_articles, load_config, migrate_legacy
from release_dates import date_display
from versioning import bump_version, normalize_version
import new_products
import product_analysis

BASE_DIR = Path(__file__).resolve().parent.parent
TEMPLATE_PATH = BASE_DIR / "template.html"
CACHE_PATH = BASE_DIR / "data" / "cache.json"
VERSION_PATH = BASE_DIR / "data" / "version.txt"
DEFAULT_OUTPUT = BASE_DIR / "index.html"

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)

ANALYSIS_CONFIG = load_config()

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


def fetch_rss(source_name: str, url: str, timeout: int = 25, *, known_urls=(), not_before="") -> tuple[list[dict[str, Any]], str | None]:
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
    known_urls = set(known_urls)
    for item in root.findall(".//item"):
        link = (item.findtext("link") or "").strip()
        if not link.startswith("http") or norm_url(link) in known_urls:
            continue
        pub_raw = item.findtext("pubDate") or ""
        date_iso, date_disp, _ = parse_pubdate(pub_raw)
        if pub_raw and not_before and date_iso < not_before:
            continue
        title_en = clean_text(item.findtext("title") or "", max_len=300)
        if not title_en:
            continue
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

        # 展示摘要保持原有长度；分析使用完整 RSS 字段，不把正文写入缓存。
        policy = ANALYSIS_CONFIG["sources"][source_name]
        full_raw = {"description": desc_raw, "content": content_encoded}.get(policy["fulltext_field"], "")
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
            "date": date_iso,
            "date_display": date_disp,
            "region": "美国",
            "source": source_name,
            "category": cat_id,
            "category_name": CAT_NAME_MAP[cat_id],
            "lifecycle": lc,
            "is_featured": False,
            "img": img_url,
            "_rss_fulltext": clean_text(full_raw, max_len=0),
            "_rss_summary": clean_text(desc_raw, max_len=0),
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
                "panel_id": f"{panel_id}-{hashlib.sha256(it['norm_url'].encode('utf-8')).hexdigest()[:12]}",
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


def evidence_data(item: dict[str, Any]) -> dict[str, Any]:
    data = {key: item[key] for key in ANALYSIS_FIELDS if key in item}
    migrate_legacy(data)
    data.pop("fetch_status", None)
    if not isinstance(data["product_stage"], str) or data["product_stage"] not in ANALYSIS_CONFIG["stage_labels"]:
        data["product_stage"] = "unknown"
    data["reason_zh"] = str(data.get("reason_zh") or "产品阶段尚待确认。").replace("保留原分类并标记待复核", "产品阶段尚待确认").replace("保留原分类并等待复核", "产品阶段尚待确认")
    data["evidence"] = [str(quote)[:ANALYSIS_CONFIG["evidence_chars"]] for quote in data["evidence"][:2]]
    return data


def evidence_attrs(item: dict[str, Any]) -> str:
    data = evidence_data(item)
    return ' data-product-stage="' + data["product_stage"] + '" data-analysis="' + esc(json.dumps(data, ensure_ascii=False)) + '"'


def render_evidence(item: dict[str, Any]) -> str:
    data = evidence_data(item)
    source = data["evidence_source"]
    label = ANALYSIS_CONFIG["source_labels"].get(source, "旧规则")
    stage = ANALYSIS_CONFIG["stage_labels"].get(data["product_stage"], "尚待确认")
    event = ANALYSIS_CONFIG["event_labels"].get(data["event_type"], "其他事件")
    released = date_display(data)
    suffix = "（首销）" if data.get("release_date_kind") == "first_sale" else ""
    date_html = ""
    if released:
        if data.get("release_date"):
            date_html = f'<time class="ev-release-date" datetime="{released}"> · {released}{suffix}</time>'
        else:
            date_html = f'<span class="ev-release-date" data-month-day="{data["release_month_day"]}" title="原文未注明年份"> · {released}{suffix}</span>'
    stage_badge = f'<span class="ev-pill ev-stage ev-stage-{data["product_stage"]}" title="自动判断的产品阶段，点击查看依据"><span class="ev-stage-label">{esc(stage)}</span>{date_html}</span>'
    date_label = "首销日期" if suffix else "发布日期"
    precision_note = "（原文未注明年份）" if released and not data.get("release_date") else ""
    date_detail = f'<span class="ev-kv">{date_label}：<b>{released}{precision_note}</b></span>' if released else ""
    quotes = "".join(f'<blockquote class="ev-quote">{esc(quote)}</blockquote>' for quote in data["evidence"])
    return (
        f'<details class="ev-fold"><summary class="ev-summary"><span>判断依据</span>'
        f'<span class="ev-pill ev-src-{esc(source)}">{esc(label)}</span>{stage_badge}</summary>'
        f'<div class="ev-body"><div class="ev-tags"><span class="ev-kv">阶段：<b>{esc(stage)}</b></span>'
        f'<span class="ev-kv">事件：<b>{esc(event)}</b></span>'
        f'<span class="ev-kv">来源：<b>{esc(label)}</b></span>{date_detail}</div>'
        f'<div class="ev-reason">{esc(data["reason_zh"])}</div>{quotes}</div></details>'
    )


def write_atomic(path: Path, text: str) -> None:
    """Identical content never rewrites a file; replacement avoids partial files."""
    if path.exists() and path.read_text(encoding="utf-8") == text:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    try:
        temporary.write_text(text, encoding="utf-8")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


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
        f'data-lifecycle="{esc(it["lifecycle"])}" data-region="{esc(it["region"])}" data-source="{esc(it["source"])}"{attrs}{evidence_attrs(it)}>'
        f'{media}<div class="feat-body"><div class="meta-row">'
        f'<span class="pill-featured">详稿</span><span class="lc-pill {lc_cls}">{esc(lc_lbl)}</span>'
        f'<span class="site-pill {s_cls}">{esc(it["source"])}</span>'
        f'<span class="meta-date">{esc(it.get("date_display") or it["date"])}</span>'
        f'<button aria-pressed="false" class="fav-btn" data-fav-key="{esc(it["norm_url"])}" '
        f'title="收藏/取消收藏（保存在当前浏览器）" type="button">☆ 收藏</button>{dup_btn}</div>'
        f'<h3 class="feat-title"><a class="feat-title-link" href="{esc(it["url"])}" rel="noopener noreferrer" target="_blank">{esc(t_zh)}</a></h3>'
        f'{en_html}{sum_html}'
        f'<div class="feat-foot"><a class="read-more" href="{esc(it["url"])}" rel="noopener noreferrer" target="_blank">原文 ↗</a></div>'
        f'{dup_panel}{render_evidence(it)}</div></article>'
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
        f'data-lifecycle="{esc(it["lifecycle"])}" data-region="{esc(it["region"])}" data-source="{esc(it["source"])}"{attrs}{evidence_attrs(it)}>'
        f'{thumb}<div class="row-main"><a class="row-title" href="{esc(it["url"])}" rel="noopener noreferrer" target="_blank">{esc(t_zh)}</a>'
        f'{en_html}{render_evidence(it)}</div><div class="row-meta"><span class="lc-pill {lc_cls}">{esc(lc_lbl)}</span>'
        f'<span class="site-pill {s_cls}">{esc(it["source"])}</span>'
        f'<span class="meta-date">{esc(it.get("date_display") or it["date"])}</span>'
        f'<button aria-pressed="false" class="fav-btn" data-fav-key="{esc(it["norm_url"])}" '
        f'title="收藏/取消收藏（保存在当前浏览器）" type="button">☆ 收藏</button>{dup_btn}</div>{dup_panel}</li>'
    )


def render_html(items: list[dict[str, Any]], clusters: list[dict[str, Any]], version: str | int, output_path: Path, updated_at: str = "", model_table=None) -> None:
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

    ver_label = f"当前版本：V{normalize_version(version)}"
    # Use the last material change, never the current render time.
    updated = datetime.fromisoformat(updated_at) if updated_at else datetime(1970, 1, 1, tzinfo=timezone.utc)
    bj_now = updated.astimezone(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M")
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

    evidence_counts = Counter(item.get("evidence_source", "legacy_rule") for item in items_sorted)
    coverage = '<div class="hb-ev-group"><span>判断来源覆盖</span>' + "".join(
        f'<span class="ev-pill ev-src-{source}">{label} {evidence_counts[source]}</span>'
        for source, label in ANALYSIS_CONFIG["source_labels"].items() if evidence_counts[source]
    )
    stage_counts = Counter(evidence_data(item)["product_stage"] for item in items_sorted)
    stage_filters = "".join(
        f'<button class="lc-btn side-lc-btn stage-btn{" is-active" if key == "all" else ""}" '
        f'data-stage-filter="{key}" aria-pressed="{"true" if key == "all" else "false"}" type="button">'
        f'<span>{label}</span><span class="nav-count">{total if key == "all" else stage_counts[key]}</span></button>'
        for key, label in {"all": "全部阶段", **ANALYSIS_CONFIG["stage_labels"]}.items()
    )
    coverage += '</div><div class="hb-ev-group"><span>产品阶段</span>' + "".join(
        f'<span class="ev-pill ev-stage ev-stage-{stage}">{label} {stage_counts[stage]}</span>'
        for stage, label in ANALYSIS_CONFIG["stage_labels"].items()
    ) + '</div>'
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
        f'</div></div><div class="hb-ev-strip">{coverage}</div>'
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

    model_table = model_table or {"products":[], "unresolved":[]}
    models = model_table["products"]
    analyses = product_analysis.build_analyses(models)
    model_categories = ''.join(f'<button class="nm-filter-btn nm-cat-btn" data-nm-cat="{cid}" type="button" aria-pressed="false"><span>{esc(name)}</span> (<span class="nm-cat-count">0</span>)</button>' for cid,name,_ in CAT_ORDER)
    unresolved = new_products.render_unresolved(model_table['unresolved'])
    ali_count = 0
    ali_json = BASE_DIR / "data" / "1688_new_arrivals.json"
    if ali_json.exists():
        try:
            ali_count = int(json.loads(ali_json.read_text(encoding="utf-8")).get("total") or 0)
        except Exception:
            ali_count = 0
    replacements = {
        "__NEW_MODELS_ROWS__": new_products.render_rows(models),
        "__PRODUCT_ANALYSIS_CARDS__": product_analysis.render_cards(models, analyses),
        "__PRODUCT_ANALYSIS_JSON__": new_products.script_json(analyses),
        "__NEW_MODELS_JSON__": new_products.script_json(models),
        "__NEW_MODELS_HEADERS__": new_products.script_json(new_products.CSV_HEADERS),
        "__NEW_MODELS_COUNT__": str(len(models)),
        "__ALI1688_COUNT__": str(ali_count),
        "__NEW_MODELS_CATEGORIES__": model_categories,
        "__NEW_MODELS_UNRESOLVED_COUNT__": str(len(model_table['unresolved'])),
        "__NEW_MODELS_UNRESOLVED__": unresolved,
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
        "__SIDE_STAGE_LIST__": stage_filters,
        "__SIDE_REGION_LIST__": side_region_list,
        "__SIDE_CAT_LIST__": side_cat_list,
        "__CAT_SECTIONS_HTML__": "\n".join(cat_sections),
        "__SEMANTIC_CLUSTERS_JSON__": json.dumps(active_clusters, ensure_ascii=False),
        "__ANALYSIS_LABELS_JSON__": json.dumps({key: ANALYSIS_CONFIG[key] for key in ("stage_labels", "event_labels", "source_labels")}, ensure_ascii=False),
    }

    out = tpl
    for k, v in replacements.items():
        out = out.replace(k, v)
    out = re.sub(r"^<!DOCTYPE html>\s*<html", "<!DOCTYPE html>\n<html", out, flags=re.I)

    if re.search(r"__[A-Z][A-Z0-9_]*__|\{\{[A-Z_]+\}\}", out):
        raise ValueError("Unresolved template placeholder")
    write_atomic(output_path, out)


def main() -> int:
    parser = argparse.ArgumentParser(description="RSS discovery + evidence analysis + static HTML.")
    parser.add_argument("--dry-run", action="store_true", help="离线渲染，不访问网络、不写入缓存或版本")
    parser.add_argument("--force-bump", action="store_true", help="兼容旧命令；无实际变化时不会递增版本")
    parser.add_argument("--release-level", choices=("auto", "minor", "major"), default="auto",
                        help="auto：数据变化才递增小版本；minor/major：显式发布小版本/主版本")
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT))
    parser.add_argument("--cache-file", type=Path, default=CACHE_PATH)
    parser.add_argument("--version-file", type=Path, default=VERSION_PATH)
    parser.add_argument("--new-products-file", type=Path, help="只读型号核验覆盖文件；隔离缓存默认从同目录读取")
    parser.add_argument("--analysis-limit", type=int, default=None, help="本次最多请求的 Notebookcheck 正文数")
    parser.add_argument("--analysis-budget", type=float, default=None, help="正文处理总预算（秒）")
    args = parser.parse_args()
    if not args.cache_file.exists() or not TEMPLATE_PATH.exists():
        print("[ERROR] Missing cache or template file", file=sys.stderr)
        return 1

    cache = json.loads(args.cache_file.read_text(encoding="utf-8"))
    overrides_path = args.new_products_file or (new_products.OVERRIDES_PATH if args.cache_file.resolve() == CACHE_PATH.resolve() else args.cache_file.parent / 'new_products.json')
    model_overrides = new_products.load_overrides(overrides_path)
    original = json.loads(json.dumps(cache))
    try:
        version = normalize_version(args.version_file.read_text(encoding="utf-8")) if args.version_file.exists() else "15"
    except ValueError as error:
        parser.error(str(error))
    by_url = {norm_url(it.get("norm_url") or it.get("url", "")): it for it in cache.get("items", []) if it.get("url")}
    new_items = []
    warnings = []
    for item in by_url.values():
        migrate_legacy(item)

    if not args.dry_run:
        source_dates = dict(cache.get("source_latest_dates", {}))
        for source, policy in ANALYSIS_CONFIG["sources"].items():
            latest = max([source_dates.get(source, "")] + [it.get("date", "") for it in by_url.values() if it.get("source") == source])
            # Keep a one-day overlap for delayed/same-day feed entries; URL identity
            # decides whether a report is new. Do not use the build timestamp.
            boundary = (datetime.strptime(latest, "%Y-%m-%d") - timedelta(days=1)).strftime("%Y-%m-%d") if latest else ""
            fetched, error = fetch_rss(source, policy["feed"], known_urls=by_url, not_before=boundary)
            if error:
                warnings.append(f"{source} RSS 受阻（{error}），已保留缓存。")
                continue
            added = 0
            for item in fetched:
                key = item["norm_url"]
                if key in by_url:
                    continue
                else:
                    by_url[key] = item
                    new_items.append(item)
                    added += 1
            newest = max([latest] + [it.get("date", "") for it in fetched])
            if newest:
                source_dates[source] = newest
            print(f"[OK] {source}: boundary={boundary or 'initial'}, candidates={len(fetched)}, new={added}")

        if new_items or cache.get("source_latest_dates"):
            cache["source_latest_dates"] = source_dates

        # Retain the V19 seven-day article window (including its CET boundary).
        all_dates = sorted(item["date"] for item in by_url.values() if item.get("date"))
        if all_dates:
            cutoff = (datetime.strptime(all_dates[-1], "%Y-%m-%d") - timedelta(days=7)).strftime("%Y-%m-%d")
            by_url = {key: item for key, item in by_url.items() if item.get("date", "") >= cutoff}
        with requests.Session() as session:
            session.headers.update({"User-Agent": USER_AGENT})
            status = enrich_articles([it for it in new_items if it["norm_url"] in by_url], ANALYSIS_CONFIG, session,
                                     new_urls=[item["norm_url"] for item in new_items],
                                     html_limit=args.analysis_limit, budget_seconds=args.analysis_budget)
        print(f"[ANALYSIS] changed={status['changed']}, HTML requests={status['html_requests']}")

        # Keep the existing optional Chinese-title translation function and selection unchanged.
        api_key = os.environ.get("GEMINI_API_KEY", "").strip()
        need_trans = [x for x in new_items if not x.get("title_zh") and x["norm_url"] in by_url]
        if api_key and need_trans:
            t_cnt = translate_with_gemini(need_trans, api_key)
            print(f"[OK] Gemini translated {t_cnt}/{len(need_trans)} new titles")
        elif need_trans:
            print(f"[INFO] GEMINI_API_KEY not set; {len(need_trans)} new items kept with English titles + rule classification")
    else:
        print(f"[DRY-RUN] Offline; {len(by_url)} cached items, V{version}; cache/version remain unchanged.")

    cache["schema_version"] = 2
    cache["items"] = sorted(by_url.values(), key=lambda item: item.get("date", ""), reverse=True)
    model_table = new_products.build_products(cache['items'], model_overrides, CAT_NAME_MAP)
    if model_table['products'] or model_overrides['products']:
        cache['new_products_config_hash'] = new_products.fingerprint(model_overrides)
    # Compare material data, ignoring execution-only metadata and clock time.
    def material(data):
        return {key: value for key, value in data.items() if key not in ("last_updated", "last_status")}
    changed = material(cache) != material(original)
    release_requested = args.release_level != "auto"
    save_update = not args.dry_run and (changed or release_requested)
    if save_update:
        version = bump_version(version, "major" if args.release_level == "major" else "minor")
        cache["last_updated"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        cache["last_status"] = (f"新增 {sum(item['norm_url'] in by_url for item in new_items)} 篇；分析/重试已同步"
                                if changed else f"手动发布{'主版本' if args.release_level == 'major' else '小版本'} V{version}")
    out_path = Path(args.output)
    render_html(cache["items"], cache.get("clusters", []), version, out_path, cache.get("last_updated", ""), model_table)
    if save_update:
        write_atomic(args.cache_file, json.dumps(cache, ensure_ascii=False, indent=2) + "\n")
        write_atomic(args.version_file, f"{version}\n")
    print(f"[DONE] items={len(by_url)}, material_changed={changed}, V{version}, HTML={out_path.stat().st_size} bytes")
    print(f"[NEW MODELS] models={len(model_table['products'])}, unresolved={len(model_table['unresolved'])}; overrides read-only")
    for warning in warnings:
        print(f"[WARN] {warning}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
