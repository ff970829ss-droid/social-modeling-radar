# 社会人员数据建模比赛雷达（Social Modeling Radar）

面向国内社会人员、在职开发者与数学建模爱好者的中文数据建模竞赛聚合网页 + GitHub Actions 自动更新工程。

## 目录结构

```text
social-modeling-radar/
├── index.html                              # 零外部依赖单文件前端（手机/桌面自适应，支持离线与在线加载）
├── data/
│   ├── seed_competitions.json              # 已核实的种子赛事 + 仅限在校生避坑清单（人工维护优先级最高）
│   └── competitions.json                   # 脚本自动合并生成的最终数据文件
├── config/
│   └── sources.json                        # 各竞赛平台公开接口配置 + 社会人员资格关键词规则
├── scripts/
│   └── fetch_competitions.py               # 自动抓取、资格过滤、去重合并与降级容错脚本
├── .github/workflows/
│   └── update_competitions.yml             # 每天北京时间 07:17 自动运行并提交更新
└── requirements.txt
```

## 快速部署（任选一种免费托管方式）

### 方式一：GitHub Pages（最省心）
1. 在 GitHub 新建一个仓库（例如 `social-modeling-radar`），将本目录全部文件推送上去。
2. 进入仓库 **Settings → Pages**，将 Source 设为 **Deploy from a branch**，分支选 `main`、目录选 `/ (root)`，保存即可获得永久访问链接。
3. 进入 **Settings → Actions → General**，确保 Workflow permissions 勾选了 **Read and write permissions**，这样定时任务才能自动提交更新后的 `data/competitions.json`。

### 方式二：Vercel / Netlify
1. 直接在 Vercel 或 Netlify 导入该 GitHub 仓库（纯静态项目，无需构建命令，发布目录填 `.`）。
2. 每次 GitHub Actions 自动提交新数据后，Vercel/Netlify 会自动重新部署。

## 如何接入各平台实时 JSON 接口

为避免硬编码随时可能改版的未公开接口，脚本采用**配置驱动 + 失败降级**设计：

1. 在浏览器打开目标平台竞赛列表页（例如天池、DataFountain、和鲸、讯飞、AI Studio），按 `F12` → **Network** → **Fetch/XHR**，刷新页面找到返回赛事列表 JSON 的请求 URL。
2. 将该 URL 填入 `config/sources.json` 对应平台的 `api_url` 字段中。
3. 本地运行 `python scripts/fetch_competitions.py` 测试抓取效果；提交到 GitHub 后，Actions 会每天北京时间 `07:17` 自动抓取、过滤仅限在校生的赛事、与 `data/seed_competitions.json` 去重合并并更新网页。
4. 若某平台临时反爬或接口变动，脚本会自动保留上一次成功抓取的缓存，绝不清空页面数据。
