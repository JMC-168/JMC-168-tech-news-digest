# 科技资讯 HTML 汇总 — GitHub Actions 自动更新说明

本项目在 `main` 分支每 12 小时自动拉取最新文章、更新 `index.html`，并请求 GitHub Pages 从 `main` 根目录重新构建。计划时间为北京时间 08:17 与 20:17，实际启动可能受 GitHub 排队影响。

## 3 步快速部署

1. **上传代码包内容到仓库 `main` 分支**
   - 解压本压缩包，将其中的全部文件和目录推送到 `JMC-168/JMC-168-tech-news-digest` 的 `main` 分支：
     - `.github/workflows/update-digest.yml`
     - `scripts/update_digest.py`
     - `data/cache.json`、`data/version.txt`
     - `template.html`、`requirements.txt`、`README_AUTO_UPDATE.md`
   - **重要提示**：GitHub 网页端拖放上传有时会**忽略隐藏目录 `.github/`**。建议用 **GitHub Desktop / Git 命令行**推送，或在网页端点击 **Add file → Create new file** 手动新建 `.github/workflows/update-digest.yml` 并粘贴内容。

2. **免费采集与分析**
   - 定时工作流使用标准 Ubuntu 运行器和开源正文提取器，执行可追溯的规则初判。
   - 新增文章可保留英文标题，原有中文标题继续保留。本地脚本仍支持明确配置 `GEMINI_API_KEY` 时的可选翻译。

3. **手动测跑一次**
   - 进入仓库 **Actions** 标签页 → 左侧选择 **Update Tech News Digest** → 点击 **Run workflow**。
   - 工作流会提交数据与页面变化，并显式请求 GitHub Pages 重新构建。正文补处理有时间预算，剩余文章在后续轮次继续处理。

## 抓取策略说明
- **Notebookcheck**：优先抓取 RSS `News.152.100.html`（单次 500 条 / 约 7.66 天）。
- **PhoneArena**：优先抓取 RSS `/feed`（单次 50 条 / 约 3.78 天）+ `data/cache.json` 增量合并保留近 7 天。
- **Android Headlines**：优先复用 RSS `content:encoded` 的正文内容，缺失时使用摘要或标题初判。
- **Tech Advisor**：优先 `/feed` 发现链接，RSS 受阻时使用现有列表兜底，再按预算读取文章正文。
- **PhoneArena**：按实测采用 RSS 摘要初判，保留原文链接。
- **Notebookcheck 与 Tech Advisor**：逐条提取 HTML 正文，遇 403/429 暂停本轮该站进一步请求，保存有限重试状态。
- **判断依据**：文章、热点、收藏快照和 CSV 均保留依据来源、原句与中文理由。结果属于规则初判，正文提取状态与产品阶段分别记录，完整性与分类质量仍需抽检。
- **数据保留**：原始 HTML 和全文仅在内存中使用，缓存保存短证据、指纹及有限重试状态。旧缓存按批次补分析，旧收藏键继续使用。
- **预算**：默认每轮最多请求 100 篇 HTML，工作预算 360 秒。可通过 `--analysis-limit`、`--analysis-budget` 调整。
- **测试预览**：`Validate Article Evidence` 在 PR 中运行回归检查并生成隔离预览，诊断产物保留 3 天。
- **本地验证命令**：`python scripts/update_digest.py --dry-run`
