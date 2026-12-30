#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
生成 1688 关注上新独立页面（1688.html）及标准化 JSON（data/1688_new_arrivals.json）。
用法：
    python scripts/build_1688_page.py
后续更新数据只需替换 data/1688_new_arrivals.csv（UTF-8/GBK 均可），再运行本脚本或 push 到 main。
"""

from __future__ import annotations

import csv
import html
import io
import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlparse

BASE_DIR = Path(__file__).resolve().parent.parent
CSV_PATH = BASE_DIR / "data" / "1688_new_arrivals.csv"
JSON_PATH = BASE_DIR / "data" / "1688_new_arrivals.json"
META_PATH = BASE_DIR / "data" / "1688_meta.json"
OUT_HTML = BASE_DIR / "1688.html"

DEFAULT_SNAPSHOT_DATE = datetime(2026, 12, 25).date()
DEFAULT_PULLED_AT = "2026-12-25 10:43"

STOP_PATTERNS = [
    r"(?:全屏)?(?:全胶)?(?:高清)?(?:防爆)?(?:防窥)?(?:护眼)?(?:抗蓝光)?(?:蓝光)?(?:磨砂)?(?:软)?(?:硬)?(?:超薄)?(?:丝印)?(?:高铝)?(?:玻璃)?钢化(?:玻璃)?膜",
    r"(?:全屏)?(?:全胶)?(?:高清)?(?:防爆)?(?:防窥)?(?:磨砂)?水凝膜",
    r"(?:钢化)?(?:玻璃)?保护膜",
    r"钢化玻璃",
    r"(?:屏幕|镜头|后盖|手写笔|手表|耳机|键盘|机身|磁吸)?保护(?:套|壳|膜|盒|仓|盖)",
    r"(?:透明|硅胶|液态|磨砂|皮质|皮套|翻盖|支架|防摔|全包|磁吸|锁扣|软|硬|彩绘|电镀|防滑|散热|碳纤维|芳纶纤维|肤感|简约|纯色|可爱|新款|跨境|爆款)(?:手机壳|耳机套|耳机壳|平板套|表壳|保护套|保护壳|软壳|硬壳|外壳|皮套)",
    r"手机壳|耳机套|耳机壳|平板套|手表壳|表壳|表带|外壳|皮套|内胆包|收纳包|防尘塞|挂绳|支架|肩带|贴膜|贴纸|防滑贴|吸汗贴|鼠标贴|脚贴|键盘膜|镜头膜|屏幕膜|软膜|硬膜|防丢器|多功能防丢器|定位器|耳机仓",
    r"(?:高清|防爆|防摔|防尘|防水|防刮|防油|防指纹|防滑|吸汗|透气|耐磨|减震|跨境|外贸|亚马逊|现货|批发|工厂|直销|代发|包邮|定制|通用|原装|新款|适用|配件|屏幕|液晶|总成|电池|数据线|充电线|充电器|充电仓|蓝牙|无线|降噪|运动|游戏|电竞|大师版|同款|套装|组合|两片装|一片装|二片装|三片装|多片装|含工具|送神器|贴膜神器|无尘仓|秒贴)",
    r"电子墨水屏|墨水屏",
    r"平板电脑",
    r"智能手机|手机",
    r"相机",
    r"平板(?:高清|膜|壳|套|电脑)",
    r"耳机(?:保护|套|壳|软|硬|透明|蓝牙)",
    r"手表(?:保护|套|壳|膜|表带)",
    r"智能手表|手环",
    r"鼠标(?:防滑|吸汗|贴纸|脚贴)",
    r"202[4-9](?:年)?(?:新款|版)?",
    r"(?:男|女)款",
    r"[（(【\[][^）)】\]]*(?:膜|壳|套|跨境|现货|通用|带笔|无笔|含|送|装)[^）)】\]]*[）)】\]]",
]

PREFIX_RE = re.compile(
    r"^(?:[\s\*【\[\(（]+)?(?:热销|新款|现货|跨境|外贸|包邮|适用[于给]?|适配[于给]?|专用[于]?|兼容[于]?|适合[于]?)+[\s:：/\-]*"
)
COMBINED_STOP = re.compile("(" + "|".join(STOP_PATTERNS) + ")", re.I)


def safe_web_url(value: str) -> str:
    value = str(value or '').strip()
    parsed = urlparse(value)
    return value if parsed.scheme in ('http', 'https') and parsed.hostname and not parsed.username else ''


def script_json(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(',', ':')).replace('&', '\\u0026').replace('<', '\\u003c')


def extract_model(title: str) -> str:
    """从商品标题中提取干净的设备型号（保留中英文型号，去除前后缀并去重）。"""
    s = (title or "").strip()
    if not s:
        return "待识别"
    for _ in range(3):
        ns = PREFIX_RE.sub("", s).strip()
        if ns == s:
            break
        s = ns
    s = re.sub(r"^[【\[]([^】\]]{1,12})[】\]]\s*", "", s).strip()
    m = COMBINED_STOP.search(s)
    cand = s[: m.start()].strip() if (m and m.start() >= 2) else s[:36].strip()
    cand = re.sub(r"^[\s/\|·,，。；;+＋\-–—_]+|[\s/\|·,，。；;+＋\-–—_]+$", "", cand).strip()

    # 去重空格分隔的重复词块
    parts = cand.split()
    dedup: list[str] = []
    seen: set[str] = set()
    for p in parts:
        key = re.sub(r"\s+", "", p).lower()
        if key not in seen:
            seen.add(key)
            dedup.append(p)
    cand = " ".join(dedup)

    # 若前半与后半高度重复（例如无空格重复“爱国者T600爱国者T600”），去重
    half = len(cand) // 2
    if half >= 3:
        m_dup = re.match(r"^(.{3,20}?)\s*\1$", cand, flags=re.I)
        if m_dup:
            cand = m_dup.group(1).strip()

    if len(cand) > 36:
        cand = cand[:36].rstrip(" /-|,+")
    cand = re.sub(
        r"(?:高清|防爆|全屏|防摔|透明|硅胶|磨砂|跨境|现货|适配|适用|磁吸|锁扣|手机|平板|耳机|手表|相机|电子|墨水屏|钢化|水凝|保护)$",
        "",
        cand,
    ).strip()
    return cand or s[:18].strip()


def parse_snapshot_date(csv_path: Path) -> datetime.date:
    m = re.search(r"(\d{4}-\d{2}-\d{2})", csv_path.name)
    if m:
        return datetime.strptime(m.group(1), "%Y-%m-%d").date()
    return DEFAULT_SNAPSHOT_DATE


def parse_pulled_at(csv_path: Path) -> str:
    """优先从 CSV 文件名识别 YYYY-MM-DD_HHMM；否则读取 data/1688_meta.json 的 pulled_at。"""
    m = re.search(r"(\d{4}-\d{2}-\d{2})_(\d{2})(\d{2})", csv_path.name)
    if m:
        return f"{m.group(1)} {m.group(2)}:{m.group(3)}"
    if META_PATH.exists():
        try:
            meta = json.loads(META_PATH.read_text(encoding="utf-8"))
            val = str(meta.get("pulled_at") or "").strip()
            if val:
                return val
        except Exception:
            pass
    return DEFAULT_PULLED_AT


def parse_date(raw_str: str, snapshot_date) -> tuple[str, int]:
    s = (raw_str or "").strip()
    # Merged exports use absolute dates so historical today/yesterday labels
    # cannot move forward when a later export advances the snapshot.
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        dt = datetime.strptime(s, "%Y-%m-%d").date()
        return dt.isoformat(), (snapshot_date - dt).days
    if s == "今日上新":
        return snapshot_date.strftime("%Y-%m-%d"), 0
    if s == "昨日上新":
        return (snapshot_date - timedelta(days=1)).strftime("%Y-%m-%d"), 1
    m = re.match(r"(\d{1,2})月(\d{1,2})日", s)
    if m:
        month, day = int(m.group(1)), int(m.group(2))
        dt = datetime(snapshot_date.year, month, day).date()
        if dt > snapshot_date:
            dt = datetime(snapshot_date.year - 1, month, day).date()
        return dt.strftime("%Y-%m-%d"), (snapshot_date - dt).days
    return s, 999


def load_csv_rows(csv_path: Path, snapshot_date) -> list[dict]:
    raw = csv_path.read_bytes()
    text = None
    for enc in ("utf-8-sig", "utf-8", "gb18030", "gbk"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise ValueError(f"无法解码 CSV 文件：{csv_path}")

    items = []
    for row in csv.DictReader(io.StringIO(text)):
        shop = (row.get("店铺名称") or "").strip()
        raw_date = (row.get("上新时间") or "").strip()
        iso_date, days_ago = parse_date(raw_date, snapshot_date)
        price_str = (row.get("价格(元)") or "").strip()
        try:
            price = round(float(price_str), 2)
        except Exception:
            price = 0.0
        title = (row.get("商品标题") or "").strip()
        url = safe_web_url(row.get("商品链接"))
        img = safe_web_url(row.get("图片链接"))
        model = (row.get("型号") or "").strip() or extract_model(title)
        if not title and not url:
            continue
        items.append({
            "shop": shop,
            "raw_date": raw_date,
            "iso_date": iso_date,
            "days_ago": days_ago,
            "price": price,
            "model": model,
            "title": title,
            "url": url,
            "img": img,
        })
    items.sort(key=lambda x: x["days_ago"])
    return items


def load_data() -> tuple[list[dict], str, str]:
    if CSV_PATH.exists():
        pulled_at = parse_pulled_at(CSV_PATH)
        m_d = re.match(r"(\d{4}-\d{2}-\d{2})", pulled_at)
        snap = datetime.strptime(m_d.group(1), "%Y-%m-%d").date() if m_d else parse_snapshot_date(CSV_PATH)
        items = load_csv_rows(CSV_PATH, snap)
        snap_str = snap.strftime("%Y-%m-%d")
        JSON_PATH.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "snapshot_date": snap_str,
            "pulled_at": pulled_at,
            "total": len(items),
            "shops": len({x["shop"] for x in items}),
            "items": items,
        }
        JSON_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return items, snap_str, pulled_at
    if JSON_PATH.exists():
        payload = json.loads(JSON_PATH.read_text(encoding="utf-8"))
        return (
            payload.get("items", []),
            payload.get("snapshot_date", DEFAULT_SNAPSHOT_DATE.strftime("%Y-%m-%d")),
            payload.get("pulled_at", DEFAULT_PULLED_AT),
        )
    return [], DEFAULT_SNAPSHOT_DATE.strftime("%Y-%m-%d"), DEFAULT_PULLED_AT


def build_html(items: list[dict], snapshot_date_str: str, pulled_at: str) -> str:
    tuples = [
        [x["shop"], x["raw_date"], x["iso_date"], x["days_ago"], x["price"], x["model"], x["title"], x["url"], x["img"]]
        for x in items
    ]
    shop_counts: dict[str, int] = {}
    for x in items:
        shop_counts[x["shop"]] = shop_counts.get(x["shop"], 0) + 1
    shops_sorted = sorted(shop_counts.items(), key=lambda kv: (-kv[1], kv[0]))

    min_date = min((x["iso_date"] for x in items), default="—")
    max_date = max((x["iso_date"] for x in items), default="—")
    min_price = min((x["price"] for x in items), default=0.0)
    max_price = max((x["price"] for x in items), default=0.0)
    cnt_today = sum(1 for x in items if x["days_ago"] == 0)
    cnt_yest = sum(1 for x in items if x["days_ago"] == 1)
    cnt_7d_excl = sum(1 for x in items if 2 <= x["days_ago"] <= 8)
    snap_dt = datetime.strptime(snapshot_date_str, "%Y-%m-%d").date()
    d7_start = (snap_dt - timedelta(days=8)).strftime("%Y-%m-%d")
    d7_end = (snap_dt - timedelta(days=2)).strftime("%Y-%m-%d")
    cnt_14d = sum(1 for x in items if x["days_ago"] <= 13)
    cnt_30d = sum(1 for x in items if x["days_ago"] <= 30)

    data_json = script_json(tuples)
    shops_json = script_json(shops_sorted)
    pulled_at = html.escape(pulled_at, quote=True)

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<meta name="referrer" content="no-referrer">
<title>1688 关注上新 · 科技资讯日报</title>
<style>
  :root {{
    --bg: #FAFBFC;
    --surface: #FFFFFF;
    --surface-sub: #F8FAFC;
    --th-bg: #F1F5F9;
    --border-side: #E8ECF1;
    --border: #E2E8F0;
    --border-input: #CBD5E1;
    --text: #111827;
    --title: #0F172A;
    --sub: #64748B;
    --muted: #475569;
    --th-text: #334155;
    --blue: #2563EB;
    --teal: #0F766E;
    --emerald: #059669;
    --emerald-bg: #ECFDF5;
    --emerald-bd: #A7F3D0;
    --emerald-tx: #065F46;
    --indigo-bg: #F5F3FF;
    --indigo-bd: #DDD6FE;
    --indigo-tx: #4338CA;
    --export-bg: #F0FDF4;
    --export-bd: #BBF7D0;
    --export-tx: #166534;
    --amber-bg: #FFFBEB;
    --amber-bd: #FDE68A;
    --amber-tx: #78350F;
    --orange-bg: #FFF7ED;
    --orange-bd: #FED7AA;
    --orange-tx: #C2410C;
    --orange-solid: #EA580C;
    --shadow: 0 1px 3px 0 rgba(15, 23, 42, 0.04);
    --font: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif;
  }}

  * {{ box-sizing: border-box; }}
  html, body {{ margin: 0; padding: 0; background: var(--bg); color: var(--text); font-family: var(--font); font-size: 14px; line-height: 1.55; }}
  a {{ color: var(--blue); text-decoration: none; }}
  a:hover {{ text-decoration: underline; }}

  /* 默认隐藏侧栏抽屉（桌面/移动端统一） */
  .drawer-backdrop {{
    display: none;
    position: fixed;
    inset: 0;
    background: rgba(15, 23, 42, 0.42);
    z-index: 1100;
  }}
  .drawer-backdrop.open {{ display: block; }}

  aside.sidebar {{
    position: fixed;
    top: 0;
    left: 0;
    bottom: 0;
    width: 276px;
    max-width: 86vw;
    background: var(--surface);
    border-right: 1px solid var(--border-side);
    padding: 18px 14px 28px;
    overflow-y: auto;
    z-index: 1200;
    transform: translateX(-100%);
    transition: transform .22s ease;
    box-shadow: 0 16px 40px rgba(15, 23, 42, 0.16);
  }}
  aside.sidebar.open {{ transform: translateX(0); }}

  .side-title {{
    font-size: 14px;
    font-weight: 700;
    color: var(--title);
    padding: 0 4px 12px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    border-bottom: 1px solid var(--border-side);
    margin-bottom: 12px;
  }}
  .drawer-close-btn {{
    border: 1px solid var(--border-input);
    background: #fff;
    color: var(--muted);
    border-radius: 7px;
    padding: 3px 9px;
    font-size: 12px;
    cursor: pointer;
  }}
  .drawer-close-btn:hover {{ background: var(--surface-sub); color: var(--title); }}

  .side-search-wrap {{ padding: 0 0 8px; }}
  .side-search {{
    width: 100%;
    padding: 7px 10px;
    border: 1px solid var(--border-input);
    border-radius: 8px;
    font-size: 13px;
    outline: none;
    background: #fff;
    color: var(--text);
  }}
  .side-search:focus {{ border-color: var(--orange-solid); box-shadow: 0 0 0 2px rgba(234, 88, 12, 0.12); }}
  .side-meta {{
    font-size: 11.5px;
    color: var(--sub);
    padding: 0 2px 10px;
    display: flex;
    justify-content: space-between;
  }}
  .side-nav-list {{ display: flex; flex-direction: column; gap: 7px; }}
  .side-btn {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    width: 100%;
    text-align: left;
    padding: 8px 10px;
    border-radius: 8px;
    border: 1px solid var(--border);
    background: #fff;
    color: var(--text);
    font-size: 13px;
    font-weight: 500;
    cursor: pointer;
    text-decoration: none;
  }}
  .side-btn:hover {{ background: var(--surface-sub); text-decoration: none; }}
  .side-btn .badge {{
    font-size: 11px;
    padding: 1px 7px;
    border-radius: 999px;
    font-weight: 600;
    background: var(--th-bg);
    color: var(--th-text);
  }}
  .side-btn.hot {{ background: var(--indigo-bg); border-color: var(--indigo-bd); color: var(--indigo-tx); }}
  .side-btn.hot .badge {{ background: #EDE9FE; color: var(--indigo-tx); }}
  .side-btn.new-models {{ background: var(--emerald-bg); border-color: var(--emerald-bd); color: var(--emerald-tx); }}
  .side-btn.new-models .badge {{ background: #D1FAE5; color: var(--emerald-tx); }}
  .side-btn.ali-btn {{ background: var(--orange-solid); border-color: var(--orange-solid); color: #fff; font-weight: 600; }}
  .side-btn.ali-btn .badge {{ background: rgba(255,255,255,0.22); color: #fff; }}
  .side-btn.export-btn {{ background: var(--export-bg); border-color: var(--export-bd); color: var(--export-tx); justify-content: center; font-weight: 600; }}
  .side-btn.export-btn:hover {{ background: #DCFCE7; }}
  .side-hint {{
    font-size: 11px;
    color: var(--sub);
    padding: 6px 2px 10px;
    border-bottom: 1px solid var(--border-side);
    margin-bottom: 10px;
  }}
  .side-top-link {{
    display: block;
    text-align: center;
    font-size: 12px;
    color: var(--sub);
    padding: 10px 0 2px;
    cursor: pointer;
  }}

  /* 顶部悬浮开关按钮 */
  .top-bar {{
    position: sticky;
    top: 0;
    z-index: 900;
    background: rgba(250, 251, 252, 0.92);
    backdrop-filter: blur(8px);
    border-bottom: 1px solid var(--border-side);
    padding: 10px 22px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
  }}
  .menu-toggle-btn {{
    display: inline-flex;
    align-items: center;
    gap: 7px;
    background: #fff;
    color: var(--title);
    border: 1px solid var(--border-input);
    border-radius: 9px;
    padding: 7px 13px;
    font-size: 13px;
    font-weight: 600;
    cursor: pointer;
    box-shadow: var(--shadow);
  }}
  .menu-toggle-btn:hover {{ background: var(--surface-sub); border-color: var(--title); }}
  .top-bar-right {{ display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }}

  /* 全宽主容器 */
  .main-wrap {{
    max-width: 1760px;
    margin: 0 auto;
    padding: 18px 22px 48px;
  }}

  header.hero {{
    padding: 4px 2px 18px;
    border-bottom: 1px solid var(--border-side);
    margin-bottom: 14px;
  }}
  .hero-top {{
    display: flex;
    justify-content: space-between;
    align-items: flex-start;
    gap: 16px;
    flex-wrap: wrap;
  }}
  .hero-kicker {{ font-size: 12px; font-weight: 600; color: var(--blue); margin-bottom: 4px; }}
  h1 {{ margin: 0 0 6px; font-size: 26px; font-weight: 700; letter-spacing: -0.5px; line-height: 1.25; color: var(--title); }}
  .hero-sub {{ margin: 0; font-size: 14px; color: var(--sub); }}
  .hero-actions {{ display: flex; gap: 8px; align-items: center; flex-wrap: wrap; margin-top: 6px; }}
  .btn-primary-green {{
    background: var(--emerald); color: #fff; border: 1px solid var(--emerald);
    border-radius: 8px; padding: 8px 14px; font-size: 13px; font-weight: 600; cursor: pointer;
  }}
  .btn-primary-green:hover {{ background: #047857; }}
  .btn-outline {{
    background: #fff; color: var(--th-text); border: 1px solid var(--border-input);
    border-radius: 8px; padding: 7px 13px; font-size: 13px; font-weight: 500; cursor: pointer;
    text-decoration: none; display: inline-flex; align-items: center; gap: 4px;
  }}
  .btn-outline:hover {{ background: var(--surface-sub); text-decoration: none; }}

  .stats-strip {{
    margin-top: 14px;
    background: var(--surface-sub);
    border: 1px solid #EEF2F6;
    border-radius: 12px;
    padding: 11px 16px;
    display: flex;
    flex-wrap: wrap;
    gap: 8px 22px;
    align-items: center;
    font-size: 13px;
    color: var(--th-text);
  }}
  .stat-item strong {{ color: var(--title); font-weight: 700; margin: 0 2px; }}
  .stat-item.warn {{ color: var(--orange-tx); }}
  .stat-item.warn strong {{ color: var(--orange-tx); }}

  .info-bar {{
    background: var(--amber-bg);
    border: 1px solid var(--amber-bd);
    color: var(--amber-tx);
    border-radius: 10px;
    padding: 10px 14px;
    font-size: 12.5px;
    margin-bottom: 14px;
    line-height: 1.55;
  }}

  .nm-filter-bar {{
    background: var(--surface-sub);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 12px;
    display: flex;
    flex-direction: column;
    gap: 10px;
    margin-bottom: 14px;
  }}
  .filter-row {{ display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px; }}
  .pill-group {{ display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }}
  .pill {{
    padding: 5px 12px; border-radius: 999px; border: 1px solid var(--border-input);
    background: #fff; color: var(--muted); font-size: 12.5px; font-weight: 500; cursor: pointer;
  }}
  .pill:hover {{ border-color: var(--teal); color: var(--teal); }}
  .pill.active {{ background: var(--teal); border-color: var(--teal); color: #fff; font-weight: 600; }}
  .view-toggle {{ display: inline-flex; background: #fff; border: 1px solid var(--border-input); border-radius: 8px; overflow: hidden; }}
  .view-toggle button {{ border: none; background: transparent; padding: 5px 11px; font-size: 12.5px; color: var(--muted); cursor: pointer; font-weight: 500; }}
  .view-toggle button.active {{ background: var(--title); color: #fff; font-weight: 600; }}

  .controls-row {{
    display: grid;
    grid-template-columns: minmax(220px, 1.5fr) minmax(200px, 1.2fr) minmax(150px, 0.8fr) auto;
    gap: 8px;
    align-items: center;
  }}
  .ctrl-input, .ctrl-select {{
    width: 100%; padding: 7px 10px; border: 1px solid var(--border-input);
    border-radius: 8px; background: #fff; color: var(--text); font-size: 13px; outline: none;
  }}
  .ctrl-input:focus, .ctrl-select:focus {{ border-color: var(--teal); }}
  .btn-reset {{
    padding: 7px 11px; border: 1px solid var(--border-input); border-radius: 8px;
    background: #fff; color: var(--muted); font-size: 12.5px; cursor: pointer; white-space: nowrap;
  }}
  .btn-reset:hover {{ background: #F1F5F9; color: var(--title); }}

  /* 表格视图（图片 | 型号 | 商品标题 | 店铺名称 | 上新时间 | 价格(元)） */
  .nm-table-wrap {{
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 12px;
    overflow-x: auto;
    box-shadow: var(--shadow);
  }}
  table.nm-table {{ width: 100%; min-width: 900px; border-collapse: collapse; table-layout: fixed; font-size: 13px; }}
  table.nm-table thead th {{
    background: var(--th-bg); color: var(--th-text); font-weight: 700; text-align: left;
    padding: 10px 10px; border-bottom: 1px solid var(--border); border-right: 1px solid var(--border); white-space: nowrap;
  }}
  table.nm-table thead th:last-child {{ border-right: none; }}
  table.nm-table tbody td {{
    padding: 9px 10px; border-bottom: 1px solid var(--border); border-right: 1px solid var(--border);
    vertical-align: middle; color: var(--text); word-wrap: break-word;
  }}
  table.nm-table tbody td:last-child {{ border-right: none; }}
  table.nm-table tbody tr:last-child td {{ border-bottom: none; }}
  table.nm-table tbody tr:hover {{ background: #F8FAFC; }}

  .col-img {{ width: 92px; }}
  .col-model {{ width: 190px; }}
  .col-title {{ width: auto; }}
  .col-shop {{ width: 220px; }}
  .col-date {{ width: 120px; }}
  .col-price {{ width: 92px; text-align: right; }}
  .col-link {{ width: 82px; text-align: center; }}
  .row-link-btn {{ display: inline-block; font-size: 12px; font-weight: 500; color: var(--blue); background: #EFF6FF; border: 1px solid #BFDBFE; border-radius: 6px; padding: 3px 8px; white-space: nowrap; text-decoration: none; }}
  .row-link-btn:hover {{ background: #DBEAFE; text-decoration: none; }}

  /* 纯文本型号单元格（无超链接，方便直接选中复制） */
  .model-plain {{
    display: inline-block;
    font-weight: 600;
    color: var(--title);
    line-height: 1.4;
    user-select: text;
    -webkit-user-select: text;
    cursor: text;
  }}

  .thumb-box {{
    width: 72px; height: 72px; border-radius: 8px; border: 1px solid var(--border);
    overflow: hidden; background: #F1F5F9; display: flex; align-items: center; justify-content: center; cursor: zoom-in;
  }}
  .thumb-box img {{ width: 100%; height: 100%; object-fit: cover; display: block; }}
  .img-fallback {{
    width: 100%; height: 100%; display: flex; flex-direction: column; align-items: center; justify-content: center;
    font-size: 10.5px; color: #94A3B8; text-align: center; line-height: 1.25; padding: 4px; background: #F8FAFC;
  }}
  .prod-title {{
    color: var(--text); font-weight: 400; line-height: 1.45; user-select: text; -webkit-user-select: text; cursor: text;
    display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden;
  }}
  .shop-chip {{
    display: inline-block; font-size: 12px; color: var(--th-text); background: #F1F5F9;
    border: 1px solid var(--border); border-radius: 6px; padding: 2px 7px; cursor: pointer; line-height: 1.35;
  }}
  .shop-chip:hover {{ background: #E2E8F0; color: var(--title); }}
  .date-badge {{ display: inline-block; font-size: 11px; font-weight: 600; padding: 1px 6px; border-radius: 999px; margin-bottom: 2px; }}
  .date-badge.today {{ background: #FEE2E2; color: #B91C1C; }}
  .date-badge.yest {{ background: #FEF3C7; color: #92400E; }}
  .date-iso {{ font-size: 12px; color: var(--sub); display: block; }}
  .price-val {{ font-size: 14.5px; font-weight: 700; color: var(--orange-solid); white-space: nowrap; }}
  .price-val small {{ font-size: 11.5px; font-weight: 600; margin-right: 1px; }}

  /* 卡片网格 */
  .card-grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 14px; }}
  .p-card {{
    background: #fff; border: 1px solid var(--border); border-radius: 12px; overflow: hidden;
    display: flex; flex-direction: column; box-shadow: var(--shadow);
  }}
  .p-card-img {{
    width: 100%; aspect-ratio: 1 / 1; background: #F1F5F9; overflow: hidden; position: relative;
    cursor: zoom-in; border-bottom: 1px solid var(--border);
  }}
  .p-card-img img {{ width: 100%; height: 100%; object-fit: cover; display: block; }}
  .p-card-badge {{
    position: absolute; top: 8px; left: 8px; font-size: 11px; font-weight: 600;
    padding: 2px 7px; border-radius: 999px; background: rgba(15, 23, 42, 0.72); color: #fff;
  }}
  .p-card-badge.today {{ background: #DC2626; }}
  .p-card-badge.yest {{ background: #D97706; }}
  .p-card-body {{ padding: 10px 11px 12px; display: flex; flex-direction: column; gap: 5px; flex: 1; }}
  .p-card-price-row {{ display: flex; justify-content: space-between; align-items: baseline; gap: 6px; }}
  .p-card-date {{ font-size: 11.5px; color: var(--sub); }}
  .p-card-model {{ font-size: 12.5px; font-weight: 700; color: var(--title); user-select: text; }}
  .p-card-title {{
    font-size: 12px; line-height: 1.4; color: var(--muted); user-select: text; -webkit-user-select: text; cursor: text;
    display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden;
  }}
  .p-card-foot {{ margin-top: auto; display: flex; align-items: center; justify-content: space-between; gap: 6px; }}
  .p-card-shop {{
    font-size: 11.5px; color: var(--sub);
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis; cursor: pointer; flex: 1; min-width: 0;
  }}
  .p-card-shop:hover {{ color: var(--blue); }}

  .pager {{
    margin-top: 14px; display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center;
    gap: 10px; background: #fff; border: 1px solid var(--border); border-radius: 10px;
    padding: 10px 14px; font-size: 13px; color: var(--muted);
  }}
  .pager-btns {{ display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }}
  .pager button {{ padding: 5px 11px; border: 1px solid var(--border-input); background: #fff; color: var(--text); border-radius: 7px; font-size: 12.5px; cursor: pointer; }}
  .pager button:hover:not(:disabled) {{ background: var(--surface-sub); }}
  .pager button:disabled {{ opacity: 0.45; cursor: not-allowed; }}
  .pager button.active {{ background: var(--title); color: #fff; border-color: var(--title); font-weight: 600; }}

  .empty-state {{
    background: #fff; border: 1px dashed var(--border-input); border-radius: 12px;
    padding: 48px 20px; text-align: center; color: var(--sub);
  }}

  /* Lightbox */
  .lb-mask {{
    display: none; position: fixed; inset: 0; background: rgba(15, 23, 42, 0.72);
    z-index: 9999; align-items: center; justify-content: center; padding: 20px;
  }}
  .lb-mask.open {{ display: flex; }}
  .lb-box {{ background: #fff; border-radius: 14px; max-width: 520px; width: 100%; overflow: hidden; box-shadow: 0 20px 50px rgba(0,0,0,0.28); }}
  .lb-img-wrap {{ background: #F8FAFC; aspect-ratio: 1 / 1; max-height: 390px; width: 100%; display: flex; align-items: center; justify-content: center; overflow: hidden; }}
  .lb-img-wrap img {{ max-width: 100%; max-height: 100%; object-fit: contain; }}
  .lb-info {{ padding: 14px 18px 16px; }}
  .lb-model {{ font-size: 14.5px; font-weight: 700; color: var(--title); margin: 0 0 4px; user-select: text; }}
  .lb-title {{ font-size: 13px; color: var(--muted); margin: 0 0 8px; line-height: 1.45; }}
  .lb-meta {{ display: flex; justify-content: space-between; align-items: center; font-size: 12.5px; color: var(--sub); margin-bottom: 12px; }}
  .lb-actions {{ display: flex; justify-content: flex-end; gap: 8px; }}

  footer.site-footer {{
    margin-top: 24px; padding-top: 14px; border-top: 1px solid var(--border-side);
    font-size: 12px; color: var(--sub); text-align: center;
  }}


  .active-filter-strip {{
    display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap;
    padding: 8px 14px; margin-bottom: 12px; background: #F0F9FF; border: 1px solid #BAE6FD;
    border-radius: 10px; font-size: 13px; color: #0C4A6E;
  }}
  .active-filter-strip.is-clean {{ background: #F8FAFC; border-color: #E2E8F0; color: #475569; }}
  .active-filter-reset {{
    border: 1px solid #7DD3FC; background: #fff; color: #0369A1; border-radius: 7px;
    padding: 3px 10px; font-size: 12px; font-weight: 600; cursor: pointer;
  }}
  .active-filter-reset:hover {{ background: #E0F2FE; }}
  .active-filter-reset.is-hidden {{ display: none; }}
  .drawer-badge {{
    display: inline-flex; align-items: center; justify-content: center; min-width: 19px; height: 19px;
    padding: 0 6px; border-radius: 999px; background: var(--teal); color: #fff; font-size: 11px; font-weight: 700;
  }}
  .drawer-badge.is-hidden {{ display: none; }}

  @media (max-width: 900px) {{
    .top-bar {{ padding: 10px 14px; }}
    .main-wrap {{ padding: 14px 14px 40px; }}
    .controls-row {{ grid-template-columns: 1fr 1fr; }}
  }}
  @media (max-width: 600px) {{
    .controls-row {{ grid-template-columns: 1fr; }}
    .card-grid {{ grid-template-columns: repeat(2, 1fr); gap: 10px; }}
  }}
</style>
</head>
<body>

<div class="drawer-backdrop" id="drawer-backdrop"></div>
<aside class="sidebar" id="sidebar-drawer" aria-label="站点导航">
  <div class="side-title">
    <span>导航与筛选</span>
    <button type="button" class="drawer-close-btn" id="drawer-close-btn">收起 ×</button>
  </div>
  <div class="side-search-wrap">
    <input type="text" class="side-search" id="side-search" placeholder="搜索型号/标题/店铺/日期...">
  </div>
  <div class="side-meta">
    <span id="side-count">共 {len(items)} 款</span>
    <span>空格多词 AND · Esc清空</span>
  </div>
  <div class="side-nav-list">
    <a class="side-btn" href="index.html"><span>主页</span></a>
    <a class="side-btn" href="index.html#fav"><span>★ 我的收藏</span></a>
    <a class="side-btn hot" href="index.html#hot"><span>热点 / 多站报道</span></a>
    <a class="side-btn new-models" href="index.html#newmodels"><span>新品型号表</span></a>
    <a class="side-btn ali-btn" href="1688.html"><span>1688 关注上新</span><span class="badge">{len(items)} 款</span></a>
    <button type="button" class="side-btn export-btn" id="btn-export-all">导出全部 1688 CSV</button>
  </div>
  <div class="side-hint">侧栏默认隐藏以释放全宽视野；随时点击左上角「☰ 导航 / 筛选」展开或按 Esc 收起。</div>
  <div class="side-top-link" onclick="window.scrollTo({{top:0,behavior:'smooth'}});closeDrawer();">↑ 返回顶部</div>
</aside>

<div class="top-bar">
  <button type="button" class="menu-toggle-btn" id="menu-toggle-btn" aria-expanded="false" aria-controls="sidebar-drawer">☰ 导航 / 筛选 <span class="drawer-badge is-hidden" id="drawer-filter-badge">0</span></button>
  <div class="top-bar-right">
    <button type="button" class="btn-primary-green" id="btn-export-filtered">导出当前筛选 CSV</button>
    <a class="btn-outline" href="index.html">← 返回主页</a>
  </div>
</div>

<main class="main-wrap">
  <header class="hero">
    <div class="hero-top">
      <div>
        <div class="hero-kicker">1688 数据拉取时间：{pulled_at}（北京时间） · 独立于主站日报更新节奏</div>
        <h1>1688 关注上新</h1>
        <p class="hero-sub">独立页面：含自动提取「型号」纯文本列（便于直接复制）、缩略图预览、多条件筛选与 CSV 导出。</p>
      </div>
    </div>
    <div class="stats-strip" id="stats-strip">
      <span class="stat-item">当前显示：<strong id="stat-shown">{len(items)}</strong> / {len(items)} 款</span>
      <span class="stat-item">涉及店铺：<strong id="stat-shops">{len(shops_sorted)}</strong> 家</span>
      <span class="stat-item">1688 数据拉取时间：<strong>{pulled_at}（北京时间）</strong></span>
      <span class="stat-item">日期跨度：<strong>{min_date}</strong> 至 <strong>{max_date}</strong></span>
      <span class="stat-item">价格区间：<strong id="stat-price">¥{min_price:.2f} – ¥{max_price:.2f}</strong></span>
      <span class="stat-item warn" id="stat-img-fail-wrap" style="display:none;">当前页图片加载失败：<strong id="stat-img-fail">0</strong> 张</span>
    </div>
  </header>

  <div class="info-bar">
    <strong>说明：</strong>「型号」和「商品标题」两列均为纯文本（无超链接），可直接框选复制；如需打开 1688 详情页，请点击行尾「打开 ↗」按钮。所有商品图已启用 <code>referrerpolicy="no-referrer"</code> 与 <code>loading="lazy"</code>，个别图片如无法加载将自动显示占位框。
  </div>

  <section class="nm-filter-bar">
    <div class="filter-row">
      <div class="pill-group" id="date-pills">
        <button type="button" class="pill active" data-days="all">全部 ({len(items)})</button>
        <button type="button" class="pill" data-days="0">今日上新 ({cnt_today})</button>
        <button type="button" class="pill" data-days="1">昨日上新 ({cnt_yest})</button>
        <button type="button" class="pill" data-days="7_excl" title="{d7_start} 至 {d7_end}（不含今日与昨日上新）">近7天(不含今昨) ({cnt_7d_excl})</button>
        <button type="button" class="pill" data-days="13">近14天 ({cnt_14d})</button>
        <button type="button" class="pill" data-days="30">近30天 ({cnt_30d})</button>
      </div>
      <div class="view-toggle" role="group" aria-label="视图切换">
        <button type="button" id="view-table" class="active">表格视图</button>
        <button type="button" id="view-grid">卡片网格</button>
      </div>
    </div>

    <div class="controls-row">
      <input type="text" class="ctrl-input" id="kw-input" placeholder="搜索型号/商品标题/店铺/日期（空格多词 AND，如：爱国者 T600）">
      <select class="ctrl-select" id="shop-select">
        <option value="">全部店铺（{len(shops_sorted)} 家）</option>
      </select>
      <select class="ctrl-select" id="sort-select">
        <option value="newest">排序：最新上新</option>
        <option value="oldest">排序：最早上新</option>
        <option value="price_asc">排序：价格从低到高</option>
        <option value="price_desc">排序：价格从高到低</option>
      </select>
      <button type="button" class="btn-reset" id="btn-reset">重置筛选</button>
    </div>
  </section>

  <div class="active-filter-strip is-clean" id="active-filter-strip" aria-live="polite"><span id="active-filter-text">当前筛选：全部</span><button type="button" class="active-filter-reset is-hidden" id="active-filter-reset">重置筛选</button></div>
  <div id="result-container"></div>

  <div class="pager" id="pager">
    <div id="pager-info">第 1 / 1 页</div>
    <div class="pager-btns">
      <select class="ctrl-select" id="pagesize-select" style="width:auto;padding:4px 8px;font-size:12.5px;">
        <option value="30">每页 30 条</option>
        <option value="60" selected>每页 60 条</option>
        <option value="120">每页 120 条</option>
        <option value="99999">显示全部</option>
      </select>
      <button type="button" id="pg-prev">上一页</button>
      <span id="pg-nums" style="display:inline-flex;gap:4px;"></span>
      <button type="button" id="pg-next">下一页</button>
    </div>
  </div>

  <footer class="site-footer">
    1688 关注上新 · 独立页面（1688 数据拉取时间：{pulled_at}（北京时间） · 独立于主站每日更新 · 共 {len(items)} 条 / {len(shops_sorted)} 家店铺）· <a href="index.html">返回科技资讯日报主页</a>
  </footer>
</main>

<div class="lb-mask" id="lb-mask">
  <div class="lb-box">
    <div class="lb-img-wrap" id="lb-img-wrap"></div>
    <div class="lb-info">
      <p class="lb-model" id="lb-model"></p>
      <p class="lb-title" id="lb-title"></p>
      <div class="lb-meta">
        <span id="lb-shop"></span>
        <span class="price-val" id="lb-price"></span>
      </div>
      <div class="lb-actions">
        <a class="btn-outline" id="lb-link" href="#" target="_blank" rel="noopener noreferrer">前往 1688 查看商品 ↗</a>
        <button type="button" class="btn-outline" id="lb-close">关闭</button>
      </div>
    </div>
  </div>
</div>

<script>
const ITEMS = {data_json};
const SHOPS = {shops_json};
// tuple: [shop, rawDate, isoDate, daysAgo, price, model, title, url, img]

const state = {{
  daysFilter: 'all',
  shop: '',
  kw: '',
  sort: 'newest',
  view: 'table',
  page: 1,
  pageSize: 60
}};
let filteredItems = ITEMS.slice();
let pageImgFailures = 0;

// 抽屉开关
const drawer = document.getElementById('sidebar-drawer');
const backdrop = document.getElementById('drawer-backdrop');
const toggleBtn = document.getElementById('menu-toggle-btn');
function openDrawer() {{
  drawer.classList.add('open');
  backdrop.classList.add('open');
  toggleBtn.setAttribute('aria-expanded', 'true');
}}
function closeDrawer() {{
  drawer.classList.remove('open');
  backdrop.classList.remove('open');
  toggleBtn.setAttribute('aria-expanded', 'false');
}}
toggleBtn.addEventListener('click', () => drawer.classList.contains('open') ? closeDrawer() : openDrawer());
document.getElementById('drawer-close-btn').addEventListener('click', closeDrawer);
backdrop.addEventListener('click', closeDrawer);

const shopSelect = document.getElementById('shop-select');
SHOPS.forEach(([name, count]) => {{
  const opt = document.createElement('option');
  opt.value = name;
  opt.textContent = `${{name}} (${{count}})`;
  shopSelect.appendChild(opt);
}});

function esc(str) {{
  return String(str).replace(/[&<>"']/g, ch => ({{ '&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;' }}[ch]));
}}

function dateBadgeHtml(daysAgo) {{
  if (daysAgo === 0) return '<span class="date-badge today">今日上新</span>';
  if (daysAgo === 1) return '<span class="date-badge yest">昨日上新</span>';
  return '';
}}

function handleImgError(imgEl) {{
  pageImgFailures += 1;
  const wrap = document.getElementById('stat-img-fail-wrap');
  const cnt = document.getElementById('stat-img-fail');
  if (wrap && cnt) {{ wrap.style.display = 'inline'; cnt.textContent = pageImgFailures; }}
  const parent = imgEl.parentElement;
  if (!parent) return;
  parent.innerHTML = '<div class="img-fallback">图片暂不可用<br>行尾打开商品</div>';
  parent.style.cursor = 'default';
  parent.onclick = null;
}}

function openLightbox(idx) {{
  const it = filteredItems[idx];
  if (!it) return;
  const [shop, rawDate, isoDate, daysAgo, price, model, title, url, img] = it;
  const imgWrap = document.getElementById('lb-img-wrap');
  imgWrap.innerHTML = '';
  const im = document.createElement('img');
  im.src = img;
  im.alt = title;
  im.referrerPolicy = 'no-referrer';
  im.onerror = () => {{
    imgWrap.innerHTML = '<div class="img-fallback" style="font-size:13px;">图片加载失败，可点击下方按钮前往 1688 查看</div>';
  }};
  imgWrap.appendChild(im);
  document.getElementById('lb-model').textContent = model;
  document.getElementById('lb-title').textContent = title;
  document.getElementById('lb-shop').textContent = `${{shop}} · ${{isoDate}}`;
  document.getElementById('lb-price').textContent = `¥${{price.toFixed(2)}}`;
  document.getElementById('lb-link').href = url;
  document.getElementById('lb-mask').classList.add('open');
}}
function closeLightbox() {{ document.getElementById('lb-mask').classList.remove('open'); }}

function filterByShop(shopName) {{
  state.shop = shopName;
  shopSelect.value = shopName;
  state.page = 1;
  applyFilters();
  window.scrollTo({{ top: 0, behavior: 'smooth' }});
}}

function applyFilters() {{
  const terms = state.kw.trim().toLowerCase().split(/\\s+/).filter(Boolean);
  let res = ITEMS.filter(it => {{
    const [shop, rawDate, isoDate, daysAgo, price, model, title] = it;
    if (state.daysFilter !== 'all') {{
      if (state.daysFilter === '7_excl') {{
        if (daysAgo < 2 || daysAgo > 8) return false;
      }} else {{
        const d = Number(state.daysFilter);
        if (d === 0 || d === 1) {{ if (daysAgo !== d) return false; }}
        else {{ if (daysAgo > d) return false; }}
      }}
    }}
    if (state.shop && shop !== state.shop) return false;
    if (terms.length) {{
      const hay = `${{model}} ${{title}} ${{shop}} ${{rawDate}} ${{isoDate}}`.toLowerCase();
      for (const t of terms) {{ if (!hay.includes(t)) return false; }}
    }}
    return true;
  }});

  if (state.sort === 'newest') res.sort((a, b) => a[3] - b[3]);
  else if (state.sort === 'oldest') res.sort((a, b) => b[3] - a[3]);
  else if (state.sort === 'price_asc') res.sort((a, b) => a[4] - b[4]);
  else if (state.sort === 'price_desc') res.sort((a, b) => b[4] - a[4]);

  filteredItems = res;
  render();
}}

function render() {{
  pageImgFailures = 0;
  document.getElementById('stat-img-fail-wrap').style.display = 'none';
  const total = filteredItems.length;
  const shopSet = new Set(filteredItems.map(x => x[0]));
  document.getElementById('stat-shown').textContent = total;
  document.getElementById('stat-shops').textContent = shopSet.size;
  document.getElementById('side-count').textContent = `当前 ${{total}} 款`;

  if (total > 0) {{
    let minP = Infinity, maxP = -Infinity;
    for (const x of filteredItems) {{
      if (x[4] < minP) minP = x[4];
      if (x[4] > maxP) maxP = x[4];
    }}
    document.getElementById('stat-price').textContent = `¥${{minP.toFixed(2)}} – ¥${{maxP.toFixed(2)}}`;
  }} else {{
    document.getElementById('stat-price').textContent = '—';
  }}


  const afParts = [];
  if (state.daysFilter !== 'all') {{
    const dayLabels = {{ '0':'今日上新', '1':'昨日上新', '7_excl':'近7天(不含今昨)', '13':'近14天', '30':'近30天' }};
    afParts.push(`日期：${{dayLabels[state.daysFilter] || state.daysFilter}}`);
  }}
  if (state.shop) afParts.push(`店铺：${{state.shop}}`);
  if (state.kw.trim()) afParts.push(`关键词：${{state.kw.trim()}}`);
  if (state.sort !== 'newest') {{
    const sortLabels = {{ oldest:'最早上新', price_asc:'价格从低到高', price_desc:'价格从高到低' }};
    afParts.push(`排序：${{sortLabels[state.sort] || state.sort}}`);
  }}
  const afStrip = document.getElementById('active-filter-strip');
  const afText = document.getElementById('active-filter-text');
  const afReset = document.getElementById('active-filter-reset');
  const dBadge = document.getElementById('drawer-filter-badge');
  if (afText) afText.textContent = afParts.length ? `当前筛选：${{afParts.join(' · ')}} · 共 ${{total}} 款` : `当前筛选：全部 · 共 ${{total}} 款`;
  if (afStrip) afStrip.classList.toggle('is-clean', afParts.length === 0);
  if (afReset) afReset.classList.toggle('is-hidden', afParts.length === 0);
  if (dBadge) {{ dBadge.textContent = String(afParts.length); dBadge.classList.toggle('is-hidden', afParts.length === 0); }}

  const container = document.getElementById('result-container');
  const pager = document.getElementById('pager');
  if (total === 0) {{
    container.innerHTML = '<div class="empty-state">没有符合当前筛选条件的商品，可以清空关键词或点击「重置筛选」。</div>';
    pager.style.display = 'none';
    return;
  }}

  const totalPages = Math.max(1, Math.ceil(total / state.pageSize));
  if (state.page > totalPages) state.page = totalPages;
  const start = (state.page - 1) * state.pageSize;
  const end = Math.min(total, start + state.pageSize);
  const slice = filteredItems.slice(start, end);

  if (state.view === 'table') {{
    let html = `<div class="nm-table-wrap"><table class="nm-table">
      <thead><tr>
        <th class="col-img">图片</th>
        <th class="col-model">型号</th>
        <th class="col-title">商品标题</th>
        <th class="col-shop">店铺名称</th>
        <th class="col-date">上新时间</th>
        <th class="col-price">价格(元)</th>
        <th class="col-link">链接</th>
      </tr></thead><tbody>`;
    slice.forEach((it, i) => {{
      const gIdx = start + i;
      const [shop, rawDate, isoDate, daysAgo, price, model, title, url, img] = it;
      html += `<tr>
        <td>
          <div class="thumb-box" onclick="openLightbox(${{gIdx}})" title="点击放大查看图片">
            <img src="${{esc(img)}}" alt="${{esc(title)}}" loading="lazy" referrerpolicy="no-referrer" onerror="handleImgError(this)">
          </div>
        </td>
        <td><span class="model-plain">${{esc(model)}}</span></td>
        <td><span class="prod-title" title="${{esc(title)}}">${{esc(title)}}</span></td>
        <td><span class="shop-chip" data-shop="${{esc(shop)}}" title="点击仅看此店铺">${{esc(shop)}}</span></td>
        <td>${{dateBadgeHtml(daysAgo)}}<span class="date-iso">${{esc(isoDate)}}</span></td>
        <td class="col-price"><span class="price-val"><small>¥</small>${{price.toFixed(2)}}</span></td>
        <td class="col-link"><a class="row-link-btn" href="${{esc(url)}}" target="_blank" rel="noopener noreferrer">打开 ↗</a></td>
      </tr>`;
    }});
    html += '</tbody></table></div>';
    container.innerHTML = html;
  }} else {{
    let html = '<div class="card-grid">';
    slice.forEach((it, i) => {{
      const gIdx = start + i;
      const [shop, rawDate, isoDate, daysAgo, price, model, title, url, img] = it;
      const badgeCls = daysAgo === 0 ? 'today' : (daysAgo === 1 ? 'yest' : '');
      const badgeTxt = daysAgo === 0 ? '今日上新' : (daysAgo === 1 ? '昨日上新' : isoDate.slice(5));
      html += `<div class="p-card">
        <div class="p-card-img" onclick="openLightbox(${{gIdx}})" title="点击放大查看图片">
          <img src="${{esc(img)}}" alt="${{esc(title)}}" loading="lazy" referrerpolicy="no-referrer" onerror="handleImgError(this)">
          <span class="p-card-badge ${{badgeCls}}">${{badgeTxt}}</span>
        </div>
        <div class="p-card-body">
          <div class="p-card-price-row">
            <span class="price-val"><small>¥</small>${{price.toFixed(2)}}</span>
            <span class="p-card-date">${{esc(isoDate)}}</span>
          </div>
          <div class="p-card-model">${{esc(model)}}</div>
          <div class="p-card-title" title="${{esc(title)}}">${{esc(title)}}</div>
          <div class="p-card-foot"><div class="p-card-shop" data-shop="${{esc(shop)}}" title="${{esc(shop)}}（点击筛选该店铺）">🏪 ${{esc(shop)}}</div><a class="row-link-btn" href="${{esc(url)}}" target="_blank" rel="noopener noreferrer" style="padding:2px 6px;font-size:11px;">打开 ↗</a></div>
        </div>
      </div>`;
    }});
    html += '</div>';
    container.innerHTML = html;
  }}

  pager.style.display = 'flex';
  document.getElementById('pager-info').textContent = `显示第 ${{start + 1}}–${{end}} 条，共 ${{total}} 条（第 ${{state.page}} / ${{totalPages}} 页）`;
  document.getElementById('pg-prev').disabled = state.page <= 1;
  document.getElementById('pg-next').disabled = state.page >= totalPages;

  const pgNums = document.getElementById('pg-nums');
  pgNums.innerHTML = '';
  const maxBtns = 7;
  let pStart = Math.max(1, state.page - 3);
  let pEnd = Math.min(totalPages, pStart + maxBtns - 1);
  if (pEnd - pStart < maxBtns - 1) pStart = Math.max(1, pEnd - maxBtns + 1);
  for (let p = pStart; p <= pEnd; p++) {{
    const b = document.createElement('button');
    b.type = 'button';
    b.textContent = p;
    if (p === state.page) b.classList.add('active');
    b.onclick = () => {{ state.page = p; render(); window.scrollTo({{ top: 0, behavior: 'smooth' }}); }};
    pgNums.appendChild(b);
  }}
}}

function csvCell(v) {{
  let s = String(v == null ? '' : v);
  if (/^[=+@-]/.test(s)) s = "'" + s;
  if (/[",\\n\\r]/.test(s)) return '"' + s.replace(/"/g, '""') + '"';
  return s;
}}
function exportCsv(list, filename) {{
  const headers = ['店铺名称', '型号', '上新时间', '换算日期', '价格(元)', '商品标题', '商品链接', '图片链接'];
  const lines = [headers.join(',')];
  list.forEach(it => {{
    const [shop, rawDate, isoDate, daysAgo, price, model, title, url, img] = it;
    lines.push([shop, model, rawDate, isoDate, price.toFixed(2), title, url, img].map(csvCell).join(','));
  }});
  const blob = new Blob(['\\uFEFF' + lines.join('\\r\\n')], {{ type: 'text/csv;charset=utf-8;' }});
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  setTimeout(() => URL.revokeObjectURL(a.href), 1500);
}}

document.getElementById('result-container').addEventListener('click', e => {{
  const shop = e.target.closest('[data-shop]');
  if (shop) filterByShop(shop.dataset.shop);
}});

document.querySelectorAll('#date-pills .pill').forEach(btn => {{
  btn.addEventListener('click', () => {{
    document.querySelectorAll('#date-pills .pill').forEach(b => b.classList.remove('active'));
    btn.classList.add('active');
    state.daysFilter = btn.dataset.days;
    state.page = 1;
    applyFilters();
  }});
}});

const kwInput = document.getElementById('kw-input');
const sideSearch = document.getElementById('side-search');
let kwTimer;
function syncKw(val) {{
  kwInput.value = val;
  sideSearch.value = val;
  clearTimeout(kwTimer);
  kwTimer = setTimeout(() => {{ state.kw = val; state.page = 1; applyFilters(); }}, 120);
}}
kwInput.addEventListener('input', e => syncKw(e.target.value));
sideSearch.addEventListener('input', e => syncKw(e.target.value));
[kwInput, sideSearch].forEach(el => el.addEventListener('keydown', e => {{ if (e.key === 'Escape') syncKw(''); }}));

shopSelect.addEventListener('change', e => {{ state.shop = e.target.value; state.page = 1; applyFilters(); }});
document.getElementById('sort-select').addEventListener('change', e => {{ state.sort = e.target.value; state.page = 1; applyFilters(); }});
document.getElementById('pagesize-select').addEventListener('change', e => {{ state.pageSize = Number(e.target.value); state.page = 1; render(); }});
document.getElementById('view-table').addEventListener('click', () => {{
  state.view = 'table'; document.getElementById('view-table').classList.add('active'); document.getElementById('view-grid').classList.remove('active'); render();
}});
document.getElementById('view-grid').addEventListener('click', () => {{
  state.view = 'grid'; document.getElementById('view-grid').classList.add('active'); document.getElementById('view-table').classList.remove('active'); render();
}});
document.getElementById('active-filter-reset').addEventListener('click', () => document.getElementById('btn-reset').click());
document.getElementById('btn-reset').addEventListener('click', () => {{
  state.daysFilter = 'all'; state.shop = ''; state.kw = ''; state.sort = 'newest'; state.page = 1;
  kwInput.value = ''; sideSearch.value = ''; shopSelect.value = ''; document.getElementById('sort-select').value = 'newest';
  document.querySelectorAll('#date-pills .pill').forEach(b => b.classList.toggle('active', b.dataset.days === 'all'));
  applyFilters();
}});
document.getElementById('pg-prev').addEventListener('click', () => {{
  if (state.page > 1) {{ state.page--; render(); window.scrollTo({{ top: 0, behavior: 'smooth' }}); }}
}});
document.getElementById('pg-next').addEventListener('click', () => {{
  const tp = Math.max(1, Math.ceil(filteredItems.length / state.pageSize));
  if (state.page < tp) {{ state.page++; render(); window.scrollTo({{ top: 0, behavior: 'smooth' }}); }}
}});
document.getElementById('btn-export-filtered').addEventListener('click', () => exportCsv(filteredItems, '1688关注上新_筛选结果_{snapshot_date_str}.csv'));
document.getElementById('btn-export-all').addEventListener('click', () => exportCsv(ITEMS, '1688关注上新_全部_{snapshot_date_str}.csv'));
document.getElementById('lb-close').addEventListener('click', closeLightbox);
document.getElementById('lb-mask').addEventListener('click', e => {{ if (e.target.id === 'lb-mask') closeLightbox(); }});
document.addEventListener('keydown', e => {{
  if (e.key === 'Escape') {{ closeLightbox(); closeDrawer(); }}
}});

applyFilters();
</script>
</body>
</html>
"""


def main() -> int:
    items, snap_str, pulled_at = load_data()
    html = build_html(items, snap_str, pulled_at)
    OUT_HTML.write_text(html, encoding="utf-8")
    print(f"[OK] Built {OUT_HTML} ({len(items)} items, snapshot={snap_str}, {len(html.encode('utf-8'))} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
