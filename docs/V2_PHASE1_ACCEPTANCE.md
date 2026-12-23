# V2 第一阶段验收记录

分支：`codex/v2-phase-one`，从 `origin/main` 的 `5a205a1` 新建，未继承 PR #2 的旧采集或部署方案。此次以用户提供的 `index_v20_preview (1).html` 为新增样式参考；不添加可移除筛选标签栏。

## 本地验证

- Python 3.12：`py_compile` 通过；28 项单元测试通过。
- 完全离线 `--dry-run` 通过，813 篇文章均有默认收起的 `details.ev-fold`；不改缓存或版本。
- 所有模板占位符已清空；内联 JS `node --check` 通过。
- DOM 交互测试通过：热点汇总一键收藏、分析快照保存、历史收藏兼容及过期清理、英文原题展开、移动筛选抽屉与角标、启用筛选后的全量 17 列 CSV。
- 对比基底：原 V19 CSS 前缀逐字保持；`translate_with_gemini` 函数 AST 完全一致；收藏存储键、URL 归一化函数与 60 天 TTL 保持不变。
- 连续两次相同实抓输入（第二次正文预算设为 0，隔离新增补抓影响）：最后一次 `material_changed=False`、`changed=0`，cache / version / HTML 三个文件内容完全不变，版本保持 V20。另有确定性单元测试覆盖这一行为。
- `git diff --check` 通过。

## 实际四站采集

本地首次实抓 RSS：Notebookcheck 500 条、Tech Advisor 20 条、Android Headlines 35 条、PhoneArena 50 条。合并、去重和保留原有文章窗口后共 813 篇。

| 判断来源 | 篇数 |
| --- | ---: |
| article_html | 100 |
| rss_fulltext | 55 |
| rss_summary | 427 |
| legacy_rule | 231 |

本轮 100 次文章 HTML 请求均为 Notebookcheck，成功取得可用正文；其他三站没有文章 HTML 请求。单次预算未覆盖的 Notebookcheck 后续继续补抓；其他站点不再出现在 RSS 的旧缓存保留 legacy_rule + provisional，直到自然离开窗口。未存冗余全文。当前没有待重试条目，403、空正文、延迟重试、耗尽与过窗清理由离线测试覆盖。

指定实测文章已在真实缓存中核实：

| 标题 | lifecycle / product_stage / event_type | 判断来源 |
| --- | --- | --- |
| Lenovo Yoga foldable tablet leaks with Windows support and 11.6-inch display | new / upcoming / leak | article_html |
| Motorola Razr Flex: Leaks and rumours for Moto’s iPhone Duo competitor | new / upcoming / leak | rss_fulltext |

原 `main` 的版本文件是 18，模板已包含 V19 确认控件。新分支的真实数据更新与 RSS 抓取状态同步分别触发一次递增，当前生成页为 V20；后续无变化运行不递增。

## 上线前复核

PR 检查会在 GitHub Actions 的临时文件中再运行离线验证和有预算的实抓预览，不使用翻译密钥、不提交、不部署。结果以 PR Checks 为准。

现网仍使用旧的 Pages 分支发布源。正式合并部署前，按 README 将 Source 选择 GitHub Actions；随后同一生产工作流显式上传并部署 Pages artifact，不依赖机器人提交触发二次构建。

未在真实浏览器中完成桌面/手机视觉验收；已验证原样式未被改写及 DOM 控件行为。规则分类与短证据不能替代人工核实，unknown 和“待复核”有意保留，不宣称所有正文都能可靠确定首次发布时间。
