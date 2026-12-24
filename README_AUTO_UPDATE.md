# 科技资讯自动更新：V2 第一阶段

四站 RSS 发现 → 按来源取正文/摘要 → 可配置规则分析与短证据 → 生成静态 HTML → GitHub Pages。
无需新增付费服务、模型或 API Key；不上 ONNX。既有中文标题与可选 Gemini 翻译函数保持不变，未设置原有密钥时新文章仍显示英文。

## 合并与首次上线

1. 准备上线时，在仓库 **Settings → Pages → Build and deployment → Source** 选择 **GitHub Actions**。现有站点仍是旧的分支发布方式；本 PR 不提前修改线上设置。
2. 合并经过复核的分支到 `main`，将触发更新与发布。
3. **Actions → Update Tech News Digest → Run workflow**（分支 `main`），检查 `update` 与 `deploy` 均成功。站点地址保持 https://jmc-168.github.io/JMC-168-tech-news-digest/ 。

工作流直接使用 `configure-pages@v5` → `upload-pages-artifact@v4` → `deploy-pages@v4`，发布只有 `index.html` 和 `.nojekyll` 的 `_site`。部署作业具有 `pages: write`、`id-token: write`，绑定 `github-pages` 环境；更新作业使用 `contents: write`。不依赖机器人推送触发另一个 Pages 构建。[GitHub 自定义工作流说明](https://docs.github.com/en/pages/getting-started-with-github-pages/using-custom-workflows-with-github-pages)

定时 `17 */12 * * *`，即北京时间 **08:17 / 20:17**，每天两次，也可手动运行。GitHub 调度可能延迟，无法保证绝不漏过来源的短 RSS 窗口。并发组覆盖取数、提交和部署，`cancel-in-progress: false`，防止本工作流互相覆盖。

常规自动更新只在文章、分析或实际重试状态变化时更新时间戳、递增小版本并提交；无变化重跑不生成时间戳提交。旧的 `--force-bump` 参数仅兼容命令，不会无变化递增版本。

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

## 产品发布汇总（独立视图）

左栏新增 **产品发布汇总**，原有文章类目、阶段、热点、收藏和全部文章 CSV 保持可用。表格只从当前文章窗口内“即将发布 / 刚刚发布”的报道提取型号，不设产品发布后的 30/60 天时限，也不新增“是否新品”的结论。时间筛选仍表示报道日期。

五列为：**产品型号、发布时间 / 预计月份、尺寸 / 屏幕、发现来源、核验来源**。同品牌同完整型号合并来源；Pro、Plus、Ultra、代数不同分别保留，容量和颜色不另建型号。完整型号无法识别的文章放在“待补型号的报道”，仍保留原文章类目。规则不能识别所有别名和型号；需要依据明确关系，在 `data/product_config.json` 的 `known_products` 添加别名，不自动把近似名字或不同地区型号视为同一产品。

时间只取型号相关的原文直接依据；已发布产品保留原文年月日或月日精度，没有时间则留空，不使用文章发布时间。未发布产品有月份时显示“预计2027年3月发布”等；仅给月日、季度或年初/年末时保留该精度，缺年份不补年。发布日期和首销分开，预计时间不因日历经过就自动变成已发布。多个来源信息不同则分别保留，不按平均值猜测。尺寸只识别屏幕英寸、明确机身三围和厚度，不将镜头焦距、耳机单元或芯片制程当成机身尺寸。

采集继续遵守四站策略：Notebookcheck 可在原有正文预算内为产品汇总补抓一次；其余三站只使用 RSS，不请求文章 HTML。正文不保存到仓库。`data/products.json` 只存滚动窗口内的型号观察、短证据、来源链接与核验重试状态；规则集中在 `data/product_config.json`。规则更新后递增其 `rule_version`，在预算内逐步重做观察。

核验器只跟随报道中的厂家域名链接和配置中明确指定的官方产品页，每次默认最多 4 页、40 秒，不能访问的站点不绕过限制。须在页面标题/H1 匹配完整型号，不能用主页、竞品页或不同代产品页核验；重定向仍须在该品牌允许的域名内。成功后 14 天再查，失败 24 小时再试。页面分项显示 **官方资料 / 报道信息**：官方只证实尺寸时，发布时间仍为报道信息；仅型号匹配不等于全部信息核实。未抓到可用官方信息时明确显示“尚无已核对的官方资料”。这不是联网搜索引擎或人工验真，未链接官方资料的型号可能长期缺少官方核验。

`--products-file` 指定独立产品缓存；自定义 `--cache-file` 时默认使用其同目录 `products.json`，避免预览污染正式缓存。`--verification-limit 0` 关闭当轮厂家页面请求。`--dry-run` 离线读取并渲染，不写三种数据文件。产品事实和实际核验重试变化计入提交判断；核验未到期、输入不变时不产生纯时间戳提交。既有中文翻译流程保持不变，全部功能无新增模型或付费 API。

此项是较大功能，预览使用 **V29**；后续小修按 V29.1、V29.2 递增。

## 验证

```sh
pip install -r requirements.txt
python3 -m py_compile scripts/update_digest.py scripts/article_analysis.py scripts/release_dates.py scripts/product_registry.py scripts/versioning.py scripts/validate_build.py
python3 -m unittest discover -s tests -v
python3 scripts/update_digest.py --dry-run --output /tmp/digest-preview.html
python3 scripts/validate_build.py /tmp/digest-preview.html
```

`--dry-run` 完全离线，不写缓存或版本。验证脚本检查占位符、每篇收起的依据、证据长度、V19 控件，并对各段内联 JS 运行 `node --check`（需要 Node.js）。单元测试覆盖四站降级、禁止 HTML、两条泄露回归、证据上限、重试窗口、旧缓存/收藏兼容和重复更新零变化。

`Validate V2 Phase 1` PR 工作流在临时缓存中额外实抓预览（最多 12 次 Notebookcheck 正文请求、90 秒），不带翻译密钥、不推送、不部署；预览产物仅保留 3 天。抓取成功率取决于当次网络与站点限制。

前端交互可使用 `linkedom@0.18.15` 运行 `node tests/check_interactions.cjs /tmp/digest-preview.html`；PR 工作流会临时安装该测试依赖。它验证 DOM 行为，不等同真实浏览器的视觉验收。此次本地结果见 [V2 第一阶段验收记录](docs/V2_PHASE1_ACCEPTANCE.md)。

历史基底核对：V2 第一阶段从 `5a205a1` 创建时，模板已有用户列出的 V19 控件，但 `data/version.txt` 仍写 18，当时沿用实际计数。现从 V28 起采用上述主版本/小版本规则。
