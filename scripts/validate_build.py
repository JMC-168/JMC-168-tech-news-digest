"""Offline acceptance checks for placeholders, V19 controls and inline JavaScript."""
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from bs4 import BeautifulSoup
from release_dates import date_display


def validate(path):
    text = Path(path).read_text(encoding="utf-8")
    assert not re.search(r"__[A-Z][A-Z0-9_]*__|\{\{[A-Z_]+\}\}", text), "Unresolved placeholder"
    soup = BeautifulSoup(text, "html.parser")
    labels = json.loads((Path(__file__).resolve().parents[1] / "data/analysis_config.json").read_text(encoding="utf-8"))["stage_labels"]
    items = soup.select("section.cat-section:not(#history-favs-section) .feat-card, section.cat-section:not(#history-favs-section) .row-item")
    assert items, "Empty article page"
    assert len(soup.select("details.ev-fold")) == len(items), "Missing article evidence"
    for fold in soup.select("details.ev-fold"):
        assert not fold.has_attr("open"), "Evidence must default to collapsed"
        badge = fold.select_one(".ev-summary .ev-stage")
        assert badge and badge.select_one(".ev-stage-label").get_text(strip=True) in labels.values(), "Missing product stage badge"
        data = json.loads(fold.find_parent(attrs={"data-analysis": True})["data-analysis"])
        expected_date = date_display(data)
        displayed_date = fold.select_one(".ev-summary .ev-release-date")
        assert bool(displayed_date) == bool(expected_date), "Unexpected or missing release date"
        if displayed_date:
            if data.get("release_date"):
                assert displayed_date["datetime"] == expected_date
            else:
                assert displayed_date["data-month-day"] == data["release_month_day"]
                assert not displayed_date.has_attr("datetime"), "A year must not be invented"
        assert not fold.select_one(".ev-prov"), "Obsolete provisional badge"
        quotes = fold.select(".ev-quote")
        assert len(quotes) <= 2 and all(len(quote.get_text()) <= 180 for quote in quotes), "Evidence limit exceeded"
    for selector in ("#mobile-filter-btn", "#mobile-filter-badge", "#side-group-stage", "#fold-evidence", "#fold-product-stage", ".hb-ev-strip", "#home-version-tag", "#home-updated-tag"):
        assert soup.select_one(selector), f"Missing V19/V2 control: {selector}"
    assert len(soup.select("#overview > details.fold-panel")) == 5
    assert len(soup.select(".stage-btn[data-stage-filter]")) == 5
    assert soup.select_one("#side-products-btn") and soup.select_one("#products-section")
    assert [cell.get_text(strip=True) for cell in soup.select(".product-table thead th")] == ["产品型号", "发布时间 / 预计月份", "尺寸 / 屏幕", "发现来源", "核验来源"]
    model_ids = []
    for row in soup.select(".product-row"):
        meta = json.loads(row["data-product-meta"])
        model_ids.append(meta["id"])
        assert meta["discoveries"] and len(row.select(":scope > td")) == 4
    assert len(model_ids) == len(set(model_ids)), "Duplicate product models"
    assert not soup.select_one("#fold-evidence").has_attr("open")
    assert not soup.select_one("#fold-product-stage").has_attr("open")
    for marker in ("hot-cluster-fav-btn", "导出全部 CSV", "bottom: 24px", "aspect-ratio: 16 / 10", "is-expanded"):
        assert marker in text, f"Missing preserved V19 behavior: {marker}"
    scripts = soup.find_all("script", src=False)
    with tempfile.TemporaryDirectory(prefix="digest-js-") as directory:
        for index, script in enumerate(scripts):
            if script.get("type") in ("application/json", "application/ld+json"):
                continue
            js_file = Path(directory) / f"inline-{index}.js"
            js_file.write_text(script.get_text(), encoding="utf-8")
            subprocess.run(["node", "--check", str(js_file)], check=True)
    print(f"[PASS] {len(items)} articles; collapsed evidence, V19 controls, placeholders and {len(scripts)} inline JS checked")


if __name__ == "__main__":
    validate(sys.argv[1] if len(sys.argv) > 1 else "index.html")
