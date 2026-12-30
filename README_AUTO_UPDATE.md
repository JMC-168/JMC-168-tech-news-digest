# 科技资讯自动更新：V2 第一阶段

四站 RSS 发现 → 按来源取正文/摘要 → 可配置规则分析与短证据 → 生成静态 HTML → GitHub Pages。
无需新增付费服务、模型或 API Key；不上 ONNX。既有中文标题与可选 Gemini 翻译函数保持不变，未设置原有密钥时新文章仍显示英文。

## 合并与首次上线

1. 准备上线时，在仓库 **Settings → Pages → Build and deployment → Source** 选择 **GitHub Actions**。现有站点仍是旧的分支发布方式；本 PR 不提前修改线上设置。
2. 合并经过复核的分支到 `main`，将触发更新与发布。
3. **Actions → Update Tech News Digest → Run workflow**（分支 `main`），检查 `update` 与 `deploy` 均成功。站点地址保持 https://jmc-168.github.io/JMC-168-tech-news-digest/ 。

工作流直接使用 `configure-pages@v5` → `upload-pages-artifact@v4` → `deploy-pages@v4`，发布包含 `index.html`、`1688.html` 和 `.nojekyll` 的 `_site`。部署作业具有 `pages: write`、`id-token: write`，绑定 `github-pages` 环境；更新作业使用 `contents: write`。不依赖机器人推送触发另一个 Pages 构建。[GitHub 自定义工作流说明](https://docs.github.com/en/pages/getting-started-with-github-pages/using-custom-workflows-with-github-pages)

定时 `17 1 * * *`，即北京时间 **09:17**，每天一次，也可手动运行。GitHub 调度可能延迟，无法保证绝不漏过来源的短 RSS 窗口。并发组覆盖取数、提交和部署，`cancel-in-progress: false`，防止本工作流互相覆盖。

1688 独立页面读取手工维护的 `data/1688_new_arrivals.csv`，由 `python scripts/build_1688_page.py` 生成标准化 JSON 和 `1688.html`，随后生成主站以同步导航数量。`data/1688_meta.json` 的 `pulled_at` 是这份数据独立的拉取时间；日常重建和主站新闻更新不会修改它。本次随补丁导入的快照时间为 **2026-12-25 10:43（北京时间）**，并非工作流运行时间。更新 CSV 后请同步维护该元数据。

常规自动更新只在文章、分析或实际重试状态变化时更新时间戳、递增小版本并提交；无变化重跑不生成时间戳提交。旧的 `--force-bump` 参数仅兼容命令，不会无变化递增版本。

## 增量新闻与每日发布时间复核

新闻采集仍需轻量读取四站 RSS 以发现更新，但先按已保存的 URL 和各站最新文章日期过滤，旧条目不再重复提取正文、分类或翻译，也不在普通定时任务中重试旧文章。每站保留一天发现重叠，避免遗漏同日或延迟进入 RSS 的新链接；不是用网站构建时间当文章发布时间。最新日期检查点保存在 `data/cache.json` 的 `source_latest_dates`。四站原有正文/RSS取证策略不变。

每天北京时间09:17的同一工作流，对**所有“即将发布”型号**单独运行 `python scripts/review_release_dates.py`。每款读取最多两条已维护的核验来源，同一URL跨型号共享请求，支持 ETag/Last-Modified 条件请求；同一天重复运行复用结果。只保存页面摘要哈希、HTTP状态及发布日期/窗口线索，不保存全文、不重新查尺寸/配件/亚马逊。

结果保存在 `data/release_review.json`：`checked` 为完成来源读取，`new_date_clues` 为发现需确认的日期线索，`unavailable` 为阻拦/错误/无可靠正文。HTTP200、认证页或新闻更新时间不等于官方发布日期；这个免费规则检查不声称完成了人工语义核验。未经确认的线索不自动覆盖 `data/new_products.json` 的已维护时间。确有官宣变更时，按来源复核后再更新维护字段。实际每日检查会产生日期复核记录，同日无变化重跑不重复提交。

## 新品型号表的产品分析与亚马逊结果

新品型号页支持产品分析卡片 / 原始表格切换，并共用型号筛选。筛选栏在阅读时吸顶，避开顶部导航；复核清单保存在当前浏览器，与新闻收藏分开。原始 9 列表格及 10 列型号 CSV 保持不变。

美国亚马逊结果读取只读维护文件 `data/amazon_us_listings.json`，区分对应整机、同系列或近似版本、配件和本次未搜到；没有查询记录的新型号显示“尚未查询”。定时新闻刷新不自动访问亚马逊、不改写这些保存结果。页面不显示查询邮编或检查日期；搜索结果不代表实时库存或适配通过。配件检索词与询价问题是按硬件形态生成的建议。

## 版本规则：小改用小版本，大改升主版本

- 日常数据刷新、页面小修、文案和细节调整：`V28 → V28.1 → V28.2`。
- 小版本按整数连续递增：`V28.9 → V28.10 → V28.11`，不会自动跳到 V29。
- 大功能、架构或整体方案改动时，发布者明确选择主版本升级：`V28.11 → V29`，小版本归零；后续小改从 V29.1 开始。不根据新增文章数量判断大改。

`data/version.txt` 保存 `28` 或 `28.1`（不带 V），兼容旧整数版本。程序不使用小数运算，避免把 28.10 当成 28.1。

手动运行 **Update Tech News Digest** 时可选择 `release_level`：

| 选项 | 用途 |
| --- | --- |
| auto（默认） | 定时/普通更新；数据实变才增加小版本，无变化保持版本 |
| minor | 明确发布一次界面或代码小修，即使资讯数据没变，也增加小版本 |
| major | 明确发布一次大改，主版本加一，小版本归零 |

CLI 对应 `--release-level auto/minor/major`。显式 minor/major 是人为指定的一次发布，会更新版本、生成页和发布记录；常规自动任务仍不空提交。`--dry-run` 无论选哪种级别都不写缓存或版本。当前 V28 作为基准保留，后续首次小更新将进入 V28.1。

## 四站固定策略

配置集中在 `data/analysis_config.json`；以下策略依据 Probe News Sources #1，而非每次自动探测切换。

| 来源 | 发现 / 分析输入 | 请求文章 HTML |
| --- | --- | --- |
| Notebookcheck | RSS `News.152.100.html`（约 500 条）发现；提取文章正文 `article_html` | 是，有预算、重试与拦截熔断 |
| Tech Advisor | `/feed` 的完整 `description`，记为 `rss_fulltext` | 否 |
| Android Headlines | RSS `content:encoded`，记为 `rss_fulltext` | **否**，Probe 5/5 为 403 |
| PhoneArena | RSS `description`，记为 `rss_summary` | **否**，Probe 5/5 为 403 |

每篇按策略允许的 `rss_fulltext → article_html → rss_summary → title` 降级。禁用 HTML 的来源直接跳过该级；例如 Android Headlines 缺少 content:encoded 时使用 description，再降到标题。RSS 请求失败保留缓存，旧缓存未补分析时保留 `legacy_rule`。

正文与 RSS 全文仅在本次内存中使用，不存入仓库。展示摘要保持原有 200 字符限制，分析输入不采用此展示截断。

Notebookcheck 默认每次最多 100 次正文请求、总预算 360 秒、单次超时 12 秒、间隔 1 秒；新文章优先，其次最近文章。403/429 或验证码触发本轮来源熔断，其余文章仍可正常浏览摘要。初次失败后最多重试 3 次，间隔 12 / 24 / 72 小时，耗尽后标记 exhausted；retry 只存在于滚动 7 天文章窗口，离开窗口即删除。成功正文不因下一次只有摘要而降级，也不重复抓取未变化的成功正文。

## 数据、证据与产品阶段

`data/cache.json` schema 升至 2，原 URL 归一化函数、`norm_url`、收藏存储键和 60 天期限不变。新增顶层字段：

| 字段 | 含义 |
| --- | --- |
| `product_stage` | upcoming / just_released / existing / unknown |
| `event_type` | leak / teaser / launch / regional_launch / review / deal / update / other |
| `evidence_source` | article_html / rss_fulltext / rss_summary / title / legacy_rule |
| `evidence` | 最多 2 条、每条最多 180 个 Unicode 字符的原文短句 |
| `reason_zh` | 配置模板生成的中文理由 |
| `provisional` | 内部保留的证据充分性标记，兼容已有缓存和收藏；页面标签直接显示 product_stage |
| `release_date` | 可确认的产品发布或首次开售日期，YYYY-MM-DD；没有明确日期则为空或缺省 |
| `release_date_kind` | launch / first_sale，区分发布与首次开售 |
| `release_date_precision` / `release_month_day` | day 或 month_day；原文只有月日时保存 MM-DD，不填写 release_date 年份 |
| `release_date_source` / `release_date_evidence` | 日期来源与不超过 180 字符的直接支持原句 |
| `fetch_status` | ok / blocked / missing / error / not_requested；与分类分开 |
| `retry` | 窗口内失败文章的 attempts / next_at / last_status；耗尽时 exhausted 替代 next_at，非全文来源不建立 HTML 重试 |
| `analysis_meta` | 规则版本与输入指纹，跳过未变化分析；不存全文或每次执行时间 |

旧缓存原分类先保留，标记 `legacy_rule + provisional`，有新 RSS 或成功抓取后才补分析。403 只影响抓取状态，不自动把新品改成老产品，也不隐藏文章。

规则先检查标题事件，再看与主体/机型有关的正文句子。内部 provisional 标记继续记录来源较弱、内容较短或支持句不足等情况，但不再统一显示为黄色提示。页面始终按 product_stage 显示“即将发布 / 刚刚发布 / 现有产品 / 尚待确认”；已识别的阶段不会因 provisional=true 被统一遮盖。缺失或非法阶段按 unknown 展示，旧收藏不从原有新老分类反推发布阶段。规则不能保证识别所有机型、首次开售日期和跨句语义，需结合理由和短证据核实。

固定回归：Lenovo Yoga foldable tablet leaks… 与 Motorola Razr Flex: Leaks and rumours… 均须为 `new / upcoming / leak`。

## 页面与导出

V19 字号、可展开英文原题、16:10 缩略图、固定收藏按钮、热点汇总行收藏、手机筛选抽屉角标、24px 置顶按钮、版本及北京时间更新戳保留。不添加可移除筛选标签栏。

文章、热点、历史收藏底部的“判断依据”旁直接显示产品阶段标签；首页分两行汇总采集来源与四种产品阶段。底部将“文章采集来源”和“产品阶段与判断说明”分成两个独立、默认收起的面板。旧收藏快照没有分析字段时显示“旧规则 + 尚待确认”，新收藏同时保存分析快照，收藏键不变。

左侧新增“产品阶段”，含全部阶段、即将发布、刚刚发布、现有产品、尚待确认，与原有新老分类、搜索、文章时间、地区来源及产品分类作 AND 联动；热点和收藏视图也适用。支持独立清除、全部重置和手机筛选角标，旧收藏缺失阶段时归入尚待确认。阶段按钮的数量与现有左栏一样，统计当前文章窗口并随其他数据筛选变化；历史收藏仍可筛选，但不计入窗口数量。

“刚刚发布”从同一产品发布/首次开售的明确句子中识别日期：有年月日时显示 `刚刚发布 · 2026-12-23`；原文只写 December 21 时显示 `刚刚发布 · 12月21日`，展开依据注明“原文未注明年份”，不填推测的年份或绝对日期属性。首销另标“首销”。没有日期就只显示阶段，不加占位符。不会用文章发布日期替代，也不推导 today/yesterday、未来日期、促销/固件更新或其他型号日期。日期规则在 analysis_config.json 的 release_dates，调整后应更新其 rule_version。

支持 ISO 日期及英文月名的年月日/月日写法。泛称标题可结合正文导语中引入、后文重复出现的具体型号进行关联；明确型号标题仍严格匹配，排除竞争型号日期。月日精度会校验日历有效性；在文章日期之后的同年月日及跨年不明确的日期保守不取，不凭空补年。自动结果可在短证据核对。已有 Notebookcheck 正文的“刚刚发布”文章优先从已保存短句补日期，不足时在原有预算内补抓一次；分析完成后记录版本，避免每轮重复补抓。其他三站仍不请求文章 HTML。旧收藏保留日期精度，缺少日期时不从收藏/文章日期反推。

**导出全部 CSV** 不受当前页面、搜索、筛选或热点汇总影响，导出当前文章全集及未过期的历史收藏，按原键去重。原 12 列次序不变，追加 **产品阶段、事件类型、判断来源、判断依据、中文理由**，合计 17 列，UTF-8 BOM。

## V29 新品型号表

热点下方新增独立九列型号表，保留全部现有文章分类和功能。自动提取 / 去重 / 发现来源汇总与核验覆盖分离：`data/new_products.json` 构建只读，定时任务不会重写。V29.4 合入 45 条外部核验资料，支持 `release_region`、显式别名合并与非整机过滤；去重后展示 42 行，并保留传闻状态。独立“导出新品表 CSV”为 UTF-8 BOM，原九列后追加“发布地区”（共十列），原文章导出仍为十七列。维护字段、覆盖率口径与核验边界见 [新品型号表说明](docs/NEW_MODELS_TABLE.md) 和 [V29.4 合入记录](docs/V29_4_VERIFICATION_IMPORT.md)。按小版本规则由 V29.3 升为 V29.4。

## 验证

1688 插件导出的 JSON 可先运行 `python scripts/import_1688_export.py "导出文件.json"`，
再运行 `python scripts/build_1688_page.py`。导入按商品 ID 合并历史 CSV：新增商品加入，
重合商品刷新价格等字段，未出现在本次导出的历史商品保留；上新日期固定为绝对日期，
避免历史“今日/昨日”随着新快照漂移。`data/1688_meta.json` 的独立拉取时间取自导出文件，
而非构建时间；重复导入同一文件不再改写数据。GitHub Actions 负责构建和发布现有数据，
不会运行本机的 1688 浏览器插件。

```sh
pip install -r requirements.txt
python3 -m py_compile scripts/update_digest.py scripts/article_analysis.py scripts/release_dates.py scripts/new_products.py scripts/model_extraction.py scripts/versioning.py scripts/validate_build.py
python3 -m unittest discover -s tests -v
python3 scripts/update_digest.py --dry-run --output /tmp/digest-preview.html
python3 scripts/validate_build.py /tmp/digest-preview.html
```

`--dry-run` 完全离线，不写缓存或版本。验证脚本检查占位符、每篇收起的依据、证据长度、V19 控件，并对各段内联 JS 运行 `node --check`（需要 Node.js）。单元测试覆盖四站降级、禁止 HTML、两条泄露回归、证据上限、重试窗口、旧缓存/收藏兼容和重复更新零变化。

`Validate V2 Phase 1` PR 工作流在临时缓存中额外实抓预览（最多 12 次 Notebookcheck 正文请求、90 秒），不带翻译密钥、不推送、不部署；预览产物仅保留 3 天。抓取成功率取决于当次网络与站点限制。

前端交互可使用 `linkedom@0.18.15` 运行 `node tests/check_interactions.cjs /tmp/digest-preview.html`；PR 工作流会临时安装该测试依赖。它验证 DOM 行为，不等同真实浏览器的视觉验收。此次本地结果见 [V2 第一阶段验收记录](docs/V2_PHASE1_ACCEPTANCE.md)。

历史基底核对：V2 第一阶段从 `5a205a1` 创建时，模板已有用户列出的 V19 控件，但 `data/version.txt` 仍写 18，当时沿用实际计数。现从 V28 起采用上述主版本/小版本规则。
