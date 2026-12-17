# Google Ads 决策中台 · 本地启动文档（Windows / PowerShell）

> 目标：在你自己的机器上把「后端 API + ads 演示数据 + 前端页面」拉起来，最后能在浏览器里点开 5 个页面。
> 全部命令默认在仓库根目录 `d:\dataplatform` 下执行；标注 `[backend]` / `[frontend]` 的步骤请先 `cd` 到对应目录。

## 0. 前置条件

| 依赖 | 说明 |
|---|---|
| Docker Desktop | 用于 `docker-compose.db.yml` 里的 PostgreSQL（容器 `dataplatform-db-dev`，宿主机端口 **5433**） |
| uv | 后端包管理（`uv sync` / `uv run`） |
| Node 18+ | 前端 Vite（本机 `frontend/node_modules` 已装过；换机器再 `npm install`） |
| 150 MB 磁盘 | `mock_data/source` 的 JSONL（约 19 万行快照 + 19 万行日指标） |

`.env` 已存在 `backend/.env`，关键项：`DATABASE_URL=postgresql://postgres:...@localhost:5433/aiwxchat`。
> `.env` 被 `.gitignore` 忽略，不要提交。

## 1. 启动数据库（仓库根目录）

```powershell
docker compose -f docker-compose.db.yml up -d
docker ps --filter name=dataplatform-db-dev --format "{{.Names}}  {{.Status}}"
```

等到 `Status` 显示 `healthy`（首次启动大概 10–20 秒）。如果端口 5433 被占用，改 `docker-compose.db.yml` 的宿主机端口并把 `backend/.env` 的 `DATABASE_URL` 改一致。

## 2. 后端：装依赖 + 迁移 + 准备数据

> **关于虚拟环境：不用手动激活。** `uv sync` 会在 `backend/.venv` 建好项目环境，之后所有 `uv run ...` 命令都会自动用这个环境执行（等价于激活后运行；`demo_prep` 日志里子进程就是 `.venv\Scripts\python.exe`）。
> 只要在 `backend` 目录下执行 `uv run`（或 `uv run --project backend ...`）即可；`uv run` 每次还会自动同步依赖，所以不需要再单独 `uv sync`。
> 只有当你**不**用 `uv run`、想直接敲 `python` / `pytest` / `alembic` 时才需要激活：
> ```powershell
> .\.venv\Scripts\Activate.ps1        # PowerShell；若被策略拦，先执行 Set-ExecutionPolicy -Scope Process Bypass
> ```
> VS Code / PyCharm 里把解释器指到 `backend\.venv\Scripts\python.exe` 就行。

```powershell
cd backend
uv sync                                 # 首次/依赖变更后
uv run alembic upgrade head             # 建 ads schema 的 19 张表 + 新增分析会话/产品分析/会议记录 4 张表
uv run python scripts/ads/demo_prep.py --force-seed   # 约 90s，末尾自动生成分析会话与产品分析审核数据
# 只补生成「分析会话 + 产品分析审核」数据（不动其他表）：
uv run python scripts/ads/seed_analysis.py --seed 20261217
```

`demo_prep.py` 干了这些事（日志写到 `d:\dataplatform\mock_data\demo_prep.log`）：

1. `seed_mock_source.py`：3 账户 / 36 campaign / 144 ad_group / 288 ad / 864 keyword，180 天日指标与快照，~1,500 次操作
2. `load_mock.py --reset`：灌 `dim_*` / `fact_product_daily` / `context_fact`
3. `run_pipeline.py --stage all`：normalize → snapshot → oplog → evaluate → classify → review → agents → eval → curve

跑完应看到（校验用）：

```powershell
docker exec dataplatform-db-dev psql -U postgres -d aiwxchat -c "select count(*) from ads.operation_case;"       # 2819
docker exec dataplatform-db-dev psql -U postgres -d aiwxchat -c "select status, count(*) from ads.agent_proposal group by 1;"
```

## 3. 启动后端 API

```powershell
# 仍在 [backend]
uv run uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

看到 `Uvicorn running on http://0.0.0.0:8000` 后，在另一个终端验证：

```powershell
curl http://localhost:8000/api/ads/health
# {"status":"ok","domain":"ads"}

curl http://localhost:8000/api/ads/overview
# 含 total_cases / verdicts / review_status / proposals / latest_eval
```

Swagger 文档：http://localhost:8000/docs ，ads 相关在 `/api/ads/...` 分组下。

## 4. 启动前端

```powershell
cd ..\frontend
npm install        # 已装可跳过
npm run dev        # Vite dev server → http://localhost:3000
```

`frontend/vite.config.ts` 已配置开发代理：`/api` → `http://localhost:8000`，所以前端**不需要配 CORS 或 API base URL**。

## 5. 打开页面

1. 浏览器访问 http://localhost:3000
2. 首次没有登录态会弹登录页 —— 点「注册」建一个账号（用户名 + 密码，昵称可空），注册后登录
3. 登录后在左侧边栏里点各个入口（**原有页面全部保留**，仅三类做了调整：会话列表→广告分析对话、后台管理→审核中心、素材库→资料库且学生管理→产品管理）：

| 侧边栏名称 | 页面 | 直接 URL（刷新/深链可用） | 内容 |
|---|---|---|---|
| 广告分析对话 | 分析会话 | `http://localhost:3000/ads/analysis` | 48 条分析记录（36 条日常对话 + 12 条周会纪要），左列表 + 右对话详情，按类型/产品过滤 |
| 审核中心 | 产品分析审核 | `http://localhost:3000/ads/audit` | 30 条产品级广告分析，左列表（状态筛选）+ 右审核表单（正确性/价值/结论/理由/评语 + 提交），顶部 6 个统计卡片 |
| 审核中心 · 操作案例审核 | 案例审核 | `http://localhost:3000/ads/review` | 与上同一页第二个 Tab，沿用原「审核队列」的逻辑（列表内嵌） |
| 资料库 | 素材 + 会议记录 | `http://localhost:3000/materials` | 顶部新增「会议记录上传」（.txt/.md → `ads.meeting_record`），下方保留原素材库 |
| 产品管理 | 产品管理 | `http://localhost:3000/students` | 原「学生管理」页面，仅改了导航与标题名称 |
| 决策概览 | 概览 | `http://localhost:3000/ads` | 2819 案例、verdict/审核分布、label source、Top 根因、提案状态、最新评估，**「Agent 一致率 · 影子模式」卡片**（动作族一致率 / 严格口径 / 分歧中 Agent 事后正确的条数 / 7 条闸门逐条通过率 / 分歧样本） |
| 操作案例 | 案例 | `http://localhost:3000/ads/cases` | 可翻页/筛选的案例表，点一行展开详情（前后 7/14/28 天窗口对照 + 审核提交） |
| 审核队列 | 审核 | `http://localhost:3000/ads/review` | 按 priority 降序的待审队列，支持 通过 / 拒绝 / 修改根因，并提交**结构化理由**（reason_code + 支撑证据复选 + free_text；驳回/改正必填理由与自由文本，写入 `label_reason`） |
| Agent 评审 | Agent | `http://localhost:3000/ads/agent` | 三 Agent 提案 + 7 条闸门逐条明细（pass/fail + reason），支持反馈 accepted/rejected |
| 学习曲线 | 评估 | `http://localhost:3000/ads/eval` | golden set 6 轮 accuracy / precision / recall / f1 曲线 + 4 指标对比 + playbook 列表 |
| 知识提炼 / 自定义数据 / 导出数据 / 数据标注中心 / AI 问答 / AI 考核 / 全局搜索 | 原有页面 | `/extractor` `/custom` `/export` `/labeling` `/ai` `/quiz` `/search` | 与 ads 无关的旧模块，按你的要求先全部保留（后端也保留） |

> 建议演示顺序：广告分析对话（挑一条周会看真实数字）→ 审核中心（挑一条低置信分析做正确性/价值标注）→ 操作案例审核 Tab → 学习曲线。
> 新增后端接口：`GET /api/ads/analysis/sessions`、`GET /api/ads/analysis/sessions/{id}`、`GET /api/ads/product-analyses`、`GET /api/ads/product-analyses/summary`、`GET /api/ads/product-analyses/{id}`、`POST /api/ads/product-analyses/{id}/review`、`GET/POST/DELETE /api/ads/meeting-records`。

## 6. 可选：现场演示脚本 / 重新出数

```powershell
# [backend] 纯终端版 3 分钟演示（概览 → 待审 → 详情 → Agent+闸门 → 曲线）
uv run python scripts/ads/live_demo_run.py

# [backend] 只重跑某阶段（数据不动）
uv run python scripts/ads/run_pipeline.py --stage review
uv run python scripts/ads/run_pipeline.py --stage agents      # 重新过 7 条闸门（gates.yml + taxonomy risk）
uv run python scripts/ads/run_pipeline.py --stage curve

# [backend] 阶段 3：把待审队列过一遍（结构化理由 → label_reason；--limit N 限制条数，--mode simulate 只统计）
uv run python scripts/ads/review_batch.py --limit 0

# [backend] 阶段 5：把 reviewed cases 导出为微调数据集（JSONL，含 label + reason + 前后窗口指标）
uv run python scripts/ads/export_training.py --statuses approved,modified,rejected

# [backend] 阶段 4：影子模式报告（一致率 / 分歧样本 / 7 条闸门逐条通过率）
curl http://localhost:8000/api/ads/shadow/summary?sample_limit=20

# [backend] 重新 seed（同 seed=20261217 输出逐字节一致；会清空 ads 业务数据后重建）
uv run python scripts/ads/demo_prep.py --force-seed

# [backend] 只重生成「分析会话 + 产品分析审核」数据（30 条分析 / 48 条会话 / 397 条消息）
uv run python scripts/ads/seed_analysis.py --seed 20261217

# [backend] 分类阶段启用真实 LLM（消耗 DeepSeek 额度；默认纯规则离线）
uv run python scripts/ads/run_pipeline.py --stage classify --use-llm

# [backend] 单测
uv run pytest tests/test_ads_isolation.py tests/test_ads_llm.py -q

# [frontend] 类型检查 + 生产构建
npm run build
```

## 7. 常见问题

| 现象 | 处理 |
|---|---|
| 页面 500 / 空数据 | 先确认 `http://localhost:8000/api/ads/health` 通；若 `operation_case` 为 0，说明没跑第 2 步的 `demo_prep.py` |
| 后端启动时报 `pgvector extension skipped` | 正常，开发库没有 pgvector 扩展，会跳过，不影响 ads 表和功能 |
| `docker compose down -v` 清过库 | 按顺序重跑：`uv run alembic upgrade head` → `demo_prep.py --force-seed` |
| 审核中心空数据 | 确认跑完 `seed_analysis.py`（`demo_prep.py --force-seed` 末尾自动执行）；校验 `select count(*) from ads.product_analysis` = 30 |
| 登录后页面仍显示登录/注册 | 清浏览器 localStorage 的 `access_token` 后重新登录 |
| 端口 8000 / 3000 被占用 | `Get-NetTCPConnection -State Listen \| Where-Object LocalPort -in 3000,8000` 找到进程；或换端口（换后端端口记得同步改 `vite.config.ts` 的 proxy target） |
| 登录后接口 401 | 清一下浏览器 localStorage 的 `access_token` 重新登录 |
| 改了后端代码 uvicorn 疯狂 reload | 去掉 `--reload` |

## 8. 我这边发现、可能需要你确认/要改的点

1. **ads 侧边栏入口没有开关**：设计计划里写的是「只在 `VITE_ADS_ENABLED=1` 时出现路由」，目前实现是**始终显示** 5 个入口。如果不想让老用户看到，加一个 `import.meta.env.VITE_ADS_ENABLED === '1'` 条件包住 `PrimarySidebar` 的 5 个按钮和 `App.tsx` 里 5 个 `viewMode` 分支即可（另外后端 `ADS_ENABLED` 开关已经生效，设为 `false` 时 `/api/ads/*` 不挂载）。
2. **前端生产构建（`dist/`）没有 `/api` 代理**：`vite.config.ts` 的 `server.proxy` 只对 `npm run dev` 生效。`npm run build` 后的静态文件（或 `vite preview`）要自己反代 `/api` → `http://localhost:8000`；如果线上走 `docker-compose.yml` 的 nginx，请确认它的 `/api` 反代已覆盖 `/api/ads`（一般 `/api/` 前缀规则会带上）。已跑过 `tsc && vite build` 并通过。
3. **数据库端口不一致是预期的**：`backend/app/config.py` 里 `database_url` 默认写的是 `...@localhost:5432`，而 `backend/.env` 是 `localhost:5433`（对应 `docker-compose.db.yml` 的宿主机映射）。靠 `.env` 覆盖，别把 `.env` 弄丢了；容器内跑后端时要把 host 改成 `db` 或 `dataplatform-db-dev`。
4. **后端启动会顺带建一批老系统表**：`app/main.py` 的 lifespan 会执行 `Base.metadata.create_all`（legacy 表）+ 尝试 `CREATE EXTENSION vector`，在空的 `aiwxchat` 库里第一次启动会看到它们被建出来，报错都被 try 吞掉，不影响 ads。不想建老表的话需要给 lifespan 加条件（目前没加）。
5. **分类默认不走 LLM**：`.env` 里有 `DEEPSEEK_API_KEY`，但 `run_pipeline.py` 的 classify 阶段默认 `use_llm=False`（纯规则，离线可重复）；只有显式 `--use-llm` 才会逐条请求 LLM。演示时如果不想花额度，就别加 `--use-llm`。
6. **老测试基线**：`pytest tests/` 里有 27 个与 legacy 代码/SQLite JSONB 相关的既有失败，不是这次引入；ads 相关的 `test_ads_isolation.py`、`test_ads_llm.py` 5 条通过。
7. **golden set / 学习曲线是一次性快照**：6 轮 curve 在 `demo_prep.py` 跑完时就落库了，浏览器刷新不会重算；重跑 `demo_prep.py --force-seed` 会重建 case 并重建 golden set（这是有意设计的：case id 变了，旧 golden 就失效）。
8. **mock 数据里 `decline` 生命周期没有样本**：覆盖矩阵目前是 `launch / growth / mature × 7 个动作族` 全命中（21 格），decline 行是空的。真实数据接进来会自然补上；演示时如果有人问「为什么没有 decline」，这是原因。
