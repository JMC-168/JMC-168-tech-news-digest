# V29.4 外部核验合入记录

基于最新 main / V29.3，新分支 `codex/v29-4-verified-products`。本次为数据与小逻辑更新，升至 V29.4。

## 来源与合入

原附件逐字节存档于 [new_products_verified_v29.json](../data/imports/new_products_verified_v29.json)，SHA-256、原始元数据及导入行号保存在覆盖文件和 [覆盖率报告](V29_4_COVERAGE.json)。45 条记录全部按规范化完整型号精确匹配，未模糊猜测新型号；原有 Apple 等手工字段保留。

导入字段包括 stage、release_region、stage_time、dimensions_screen、us_opportunity、preferred_accessories、dev_advice、verification_status 和全部 verification_sources。附件名为 `verify_links` 的来源字段映射为现有 `verification_sources`，同 URL 合并，原 45 条记录本身仍完整保留。建议分类使用网站既有 10 类目 ID。附件 7 条阶段修正全部合入，其中 Exynos 为非整机而移出展示，其余 6 条应用于型号表；8 条原始错位分类按 suggested_category 修正。

**这些是用户提供的外部核验资料，不是本任务对 45 条记录重新逐项官网核实。** 保留原 26 条“已核验”、18 条“早期传闻/待核验”和 1 条“非整机硬件”；去重展示后为 25 条已核验、17 条待核验。链接可能是媒体、规格库或栏目页，100% 有链接不代表 100% 厂商确认。传闻与参考型号尺寸保留原文标签，并在页面提示尚未作为确认整机尺寸。

导入是显式的离线维护工具，**不会在定时任务中调用**：

```sh
python scripts/import_verified_products.py data/imports/new_products_verified_v29.json \
  --merge 'Oppo Reno 17 F=Oppo Reno 17 F 5G' \
  --merge 'Motorola Razr Flex=Motorola Razr Flex 27'
```

重复维护时应检查既有记录的人工备注。缺少精确匹配、非法 URL、别名冲突、重定向目标缺失或循环均报错，不静默丢行。日常 `update_digest.py` 继续只读覆盖文件，工作流运行前后逐字节比较；release_region 不从 RSS 新闻地区标签覆盖，不随文章滚动窗口删除。

## 去重与非整机

- Oppo Reno 17 F 指向 Oppo Reno 17 F 5G 主条目，双方发现来源汇总；原两条外部核验记录、各自原文均保留。
- Razr Flex 指向 Razr Flex 27。除原有收录导语外，[Tech Advisor](https://www.techadvisor.com/article/3313854/motorola-officially-teases-razr-flex-27-ahead-of-launch.html)明确将两者作为同款称呼；已合并为一行并保留身份关系来源。
- Razr X 暂保留区域条目。[Notebookcheck](https://www.notebookcheck.net/Motorola-s-compact-iPhone-Duo-rival-poses-for-real-life-photos.1483344.0.html)称其为中国区版本；完整地区配置及型号差异未获厂商确认，页面备注说明该疑点，不将其视作单独开模依据。附件中的预计地区原值仍保留，备注提示待核对。
- Samsung Exynos 2700 及同类可识别 SoC / 调制解调器组件不进入整机型号表；原文章、收藏和全量文章 CSV 保留。该条核验数据仍在覆盖文件中，`is_new_hardware=false`，不删除来源。

45 条输入 − 2 组别名重复 − 1 条非整机 = **42 行展示**。具体身份合并由 `merged_into` 明确维护，不根据相似名字自动推断。

## 地区与 CSV

release_region 独立保留，地区缺失显示“发布地区未注明”。阶段/时间本身已有地区时不再重复追加；只有部分地区出现时仅补足缺少的名称。悬停可查看完整限定说明。

页面仍为原九列；新品 CSV 在原九列后增加“发布地区”，共十列，完整保留原始地区及限定说明。UTF-8 BOM、全型号导出行为不变，原文章 CSV 仍为十七列。

## 覆盖率（按实际数据重算）

| 指标 | V29.3 展示（45 行） | 附件原始（45 条） | V29.4 展示（42 行） |
| --- | --- | --- | --- |
| 有外部核验链接 | 2 / 45，4.4% | 45 / 45，100% | 42 / 42，100% |
| 阶段/时间含日期或窗口线索 | 6 / 45，13.3% | 43 / 45，95.6% | 40 / 42，95.2% |
| 可用发布日/预计窗口（排除仅报道/贸易记录日期） | 6 / 45，13.3% | 40 / 45，88.9% | 37 / 42，88.1% |
| 含尺寸/屏幕/形态线索（包括爆料和参考型号） | 2 / 45，4.4% | 39 / 45，86.7% | 37 / 42，88.1% |
| 独立字段明确地区（含预计地区） | 0 / 45，0% | 38 / 45，84.4% | 35 / 42，83.3% |
| 外部“已核验”状态且有链接 | 2 / 45，4.4% | 26 / 45，57.8% | 25 / 42，59.5% |

“时间线索”包含附件明确标为报道/认证的日期，不能等同发布日期。37 条的严格口径排除了 Casio 仅报道即将登陆、S27 FE 贸易记录、Galaxy Studio 报道日期。尺寸/形态覆盖包含无屏幕设备形态、传闻和参考型号，不代表 37 款已有可靠三围；例如电池容量本身不算尺寸/形态。原附件所列公制参数统计与本报告口径不同，本报告另将厚度等 mm/cm 参数计入，不把它们全当作三围。

报告可用 `scripts/product_coverage.py` 复算；基线来自报告记录的 main 提交中的型号 JSON。原附件的统计原样保存在 external_review.provided_summary_stats，不替代重算结果。

## 验收（2026-12-24）

- **117 项 Python 单元测试通过**，覆盖 45 条精确导入与字段保留、重复导入、7 条阶段 / 8 条类目修正、重定向循环 / 错误链接、发现来源并集、芯片仅从型号表排除、地区完整 / 部分重复及未知地区、定时更新不改写覆盖文件、10 列 CSV 保留完整地区，以及没有日期的维护说明仍显示“发布时间暂未知”。
- `python -m py_compile` 通过，覆盖原采集 / 分析 / 日期 / 版本 / 验证脚本，以及新增导入与覆盖率模块。
- 本次快照复用 main 的 787 篇文章，按现有 `bump_version(..., 'minor')` 生成 **V29.4**。文章数据未被改写，45 条核验原记录保留，型号展示为 42 行。
- `--dry-run` 为离线运行，`material_changed=False`；预览 HTML 与提交生成页逐字节一致，覆盖文件内容不变。
- 占位符清空、内联 JavaScript `node --check`、页面原 10 类目 / 四态 / 收藏 / 热点交互回归通过；型号页九列、新品 CSV 十列及原文章 CSV 十七列均通过 DOM 检查。
- DOM / CSS 检查不等同真实浏览器视觉验收。此 PR 未提前合并或部署。
