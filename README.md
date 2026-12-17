# AI ADs · 广告投放决策中台

面向**广告投手**的 AI 决策系统：把广告账户里发生过的每一笔操作（加预算、调出价、换素材、暂停……）还原成结构化案例，自动判断根因与效果，人工审核纠错后沉淀为可复用经验，并在**影子模式**下验证 AI 的判断是否可靠——最终让 AI 在受控闸门内接管一部分操作。

> 一句话：**不是"让 AI 写广告文案"，而是"让 AI 学会一个投手的判断"，并且用可审计的方式证明它学会了。**

---

## 核心能力

- **每日全量快照 + diff**：不依赖广告平台变更日志（Editor 等客户端改动会漏），自己做每日快照 diff 识别操作，快照同时是训练集的 `state`，永久保留
- **效果评估**：变更前/后 7 / 14 / 28 天窗口指标 + 同账户同层对照组，算出净利润增量 `reward` 与 `verdict`（positive / neutral / negative）
- **可解释打标**：症状规则 → 理由库签名记忆 → LLM（DeepSeek / OpenAI，可降级为纯规则）三级兜底，产出根因 / 意图 / 置信度
- **结构化人工审核**：审核时提交「理由代码 + 支撑证据复选 + 自由文本」，写回 `label_reason` 并进入记忆库，下一轮打标自动变准
- **三 Agent + 七条闸门**：诊断 Agent / 动作 Agent / 证据风控 Agent 出提案，7 条闸门逐条裁决 `auto / shadow / blocked`
- **影子模式**：Agent 只出建议不执行，与投手真实操作对比一致率；分歧时用事后效果做裁判（"Agent 说对了"占比）
- **学习曲线**：golden set（默认 60 条冻结评测集）上 6 轮闭环，accuracy / precision / recall / f1 逐轮上升
- **接口导入**：站内填写商家后台授权（亚马逊广告 API / Google Ads API），拉取操作记录并以图表展示

---

## 页面导航

前端左侧导航（从上到下）：

| # | 页面 | 路由 | 作用 |
|---|---|---|---|
| 1 | 广告分析对话 | `/ads/analysis` | SKU 级分析会话（引用操作案例与数据事实） |
| 2 | 接口导入 | `/ads/import` | 填授权 → 拉取操作记录 → 图表（每日操作数 / 动作族 / 方向 / verdict / 账户分布） |
| 3 | 审核中心 | `/ads/audit` | 产品分析审核（规则生成的 SKU 分析）+ 操作案例审核 |
| 4 | 决策概览 | `/ads` | 案例/verdict/审核/标签来源分布、Top 根因、最新评测、**Agent 一致率 · 影子模式卡片 + 7 条闸门通过率** |
| 5 | 操作案例 | `/ads/cases` | 2819 条操作台账，单条钻取：变更前后指标、对照组、reward、根因、意图、置信度 |
| 6 | 审核队列 | `/ads/review` | 按优先级排队的人工待审，提交结构化理由（通过 / 部分通过 / 驳回） |
| 7 | Agent 评审 | `/ads/agent` | 每条提案的闸门 PASS/FAIL 明细与 `exec_mode`（shadow / blocked）徽章、人工反馈 |
| 8 | 学习曲线 | `/ads/eval` | 6 轮 accuracy / precision / recall / f1 曲线 |

> `/chat`、`/search`、`/ai`、`/export`、`/admin`、`/custom`、`/extractor`、`/materials`、`/students`、`/quiz` 仍可通过直链访问（老模块代码保留），但不在导航中。

---

## 数据流

```
mock_data/source/*.jsonl  ←（真实接入时替换为 Google Ads / Amazon Ads API 拉取）
   │
   ├─ normalize  绩效事实 → fact_performance_daily
   ├─ snapshot   每日全量快照 → snapshot_entity_daily；与 T-1 diff → ods_change_event(source=snapshot_diff)
   ├─ oplog      合并 api change_event、去重 → operation_case
   ├─ evaluate   前后 7/14/28 天窗口 + 对照组 → reward / verdict / 成熟度
   ├─ classify   症状规则 + 理由库记忆 + LLM → primary_cause / intent_code / confidence
   ├─ review     置信度分桶抽检（≥0.85 抽 5%、≥0.5 抽 30%、<0.5 全量）→ 待审队列
   ├─ agents     三 Agent 提案 + 7 条闸门 → auto / shadow / blocked
   ├─ eval       golden set（60 条）+ playbook 库刷新
   └─ curve      6 轮：人工纠错 → 写 label_reason → 重跑打标 → golden set 算 4 指标
```

**审核之后数据去哪了**

| 审核对象 | 落库 | 后续消费 |
|---|---|---|
| 操作案例 | `operation_case.review_status` + `ads.label_reason`（reason_code / evidence / free_text） | ① classifier 记忆（下一轮打标纠错）② `gates` 的 `review_cleared` 闸门 ③ 审核优先级 ④ 训练集导出 |
| 产品分析 | `product_analysis.review_status / correctness / value_rating / ...` | 仅用于审核中心汇总指标（正确率 / 有价值率 / 平均置信度） |

**导出微调数据集**

```powershell
cd backend
uv run python scripts/ads/export_training.py --out ../mock_data/training/exported/reviewed_cases.jsonl
```

导出 `approved / modified / auto_approved` 的案例，含审核后的根因意图、最新结构化理由、前后窗口指标与 verdict / reward，可直接用作 SFT / DPO / 回归评测数据。

---

## 快速开始

### 环境要求

Python 3.11+（用 [uv](https://docs.astral.sh/uv/) 管理）、Node 18+、Docker。

### 1. 启动开发数据库（宿主机端口 5433）

```powershell
docker compose -f docker-compose.db.yml up -d
```

### 2. 后端

```powershell
cd backend
uv sync
Copy-Item env.example .env   # 编辑 DATABASE_URL 与（可选）LLM Key（已存在 .env 则跳过）

uv run alembic upgrade head  # 只建/迁移 ads schema
uv run uvicorn app.main:app --host 0.0.0.0 --port 8000
```

API 文档：http://localhost:8000/docs

### 3. 前端

```powershell
cd frontend
npm install
npm run dev                  # http://localhost:3000
```

打开 http://localhost:3000 会自动落到 **决策概览**，首屏需要登录（库内已有账号，或点「创建账号」注册）。

### 4. 一键准备演示数据（可选）

```powershell
cd backend
uv run python scripts/ads/demo_prep.py     # seed → load_mock → pipeline(all) → seed_analysis
uv run python scripts/ads/live_demo_run.py # 命令行核对：概览 / 待审 / 详情 / Agent+闸门 / 曲线
```

也可以分步跑：

```powershell
uv run python scripts/ads/seed_mock_source.py --seed 20261217 --days 180
uv run python scripts/ads/load_mock.py --reset
uv run python scripts/ads/run_pipeline.py --stage normalize,snapshot,oplog,evaluate,classify,review,agents,eval,curve
```

### 5. 接口导入（演示模式）

前端「接口导入」页填写平台授权（凭据脱敏存储，不保存明文）→ 绑定一个本地账户 → 点击「保存授权并拉取」。

命令行冒烟：

```powershell
uv run python scripts/ads/smoke_import.py
```

---

## 目录结构（核心部分）

```
backend/
  app/ads/                       独立 ads 领域包（详见 app/ads/README.md）
    models/                      25 张业务表：维度 / 快照 / 事实 / 案例 / Agent / 分析 / 接口导入
    domain/                      YAML 本体：taxonomy(risk/exec_mode) / causes / gates / formulas / evaluation / lifecycle
    services/                    snapshot / oplog / effect / rules / classifier / review / agents / gates
                                 / learning / evalkit / playbooks / analysis_gen / imports
    connectors/                  AdsConnector 协议 + MockFileConnector + GoogleAdsConnector 骨架
    routers/ads.py               /api/ads/* API
  app/core/llm.py                统一 LLM 客户端（JSON 校验 + 重试 + 文件缓存 + 离线回放）
  migrations/                    Alembic（仅管理 ads schema）
  scripts/ads/                   seed_mock_source / load_mock / run_pipeline / demo_prep / live_demo_run
                                 / review_batch / export_training / seed_analysis / smoke_import
  tests/test_ads_isolation.py    ads 域依赖隔离守卫
frontend/src/
  App.tsx                        路由 + 布局（首页自动跳 /ads）
  appRoutes.ts                   视图 ↔ 路径映射
  adsApi.ts                      ads API 封装
  components/
    PrimarySidebar.tsx           左侧导航（仅 ads 入口）
    AdsViews.tsx                 决策概览 / 操作案例 / 审核队列 / Agent 评审 / 学习曲线
    AdsImportView.tsx            接口导入（授权表单 + 连接卡片 + 图表 + 记录表）
    AdsAnalysisView.tsx          广告分析对话
    AuditCenterView.tsx          审核中心（产品分析审核 + 操作案例审核）
mock_data/
  source/                        演示数据源（真实接入时由 API 拉取生成）
  cache/llm/                     LLM 缓存（离线回放）
  backups/                       数据备份（如老会话表备份）
docker-compose.db.yml            仅数据库（本地开发，5433）
docker-compose.yml               全栈（数据库 + 后端 + 前端）
```

---

## 数据库（schema `ads`）

| 分组 | 表 |
|---|---|
| 维度 | `dim_account` `dim_product` `dim_target_setting` `dim_operation_type` `context_fact` |
| 快照/事实 | `snapshot_entity_daily` `fact_performance_daily` `fact_product_daily` `ods_change_event` |
| 案例 | `operation_case` `label_reason` `playbook` |
| Agent/评测 | `agent_proposal` `eval_set` `eval_case` `eval_run` `eval_result` `label_cache` `pipeline_run` |
| 分析 | `analysis_session` `analysis_message` `product_analysis` `meeting_record` |
| 接口导入 | `import_connection` `import_record` |

当前演示库规模：**2819 条操作案例**（approved 384 / rejected 602 / auto_approved 1833）、**2819 条 Agent 提案**（shadow 742 / blocked 2077）、30 条产品分析、48 条分析会话、6 轮评测、119 条接口导入记录。

迁移只影响 `ads` schema（`migrations/env.py` 通过 `include_name` 白名单隔离），不影响老表。

---

## API 一览（`/api/ads`）

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/overview` | 案例/verdict/审核/标签分布、golden set 最新评测、`shadow` 块（一致率 + 闸门通过率） |
| GET | `/meta` | 分类词表（causes / intents / symptoms / evidence_metrics） |
| GET | `/cases`、`/cases/{id}` | 案例列表（多维筛选）/ 单条详情 |
| POST | `/cases/{id}/review` | 人工审核（approved / rejected / modified + 结构化理由） |
| GET | `/review/queue` | 待审队列（按优先级） |
| GET | `/shadow/summary` | 影子模式报告：一致率、严格一致率、分歧样本、闸门逐条通过率 |
| GET | `/agent/proposals`、POST `/agent/proposals/{id}/feedback` | Agent 提案 + 人工反馈 |
| GET | `/eval/curves`、`/playbooks`、POST `/playbooks/refresh` | 学习曲线 / 套路库 |
| GET | `/analysis/sessions`、`/product-analyses...` | 广告分析对话 / 产品分析审核 |
| GET | `/import/accounts` | 可绑定的本地账户 |
| GET/POST | `/import/connections`、DELETE `/import/connections/{id}` | 接口授权（凭证脱敏存储） |
| POST | `/import/connections/{id}/sync` | 拉取操作记录（`{"mode":"demo","days":30}`；`live` 未接连接器返回 501） |
| GET | `/import/overview`、`/import/records` | 图表聚合 / 记录分页 |

---

## 关键配置（`.env`）

```bash
# 数据库（本地开发走 docker-compose.db.yml 的宿主机端口 5433）
DATABASE_URL=postgresql://postgres:<密码>@localhost:5433/aiwxchat

# ─── ads 域 ───
ADS_ENABLED=true
ADS_SCHEMA=ads
ADS_DATA_MATURITY_DAYS=14          # 效果观察窗口，<14 天不成熟
ADS_REVIEW_AUTO_CONFIDENCE=0.85    # ≥ 此置信度抽检 5%
ADS_REVIEW_MID_CONFIDENCE=0.50     # ≥ 此置信度抽检 30%，低于则全量人工
ADS_LLM_PROFILE=deepseek           # deepseek | openai
ADS_LLM_MODEL=                     # 空则用 profile 默认模型
ADS_OFFLINE=false                  # true: 只读 LLM 缓存，未命中即失败（离线复现）

# ─── LLM（不配则自动降级为规则打标，学习曲线仍可复现） ───
DEEPSEEK_API_KEY=
OPENAI_API_KEY=
```

**自动执行总开关**在 `backend/app/ads/domain/gates.yml`：`auto_execute.enabled: false`（演示环境不下发真实操作）。即使打开，仍有 `max_per_day: 5`、同实体冷却 14 天、预算改动 ≤30%、出价改动 ≤20%、结构删除类永久 `block`。

---

## 服务端口

| 服务 | 端口 |
|---|---|
| 前端（开发） | 3000 |
| 前端（Docker/Nginx） | 80 |
| 后端 API | 8000 |
| PostgreSQL（开发库） | 5433 |
| API 文档 | 8000/docs |

---

## FAQ

**Q：`/ads` 页面数据是假的吗？**
操作流水、指标、会话都是 mock 数据工厂（`services/mock/`）按真实广告账户结构生成的，但**链路是真的**：快照 diff → 案例 → 效果评估 → 打标 → 审核 → 记忆 → 重跑 → 学习曲线全部真实执行并落库。接真实 API 后只替换数据源，流水线不变。

**Q：影子模式和自动执行的区别？**
`shadow` = 只出建议不下发，与投手真实操作对比一致率；`auto` = 闸门全过且策略允许才真下发；`blocked` = 闸门未过或高风险动作，进人工审批。见 `services/gates.py`。

**Q：Agent 现在用 LLM 吗？**
否。`agents.py` 是「根因 → 动作」确定性映射 + 置信度校准 + 7 条闸门兜底；LLM 只用在打标阶段（`classifier.py`，未配 Key 时降级为规则）。这样保证可解释、可审计，也便于离线复现。

**Q：怎么接真实 Google Ads / Amazon Ads？**
实现 `connectors/google_ads.py` 里的 7 个 `fetch_*` 方法（契约见 `connectors/base.py`），把每日全量状态落成与 `mock_data/source/*.jsonl` 同构的数据（或直接写 `snapshot_entity_daily`），然后跑 `run_pipeline.py`，前端与闸门逻辑无需改动。

**Q：可以只用规则、不配任何 LLM Key 吗？**
可以。打标降级为规则，学习闭环由「理由库签名记忆」驱动，6 轮曲线离线可复现；`ADS_OFFLINE=true` 时强制只读缓存。

---

## 延伸阅读

- `backend/app/ads/README.md` — ads 域详解：流水线阶段、表结构、脚本、隔离规则
- `docs/ads-local-startup.md` — 本地启动与演示步骤
- `docs/ads-demo-checklist.md` — 演示清单
- `docs/superpowers/specs/2026-12-17-google-ads-decision-platform-design.md` — 设计文档（快照策略、7 条闸门、影子模式、LLM 边界）
- `AGENTS.md` — 开发约定

## 许可证

MIT License
