# Google Ads 投放决策中台（ads 域）

> 独立领域包：`backend/app/ads/`，数据库全部落在 PostgreSQL schema **`ads`**，与老业务表（public）物理隔离。
> 隔离守卫在 `backend/tests/test_ads_isolation.py`：ads 只允许依赖 `app.core / app.config / app.models.database / app.models.user / app.deps / app.services.auth`。

## 目录

```
app/ads/
  models/        AdsBase（MetaData(schema="ads")） + 19 张表
  domain/        YAML 本体：taxonomy（含 risk/exec_mode）/ lifecycle / causes / formulas / evaluation / gates + config.py
  services/
    loaders.py    JSONL 读取 & 批量写入
    snapshot.py   S2 快照加载 + 快照 diff → ods_change_event(snapshot_diff)
    oplog.py      S3 合并 api change_event → operation_case（带 mock truth）
    effect.py     S4 前后窗口(7/14/28) + 对照组 + reward + verdict
    rules.py      S5 规则引擎（症状 → 规则根因）
    classifier.py S5 打标：记忆 → LLM(core.llm) → 规则 兜底
    review.py     S6 审核路由（置信度分桶抽检）+ 人工审核回写 label_reason（驳回也回写纠正后的根因）
    agents.py     P5 三 Agent：诊断 / 动作 / 证据风控 → agent_proposal
    gates.py      P5 七条闸门（定义/阈值读 domain/gates.yml，执行边界读 taxonomy.yml 的 risk/exec_mode）
    learning.py   P6 理由库学习（签名记忆）
    evalkit.py    P6 golden set / 4 指标 / 6 轮学习曲线
    playbooks.py  playbook 库沉淀
    analysis_gen.py 分析会话 / 产品分析生成
    imports.py    P8 接口导入（授权脱敏存储 + 拉取操作记录 + 图表聚合）
    mock/         P1 数据工厂：master / lifecycle / timeseries / operator / auditor
  connectors/    P7 AdsConnector 协议 + MockFileConnector + GoogleAdsConnector 骨架
  routers/ads.py /api/ads/* API
core/llm.py      统一 LLM 客户端（JSON + 校验重试 + 文件缓存 + offline 回放）
migrations/      Alembic（只管理 ads schema）
scripts/ads/     seed_mock_source / load_mock / run_pipeline / demo_prep / live_demo_run / review_batch / export_training / seed_analysis / smoke_import
```

## 快速开始（在 `backend` 目录）

```powershell
# 1. 起开发库（宿主机 5433）
docker compose -f ..\docker-compose.db.yml up -d

# 2. 迁移（只建 ads schema）
uv run alembic upgrade head

# 3. 一键准备演示数据：seed → load_mock → pipeline(all)（含 6 轮学习曲线）
uv run python scripts/ads/demo_prep.py

# 4. 现场演示脚本（概览/待审/详情/Agent+闸门/曲线）
uv run python scripts/ads/live_demo_run.py
```

也可以分步执行：

```powershell
uv run python scripts/ads/seed_mock_source.py --seed 20261217 --days 180
uv run python scripts/ads/load_mock.py --reset
uv run python scripts/ads/run_pipeline.py --stage normalize,snapshot,oplog,evaluate,classify,review,agents,eval,curve
```

## 流水线阶段

| stage | 说明 |
|---|---|
| normalize | 绩效事实进 `fact_performance_daily`（维度表由 `load_mock` 载入） |
| snapshot | `snapshot_entity_daily` 全量日快照 + 快照 diff 识别操作（`ods_change_event` where `source='snapshot_diff'`） |
| oplog | 与 `api_change_event` 合并、去重，生成 `operation_case`（mock 数据带 truth_* 字段） |
| evaluate | 7/14/28 天前后窗口、同账户同层对照组、净利润增量 reward、verdict、成熟度 |
| classify | 症状规则 + 理由库记忆 + LLM / 规则兜底 → `primary_cause / intent_code / confidence` |
| review | 置信度 ≥0.85 抽检 5%，≥0.50 抽检 30%，<0.50 全量人工；计算 priority |
| agents | 三 Agent 输出 `agent_proposal` + 7 条闸门（默认影子模式 `shadow` / `blocked`） |
| eval | 构建 golden set（默认 60 条）+ 刷新 playbook 库 |
| curve | 6 轮闭环：纠错→写 label_reason→重跑打标→golden set 算 4 指标 |

## 核心表（schema `ads`）

`dim_account / dim_product / dim_target_setting / dim_operation_type / context_fact`
`snapshot_entity_daily / fact_performance_daily / fact_product_daily / ods_change_event`
`operation_case / label_reason / playbook`
`agent_proposal / eval_set / eval_case / eval_run / eval_result / label_cache / pipeline_run`
`analysis_session / analysis_message / product_analysis / meeting_record`
`import_connection / import_record`（接口导入：授权 + 拉取的操作记录）

## API（`/api/ads`）

- `GET  /api/ads/overview`（返回案例/verdict/审核/label_source 分布、golden set 最新评测，以及 `shadow` 块：一致率、闸门逐条通过率）
- `GET  /api/ads/meta`（分类词表：causes / intents / symptoms / evidence_metrics，前端渲染结构化理由下拉与复选）
- `GET  /api/ads/cases?page=&page_size=&review_status=&verdict=&cause=&customer_id=&entity_level=&q=`
- `GET  /api/ads/cases/{id}`
- `POST /api/ads/cases/{id}/review`（approved | rejected | modified，可带 reason_code / evidence / reason_text）
- `GET  /api/ads/review/queue`
- `GET  /api/ads/shadow/summary?sample_limit=`（影子模式：Agent 决策 vs 投手真实决策的一致率、分歧样本、7 条闸门通过率）
- `GET  /api/ads/import/accounts`（可绑定的本地账户，接口导入演示模式用）
- `GET/POST /api/ads/import/connections`、`DELETE /api/ads/import/connections/{id}`（商家后台授权，凭证脱敏存储）
- `POST /api/ads/import/connections/{id}/sync`（`{"mode":"demo","days":30}`；demo 从本地 `operation_case` 复制，live 需实现平台连接器，未接入返回 501）
- `GET  /api/ads/import/overview?connection_id=`（图表聚合：每日操作数 / 动作族 / 方向 / verdict / 账户分布）
- `GET  /api/ads/import/records?connection_id=&family=&page=`（拉取到的操作记录分页）
- `GET  /api/ads/playbooks`、`POST /api/ads/playbooks/refresh`
- `GET  /api/ads/agent/proposals`、`POST /api/ads/agent/proposals/{id}/feedback`
- `GET  /api/ads/eval/curves`

## 阶段说明（当前已落地）

- 阶段 1（mock 全链路）：`seed_mock_source.py → load_mock.py → run_pipeline.py --stage all`，DB 当前落库 2819 条案例，Agent 提案影子/拦截已跑完，6 轮学习曲线已入库。
- 阶段 3：`domain/causes.yml` 已完备三层（症状/根因/意图）+ 支撑证据词表；审核界面提交结构化理由（reason_code + evidence 复选 + free_text）；审核队列已过一遍（approved 383 / rejected 602），理由全部写入 `label_reason`。
- 阶段 4：概览页「Agent 一致率」卡片（动作族口径 83.4%，严格口径 42.9%，分歧中投手事后为 negative 的占 27%）+ 7 条闸门逐条通过率；`/api/ads/shadow/summary` 接口已就绪，Agent 页面逐条展示 flash/fail 及 exec_mode（block/shadow）。
- 阶段 5：6 轮学习曲线真跑（由模拟投手 + 模拟审核员真实纠错驱动）；`scripts/ads/export_training.py` 可把 reviewed cases（含结构化理由）导出为 JSONL 微调数据集。
- 阶段 6：`domain/taxonomy.yml` 补全每操作的 risk / exec_mode / reversible；`domain/gates.yml` 把 7 条闸门阈值配置化；`gates.py` 全读 YAML。执行边界：高风险（加/降预算、定向调整、删除类）`exec_mode=block`，暂停类 `shadow`/低风险可逆 `auto`（当前演示环境未开自动下发）；于是「加预算类被 block、暂停类进 shadow」已确认。

## 离线回放 / LLM

- 所有 LLM 调用统一走 `app/core/llm.py`（temperature=0、JSON 校验、失败重试一次）。
- 缓存文件：`mock_data/cache/llm/<sha1>.json`；`ADS_OFFLINE=true` 时只读缓存，未命中抛 `OfflineCacheMiss`。
- 未配置 `DEEPSEEK_API_KEY` / `OPENAI_API_KEY` 时 classifier 自动降级为规则打标；学习闭环用「理由库签名记忆」驱动，离线也可复现 6 轮曲线。

## Connector 协议（真实接入）

`app/ads/connectors/base.py` 定义 `AdsConnector`：`fetch_accounts / fetch_entities / fetch_entity_states / fetch_performance / fetch_change_events / fetch_context_facts`。
`MockFileConnector` 读 `mock_data/source`；`GoogleAdsConnector` 是 Google Ads API 骨架（GAQL 注释已写好，待接凭证）。
