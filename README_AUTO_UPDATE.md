# 科技资讯 HTML 汇总 — GitHub Actions 自动更新说明

本代码包基于 **`V15`** 定稿模板制作，推送到 `JMC-168/JMC-168-tech-news-digest` 仓库的 `main` 分支后，即可每两天自动拉取最新文章、更新 `index.html` 并触发 Netlify 自动部署。

## 3 步快速部署

1. **上传代码包内容到仓库 `main` 分支**
   - 解压本压缩包，将其中的全部文件和目录推送到 `JMC-168/JMC-168-tech-news-digest` 的 `main` 分支：
     - `.github/workflows/update-digest.yml`
     - `scripts/update_digest.py`
     - `data/cache.json`、`data/version.txt`
     - `template.html`、`requirements.txt`、`README_AUTO_UPDATE.md`
   - **重要提示**：GitHub 网页端拖放上传有时会**忽略隐藏目录 `.github/`**。建议用 **GitHub Desktop / Git 命令行**推送，或在网页端点击 **Add file → Create new file** 手动新建 `.github/workflows/update-digest.yml` 并粘贴内容。

2. **（可选）配置自动翻译密钥**
   - 打开仓库 **Settings → Secrets and variables → Actions → New repository secret**。
   - 新增名为 **`GEMINI_API_KEY`** 的 Secret，即可在每次跑出新文章时自动调用 Gemini API 翻译中文标题。
   - **不配置也能正常运行**：缓存里已有的文章保留中文标题，新增文章自动使用英文标题 + 规则式 10 大类目与 4 步新老产品分类。

3. **手动测跑一次**
   - 进入仓库 **Actions** 标签页 → 左侧选择 **Update Tech News Digest** → 点击 **Run workflow**。
   - 等待约 1 分钟运行完成，若仓库根目录生成/更新了 `index.html`，Netlify 会自动重新部署上线。

## 抓取策略说明
- **Notebookcheck**：优先抓取 RSS `News.152.100.html`（单次 500 条 / 约 7.66 天）。
- **PhoneArena**：优先抓取 RSS `/feed`（单次 50 条 / 约 3.78 天）+ `data/cache.json` 增量合并保留近 7 天。
- **Android Headlines**：优先抓取 RSS `/feed`（单次 35 条 / 约 1.13 天，含全文与首图）+ `data/cache.json` 增量合并。
- **Tech Advisor**：使用 `/news/tablets` HTML 列表兜底；若遇云服务器机房 IP 被拦截（403/超时），脚本会打印警告并保留缓存数据，不会崩溃或清空历史内容。
- **本地验证命令**：`python scripts/update_digest.py --dry-run`

## 第一步：验证四站抓取能力

手动工作流 **Probe News Sources** 会使用 `data/source_probe_samples.json` 中四站各 5 条固定链接，分别测试原文 HTML 与 RSS 内容、摘要兜底，方便对比本地与 Actions 环境。结果输出到 Actions 执行摘要及保留 3 天的 `source-probe` 产物。结果中的正文候选需要抽检，HTTP 200 和长文本均需结合内容核验。

测试文件的拉取请求会自动运行 **Probe News Sources**，可先通过草稿 PR 验证 Actions 环境。将测试工作流合入默认分支后，也可在 Actions 页面选择它并点击 **Run workflow**。自动选样模式若可发现样本不足 5 条，报告会给出实际数量及缺口。

本地检查可执行 `pip install -r requirements-probe.txt`，再运行 `python -m unittest discover -s tests -p test_probe_sources.py` 和 `python scripts/probe_sources.py --samples-file data/source_probe_samples.json --output-dir <临时输出目录>`。省略 `--samples-file` 时会重新按事件类型选样，可用于更新样本清单。本地结果标注为 `local`，Actions 结果标注为 `github_actions`，应以 Actions 中的实测决定采集策略。
