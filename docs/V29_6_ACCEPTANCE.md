# V29.6 验收记录

基线：`main` 的 `55ad354`（V29.5）。小版本规则：29.5 → 29.6。

## 更新内容

- 自动更新改为 `0 1 * * *`：每天北京时间 09:00，保留手动运行、串行并发组和显式 Pages 部署。GitHub 实际调度可能延迟。
- 阶段/时间统一清理重复行、重复分号段和重复的未知时间/地区提示。保留原始手工数据及未官宣说明；已有具体国家时不另补一行“全球”。完整 `release_region` 仍保留在悬停提示和新品 CSV 第 10 列。
- 回归检查用户列出的 10 款型号，去除重复补充行。
- 移除 Razr Flex 27 的旧行号合并建议，不改变已有同款合并与来源汇总。
- 表格最小宽度 1500px → 1180px，内边距 13px/12px → 9px/8px，固定列布局。多篇来源仍默认收起，单篇来源一行省略并保留完整标题悬停提示。

## 三处核验来源修正

1. Oura Ring 5 Max：[Tech Advisor 具体文章](https://www.techadvisor.com/article/3320244/oura-ring-max-5-smart-device-fitness-tracker.html) 替换泛列表页。报道线索为 Ring Max Charger，不确认最终产品名、发布日期或尺寸；保留早期传闻/待核验并显示限制。
2. OnePlus Turbo 7：[Notebookcheck 标准版报道](https://www.notebookcheck.net/oneplus-launches-gaming-focused-smartphone-with-10-000-mah-battery-and-165-hz-display.1481722.0.html) 替换两条仅指向 Pro 的来源。请求返回 HTTP 200，正文明确区分标准版与 Pro；标准版为 10,000mAh / 165Hz。未确认美国上市。
3. Samsung Galaxy Studio：[SamMobile 头戴式耳机报道](https://www.sammobile.com/news/samsung-galaxy-studio-headphones-airpods-max-rival/) 替换条形音箱报道。保留待核验，将错位的音箱形态和配件改为耳机线索；认证与媒体传闻不等于官方发布。

原始附件归档 `data/imports/new_products_verified_v29.json` 不变。实时覆盖文件仅修改上述 3 款及 Razr Flex 27，原有文章、发现来源、收藏键不变。

## 本地验证

- Python 单元测试：127 项通过，包含每日 cron、10 款渲染、未知提示去重、清理幂等、完整地区保留及链接修正回归。
- 所有 `scripts/*.py` 执行 `python -m py_compile`：通过。
- 离线 `--dry-run`：792 篇文章、42 个型号，`material_changed=False`；不写缓存、版本及手工覆盖文件。
- 离线输出与提交的 `index.html` 逐字节相同，版本 V29.6。
- `validate_build.py`：占位符清空、792 篇判断依据、原有导航/阶段筛选、9 列表格及内联 JS `node --check` 通过。
- `tests/check_interactions.cjs`：搜索/筛选、收藏、折叠来源、新品 CSV 的 BOM/10 列及原文章 CSV 的 17 列通过。
- `git diff --check`：通过。

限制：桌面预览工具未批准操作 Chrome，未提供进一步原因；未声称完成浏览器目视或像素级布局验收。CSS 与 DOM 检查通过，合并前可用 PR 的预览 HTML 复核实际列宽。
