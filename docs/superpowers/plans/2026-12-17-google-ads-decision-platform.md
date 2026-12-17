# Google Ads 投放决策中台 执行方案

> 日期：2026-12-17
> 关联设计：`docs/superpowers/specs/2026-12-17-google-ads-decision-platform-design.md`
> 状态：可开工

**Goal:** 在不改动现有 AiWxChat 代码的前提下，用 180 天 mock 数据跑通「快照 → 操作识别 → 效果评估 → 粗打标 → 人工复检 → 三 Agent 影子对比 → 学习曲线」整条链路，并预留 Google Ads 真实接入的 Connector 接口。

**Architecture:** 同仓双域。`backend/app/ads/` 是独立领域包：独立的 SQLAlchemy Base、独立的 PostgreSQL schema `ads`、自己的流水线脚本与表。复用老系统只靠 import（`get_db` / `get_settings` / `get_current_user`），**不做物理搬迁**。前端新增 `frontend/src/ads/`，老页面一行不动，只加一个受开关控制的导航入口。数据源走 `SourceConnector` 协议：演示用 `MockFileConnector`，落地换 `GoogleAdsConnector` 时下游全部不改。

**Tech Stack:** FastAPI · SQLAlchemy 2 · PostgreSQL 17 (pgvector) · Alembic（新增）· pydantic v2 · React 18 + TypeScript + Vite · uv / pytest · node `--experimental-strip-types` test runner

---

## 0. 总览

| 阶段 | 内容 | 交付物 | 估算(人天) | 通过信号 |
|---|---|---|---|---|
| P0 | 基座 | `ads` schema + `AdsBase` + `core/llm.py` + 隔离守卫测试 | 0.5 | 新老同库共存，老测试全绿 |
| P1 | Mock 工厂 | 3 账户 / 50 SKU / 180 天 / ~1500 操作，带 ground truth | 2.5 | 固定 seed 可复现；覆盖矩阵无空格 |
| P2 | 归一化 + 快照 + 操作识别 | S1 / S2 | 2.0 | 快照 diff 出的操作 vs truth 100% 一致 |
| P3 | 效果评估 | S3（before/after/对照组/reward/verdict） | 1.5 | reward 方向与 truth 一致率 ≥90% |
| P4 | 粗打标 + 审核 | S4 / S5 + 审核接口 + 审核页 | 2.5 | 规则 baseline 可用；无 LLM Key 不崩 |
| P5 | Agent + 执行闸门 | 三 Agent、`/context` `/propose` `/feedback`、影子模式 | 1.5 | 7 条闸门逐条生效；影子一致率报告 |
| P6 | 主动学习闭环 | golden set、4 指标、6 轮学习曲线 | 1.5 | 曲线由真实跑批产生，非手工构造 |
| P7 | 真实接入预留 | `connectors/google_ads.py` 骨架 + 契约测试 | 0.5 | 换 Connector 不改流水线 |
| P8 | 演示准备 | `demo_prep.py` + `live_demo_run.py` + 检查清单 | 1.0 | 断网也能跑；现场 20 条实跑成功 |
| | **合计** | | **13.5** | 1 人全职 |

**依赖关系**

```
P0 ──▶ P1 ──▶ P2 ──▶ P3 ──▶ P4 ──▶ P5
                      │           └────▶ P6 ──▶ P8
                      └──────────────────────────▶ P7（可与 P4 起并行）
```

**开工前拍板的 5 件事**（与设计文档的收敛）

1. `backend/app/core/` **只新增 `llm.py`**；`database` / `config` / `auth` 直接 import 老文件里的现有函数，不搬迁——零风险，老代码零改动。
2. Alembic **只管 `ads` schema**（`version_table_schema='ads'`），老表继续走现有 `schema_sync.py`，互不干涉。
3. 所有流水线阶段接受 `--as-of YYYY-MM-DD`：`data_maturity_days = as_of − stat_date`；只有 `data_maturity_days ≥ 14` 的行才计算 reward、才允许进入训练集导出。
4. 日期/时间：一律 UTC 存储，`stat_date` 按账户时区切日（mock 中账户时区由 master 数据给出）。
5. 后端脚本放 `backend/scripts/ads/`（沿用仓库 `backend/scripts/` 的现有位置），`mock_data/` 放仓库根并加入 `.gitignore`。

---

## 目录与文件地图

```
backend/app/
├── core/
│   └── llm.py                          # 唯一新增的通用层：统一 LLM 客户端（JSON schema + 缓存 + offline）
├── ads/
│   ├── __init__.py
│   ├── models/
│   │   ├── base.py                     # AdsBase + MetaData(schema="ads")
│   │   ├── ods.py                      # ods_account/campaign/ad_group/ad/keyword、ods_change_event
│   │   ├── snapshot.py                 # snapshot_entity_daily、fact_performance_daily
│   │   ├── dim.py                      # dim_product、dim_target_setting、dim_operation_type、context_fact
│   │   ├── case.py                     # operation_case、label_reason、playbook
│   │   └── agent.py                    # agent_proposal、eval_set/eval_case/eval_run/eval_result、label_cache、pipeline_run
│   ├── domain/
│   │   ├── config.py                   # YAML loader（带 lru_cache）
│   │   ├── taxonomy.yml                # 动作族 × 方向 × 层级 → operation_type_code
│   │   ├── lifecycle.yml               # 4 阶段判定口径（订单阈值 10 等）
│   │   ├── causes.yml                  # 症状/诊断/意图 + 阈值
│   │   ├── formulas.yml                # 目标公式（本期占位，human/manual 生效）
│   │   └── prompts/{diagnose.md,intent.md,decide.md,audit.md}
│   ├── connectors/
│   │   ├── base.py                     # SourceConnector Protocol + RawRecord
│   │   ├── mock_file.py                # MockFileConnector
│   │   └── google_ads.py               # 骨架：8 条 GAQL + OAuth 说明（P7）
│   ├── services/
│   │   ├── mock/{master.py,lifecycle.py,timeseries.py,operator.py,auditor.py}
│   │   ├── ingest.py                   # S1 normalize
│   │   ├── snapshot.py                 # S2 快照 + diff
│   │   ├── oplog.py                    # 操作识别 + 生命周期 + 学习期
│   │   ├── evaluate.py                 # S3 窗口/对照组/reward/verdict
│   │   ├── classify.py                 # S4 症状规则 + LLM 诊断/意图 + 置信度
│   │   └── review.py                   # S5 路由/优先级/审核动作/label_reason/context_fact
│   ├── agent/
│   │   ├── diagnose.py  decide.py  audit.py
│   │   └── gate.py                     # 7 条闸门
│   └── routers/
│       └── ads.py                      # /api/ads/*（overview / cases / review / context / propose / feedback / eval）
├── migrations/                         # Alembic（ads schema）
├── tests/                              # test_ads_*.py（全部走 sqlite in-memory 或 PG test schema）
└── scripts/ads/
    ├── seed_mock_source.py
    ├── load_mock.py
    ├── run_pipeline.py
    ├── eval_label.py
    ├── shadow_run.py
    └── demo_prep.py / live_demo_run.py

frontend/src/ads/
├── routes.ts
├── api.ts
├── AdsLedger.tsx          # 屏 1 台账
├── AdsCaseDetail.tsx      # 屏 2 案例钻取
├── AdsShadowCompare.tsx   # 屏 3 影子对比
├── AdsLearningCurve.tsx   # 屏 4 学习曲线
└── AdsReviewCenter.tsx    # 审核中心

mock_data/                 # 生成物，.gitignore
├── source/*.jsonl
└── cache/                 # label_cache 落盘（offline 用）
```

---

## P0 基座（0.5 天）

### Task 0.1 目录骨架 + `AdsBase` + 隔离守卫

**Files:**
- Create: `backend/app/ads/__init__.py`、`backend/app/ads/models/base.py`
- Create: `backend/tests/test_ads_isolation.py`

- [ ] **Step 1: 建 `AdsBase`**

```python
# backend/app/ads/models/base.py
from sqlalchemy import MetaData
from sqlalchemy.orm import DeclarativeBase

ADS_SCHEMA = "ads"

class AdsBase(DeclarativeBase):
    metadata = MetaData(schema=ADS_SCHEMA)
```

- [ ] **Step 2: 写隔离守卫测试（AST 扫 import）**

规则：`backend/app/ads/**/*.py` 只能 import 这些老模块——`app.config`、`app.models.database`、`app.models.user`、`app.deps`、`app.services.auth`，以及 `app.ads.*` / `app.core.*`；出现其它 `app.services.*`、`app.models.chat` 等即失败。

```python
def test_ads_does_not_import_legacy_domain():
    # ast.parse 每个文件，检查 Import/ImportFrom 的顶层模块名
    illegal = [m for m in imports if m.startswith("app.") and m not in ALLOWED]
    assert not illegal, f"ads 包不允许依赖老领域模块: {illegal}"
```

- [ ] **Step 3: 跑测试**

```powershell
cd backend
uv run pytest tests/test_ads_isolation.py -q
```

Expected: PASS。

### Task 0.2 Alembic 接管 `ads` schema

**Files:**
- Create: `backend/alembic.ini`、`backend/migrations/env.py`、`backend/migrations/versions/0001_ads_init.py`
- Modify: `backend/pyproject.toml`（加 `alembic>=1.13`）

- [ ] **Step 1: 加依赖并初始化**

```powershell
cd backend
uv add alembic
uv run alembic init migrations
```

- [ ] **Step 2: 改 `env.py` 指向 `AdsBase`**

```python
from app.ads.models.base import AdsBase, ADS_SCHEMA
target_metadata = AdsBase.metadata
# version 表也放 ads schema
context.configure(..., version_table_schema=ADS_SCHEMA)
```

- [ ] **Step 3: 首个迁移建 schema + 表**

```powershell
uv run alembic revision --autogenerate -m "ads init"
uv run alembic upgrade head
```

Expected: `ads` schema 下出现全部表；`public` schema 无新增。

### Task 0.3 Settings 增项 + `core/llm.py`

**Files:**
- Modify: `backend/app/config.py`
- Create: `backend/app/core/llm.py`
- Test: `backend/tests/test_ads_llm.py`

- [ ] **Step 1: config 增加字段（带默认值，不要求改 `.env`）**

```python
ads_enabled: bool = True
ads_schema: str = "ads"
ads_llm_profile: str = "deepseek"     # deepseek | openai
ads_offline: bool = False             # True 时只读缓存，缓存未命中抛 OfflineCacheMiss
ads_cache_dir: str = "../mock_data/cache"
```

- [ ] **Step 2: 实现统一 LLM 客户端（先写失败测试，再实现）**

接口：

```python
class LLMError(Exception): ...
class OfflineCacheMiss(LLMError): ...

def chat_json(profile: str, *, system: str, user: str, schema: type[BaseModel],
              cache_key: str | None = None) -> BaseModel: ...
```

要点：
- `temperature=0`；优先要求 `response_format={"type": "json_object"}`；返回后用 pydantic 校验，校验失败重试 1 次（把校验错误塞回 user 消息）
- `cache_key` 命中 → 直接返回缓存，不发起请求；设置 `settings.ads_offline=True` 时缓存缺失抛 `OfflineCacheMiss`
- 缓存双写：`label_cache` 表 + `mock_data/cache/<sha1>.json`（offline 演示不依赖 DB 也能活）
- **缓存键包含 prompt 版本 + model 名**，改 prompt 自动失效

- [ ] **Step 3: 跑测试**

```powershell
uv run pytest tests/test_ads_llm.py -q
```

Expected: PASS（用 stub client 测 schema 校验重试、缓存命中、offline 命中/未命中）。

### Task 0.4 main.py 挂载 ads router（两行）

```python
if settings.ads_enabled:
    from app.ads.routers import ads as ads_router
    app.include_router(ads_router.router)
```

- [ ] **Step 1: 老系统回归**

```powershell
cd backend
uv run pytest tests/ -q
```

Expected: 原有测试全绿；新老路由并存。

---

## P1 Mock 数据工厂（2.5 天）

> 原则：**确定性**（`random.Random(seed)`，禁止对 set 迭代）、**带 ground truth**、**覆盖矩阵无空格**、**与真实接入同构**。

### Task 1.1 domain YAML：taxonomy / lifecycle / causes / formulas

- [ ] **Step 1: 写 `taxonomy.yml`（7 动作族 × 方向 × 层级，code 规范）**

code 规范：`<family>.<direction>.<level>`，例如：

| code | 含义 |
|---|---|
| `budget.increase.campaign` | 追加预算 |
| `budget.decrease.campaign` | 降低预算 |
| `status.pause.campaign` / `status.pause.ad_group` / `status.pause.ad` / `status.pause.keyword` | 关闭 |
| `status.enable.*` | 重启 |
| `bid.increase.campaign` / `bid.decrease.campaign` | 改目标出价 |
| `targeting.change.campaign` / `targeting.add.ad_group` / `targeting.remove.ad_group` | 定向 |
| `keyword.add.ad_group` / `keyword.pause.keyword` / `keyword.change.keyword` | 关键词 |
| `creative.change.ad` / `creative.add.ad` | 素材 |
| `structure.create.campaign` / `structure.remove.campaign` | 结构 |

并配 `changed_fields → code` 的映射规则（如 `campaign_budget.amount_micros ↑ → budget.increase.campaign`）。

- [ ] **Step 2: 写 `lifecycle.yml`（订单阈值 10 已定）**

```yaml
launch:  { max_days: 30, max_orders: 10 }
growth:  { min_days: 30, max_days: 90, min_roas_ratio: 1.1 }
mature:  { min_days: 90, min_roas_ratio: 1.3 }
decline: { drop_ratio_14d: 0.3, window_days: 14 }
```

- [ ] **Step 3: 写 `causes.yml`（症状/诊断/意图 + 阈值）**——触发阈值放配置，代码里不写死：

```yaml
symptoms:
  budget_limited:       { metric: search_budget_lost_is, op: ">", threshold: 0.20 }
  rank_limited:         { metric: search_rank_lost_is,   op: ">", threshold: 0.50 }
  zero_conversion:      { metric: conversions,           op: "==", threshold: 0, min_cost_multiple: 2.0, min_days: 7 }
  low_roas:             { metric: roas,                  op: "<", threshold_multiple: 0.8, min_days: 7 }
  low_ctr:              { metric: ctr,                   op: "<", threshold_relative: 0.5 }
  value_drop:           { metric: conversions_value,     op: "drop_pct", threshold: 0.30 }
  immature_data:        { matures_below_days: 14 }
```
配 `diagnosis` 与 `intent` 枚举（`growth_expand / stop_loss / cost_control / budget_realloc / compliance_risk / cleanup / test_creative`）。

- [ ] **Step 4: 写 `domain/config.py` loader + 单测**

```powershell
uv run pytest tests/test_ads_domain_config.py -q
```
Expected: taxonomy 每个 code 有 family/direction/level；lifecycle 阈值 = 10；causes 枚举与其阈值能从 YAML 读出。

### Task 1.2 主数据生成

**Files:** `backend/app/ads/services/mock/master.py`

- [ ] **Step 1: 生成主数据**（3 账户；每账户 campaign 10、ad_group 40、ad 120、keyword 2,000 → 约 2,600 实体/账户）

字段要点：
- `account`: customer_id, name, currency, timezone, created_at
- `campaign`: campaign_id, account, name, budget_amount (micros), bid_strategy, target_roas, target_cpa, status
- `ad_group`: ad_group_id, campaign_id, ...
- `ad`: ad_id, ad_group_id, status, headline/description
- `keyword`: keyword_id, ad_group_id, match_type, status
- `product`: sku(50), launch_date（分散在 180 天内）, cost、price、gross_margin(15%~45%)、category
- `target_settings`: 3 账户 + 50 SKU 的 `target_roas` / `target_cpa`（人工设定，`source=manual`）

- [ ] **Step 2: 自检断言**

```python
assert len(accounts) == 3
assert len(products) == 50
assert all((p.price - p.cost) / p.price == p.gross_margin  # 数值容差内
```

### Task 1.3 生命周期 + 日指标模拟

**Files:** `backend/app/ads/services/mock/lifecycle.py`、`timeseries.py`

- [ ] **Step 1: 给每个 SKU 决定 180 天生命周期轨迹**（launch→growth→mature→decline 按阈值切）

- [ ] **Step 2: 生成 `performance_daily.jsonl`**

字段：`stat_date, customer_id, entity_level, entity_id, impressions, clicks, cost_micros, conversions, conversions_value, search_impression_share, search_budget_lost_is, search_rank_lost_is, is_blocked_flags...`

要求：
- 埋入**六类可识别场景**（每类至少 20 条实体-日）：预算受限、排名受限、零转化高花费、ROAS 低于目标、追踪断链（`tracking_broken=true`，该实体这几天的转化恒 0）、库存清完/断货（配合 `context_facts`）
- 季节系数（周内波动 + 两个大促窗口），并在 `context_facts.jsonl` 里落大促
- 噪声 ~5%，但**不让噪声改变 truth 的分类**

- [ ] **Step 3: 覆盖矩阵断言**

`(lifecycle_stage × operation_family)` 每一格 ≥1 个操作、且 6 类场景均有命中；不足直接 `AssertionError`。

### Task 1.4 模拟投手 + 模拟审核员

**Files:** `backend/app/ads/services/mock/operator.py`、`auditor.py`

- [ ] **Step 1: 模拟投手**

规则驱动（内部维护一份「真手学 playbook」），按日决策，写两样东西：
- `change_events.jsonl`：真实操作（truth）—— `occurred_at, entity_level, entity_id, changed_fields, old_value, new_value, operation_type_code, truth_primary_cause, truth_intent, truth_is_good_action`
- 同步更新实体状态（下一天的快照从状态里出）

噪声：
- 20% 概率故意做坏操作 → `truth_is_good_action=false`（这是「Agent 看出人犯的错」的素材）
- 10% 概率风格差异（同样症状不同动作）
- 规模约 **1,500** 次操作（180 天 × 3 账户）

- [ ] **Step 2: 模拟审核员**（供 P6 用）

```python
def judge(truth, auto_label: dict) -> bool: ...
def simulate_reason(truth) -> dict:   # 返回 {reason_code, evidence, free_text}
```

按 `_truth` 判定 agent 标注对错，并从 truth 生成**结构化**理由（`reason_code` + `evidence` 引用具体指标 + `free_text`）。

- [ ] **Step 3: 单测**

固定 `seed=20261217` 跑两次，输出 JSON 的 sha256 必须相同；操作数在 `[1300, 1700]`；truth 字段齐全。

### Task 1.5 生成与加载脚本

**Files:** `backend/scripts/ads/seed_mock_source.py`、`backend/scripts/ads/load_mock.py`
**Modify:** `.gitignore`（加 `mock_data/`）

- [ ] **Step 1: 生成**

```powershell
uv run python scripts/ads/seed_mock_source.py --seed 20261217 --out ../mock_data/source
```

输出：`accounts.jsonl` `campaigns.jsonl` `ad_groups.jsonl` `ads.jsonl` `keywords.jsonl` `products.jsonl` `target_settings.jsonl` `performance_daily.jsonl` `change_events.jsonl` `context_facts.jsonl` `playbooks_truth.jsonl`

- [ ] **Step 2: 加载（幂等）**

```powershell
uv run python scripts/ads/load_mock.py --source ../mock_data/source --reset
```

用 `psycopg2.extras.execute_values` 或 `copy_expert` 批量写入 `ads` schema；`--reset` 只清 `ads.*`，不动 `public`。

- [ ] **Step 3: 验收**

```powershell
uv run python -c "from sqlalchemy import create_engine, text; from app.config import get_settings; c=create_engine(get_settings().database_url).connect(); print({t: c.execute(text(f'select count(*) from ads.{t}')).scalar() for t in ['ods_change_event','fact_performance_daily','snapshot_entity_daily']})"
```

实际判定：`fact_performance_daily` 按实体层级折算后 ≥ 50 万行、`ods_change_event` 约 1,500 条（truth 操作），且每张 `ods_*` 表行数与 mock 生成数一致。

---

## P2 归一化 / 快照 / 操作识别（2 天）

### Task 2.1 S1 归一化 `services/ingest.py`

- [ ] 输入 mock JSONL → 写 `ods_account` / `ods_campaign` / `ods_ad_group` / `ods_ad` / `ods_keyword` / `ods_change_event`
- [ ] 金额统一：`micros_to_unit`；折算 USD（`fx_rate` 固定在 `dim_fx_rate` 或 mock 给 1.0，只留接口）
- [ ] `dim_operation_type` 从 `taxonomy.yml` 灌入
- [ ] `dim_target_setting` 从 `target_settings.jsonl` 灌入（`effective_from` = 首日，`effective_to=NULL`）

### Task 2.2 S2 快照 + diff + 操作识别 `services/snapshot.py` / `oplog.py`

- [ ] **Step 1: 写快照（幂等 upsert）**

```sql
INSERT INTO ads.snapshot_entity_daily (...)
VALUES (...)
ON CONFLICT (stat_date, customer_id, entity_level, entity_id) DO UPDATE SET ...
```

- [ ] **Step 2: diff 算法**

```
prev = load_snapshot(date − 1)  # dict[key, fields]
cur  = load_snapshot(date)
for key in cur.keys() | prev.keys():
    if key not in prev:  emit CREATED
    elif key not in cur: emit REMOVED
    else: 逐字段比对 → 有差异则 emit UPDATED（changed_fields[]）
```

把 `changed_fields[]` 走 `taxonomy.yml` 映射成 `operation_type_code`；同一实体同一天的多个字段变化合并成一条操作（`changed_fields` 保留数组）。

- [ ] **Step 3: 同日多次改动（只有 change_event 能给）**

`ods_change_event` 里 `source` 分两类：
- `snapshot_diff`：按天净变化
- `api_change_event`：mock 的 `change_events.jsonl`（真实接入后是 Google `change_event`）

裁决：同一实体同一天如果 `api_change_event` 有多条，以它为准并标记 `has_intraday_changes=true`；否则用 `snapshot_diff`。

- [ ] **Step 4: 生命周期 / 学习期**

`lifecycle_stage` 按 `lifecycle.yml` 从 `launch_date` + 累计订单 + 14 天趋势算；`campaign_learning_state` = 新建 ≤14 天 或 近 7 天调整过出价目标 → `LEARNING`。

- [ ] **Step 5: 测试**

```powershell
uv run pytest tests/test_ads_snapshot_diff.py tests/test_ads_oplog.py -q
```
必须覆盖：budget 上调/下调、状态 pause、新建、删除、同日两次调预算（change_event 合并）、重复跑不产生重复行。**断言：diff 产出的操作集合 == mock truth 的操作集合（1,500 条全对）**。

### Task 2.3 CLI：`scripts/ads/run_pipeline.py`

- [ ] 参数：`--stage normalize,snapshot,oplog --date YYYY-MM-DD`、`--backfill 180`、`--as-of YYYY-MM-DD`
- [ ] 每次执行写 `pipeline_run(stage, params, stats, status, started_at, finished_at, error)`
- [ ] 失败可从失败日期继续（幂等）

```powershell
uv run python scripts/ads/run_pipeline.py --stage normalize,snapshot,oplog --backfill 180 --as-of 2026-12-31
```

Expected: 180 天回补完成，`ods_change_event` ≈ 1,500·（+ diff 行），无异常退出。

---

## P3 效果评估（1.5 天）

### Task 3.1 `services/evaluate.py`

对每条 `operation_case`（P2 已建骨架）填：

| 字段 | 算法 |
|---|---|
| `before_7d/14d/28d` | 变更日 T 之前各窗口的聚合 `{cost, conv, conv_value, roas}` |
| `after_7d/14d/28d` | T 之后各窗口（窗口尾 ≤ `as_of − 14` 才算成熟） |
| `control_group` | 同 customer、同 entity_level、同 operation_type **未发生**的相似实体，按变更前 28 天指标向量最近邻取 top-3（向量先按账户均值归一） |
| `reward_xd` | `(after_rate − before_rate) − (control_after_rate − control_before_rate)`，rate 用 `conversions_value / cost`（ROAS），同时存 `delta_conversions`、`delta_cost` |
| `data_maturity_days` | `as_of − stat_date` |
| `verdict` | `reward > +阈值 → positive`；`< −阈值 → negative`；否则 `neutral`；未成熟 → `unknown` |

- [ ] **Step 1: 写测试**（手造 4 个实体的小数据，覆盖正/负/中性/未成熟 4 种 verdict）
- [ ] **Step 2: 实现**
- [ ] **Step 3: 跑测试**

```powershell
uv run pytest tests/test_ads_evaluate.py -q
```

### Task 3.2 与 truth 对齐

- [ ] 在 `run_pipeline.py` 加 `--stage evaluate`
- [ ] 验收脚本：`uv run pytest tests/test_ads_evaluate_truth.py -q` —— 对 mock，`verdict` 与 `truth_is_good_action` 的方向一致率 ≥ 90%（不要求 100%，噪声本身会让边缘案例翻转）

---

## P4 粗打标 + 审核（2.5 天）

### Task 4.1 S4a 规则层（L1 症状 + L2 规则诊断）

**Files:** `backend/app/ads/services/classify.py`

- [ ] **Step 1: 先写测试：6 类场景各 1 条，症状/诊断必须命中**

- [ ] **Step 2: 实现**

```python
def compute_symptoms(case, causes_cfg) -> list[str]:
    # 读 before/after 窗口指标，按 causes.yml 阈值组合判断；命中 immature_data 时直接短路
def rule_diagnosis(symptoms, case, causes_cfg) -> list[str]:
    # 优先级：tracking_broken > budget_limited > rank_limited > ...
def combine_confidence(rule_hits: int, llm_self: float | None, agreement: bool) -> float:
    # 例：0.5 + 0.3*agreement + 0.2*min(rule_hits/3, 1)；无 LLM 时取 rule 置信上限
```

- [ ] **Step 3: 跑测试**

```powershell
uv run pytest tests/test_ads_classify_rules.py -q
```

### Task 4.2 S4b LLM 层（L2 兜底 + L3 意图）+ 置信度

- [ ] **Step 1: 写 3 个 prompt 文件**（`prompts/diagnose.md`、`intent.md`、`audit.md`）
  - `diagnose.md`：输入 = 症状 + 变更前后指标 + 生命周期 + context_fact；输出 JSON `{"diagnosis": [...], "confidence": 0.0-1.0, "missing_info": [...]}`
  - `intent.md`：输入同上 + 动作；输出 `{"intent_code": "...", "confidence": ..., "missing_info": [...]}`
  - 都带 `few-shot` 与「禁止编造指标」的硬指令；`prompt_version` 写进结果
- [ ] **Step 2: 置信度合成 + 写 `operation_case` 字段**（`symptoms / primary_cause / secondary_causes / intent_code / label_confidence / label_source / label_version / prompt_version`）
- [ ] **Step 3: 无 Key 降级测试**

```powershell
uv run pytest tests/test_ads_classify_no_llm.py -q      # 无 LLM key 时走规则层，不抛错，confidence 降权
uv run pytest tests/test_ads_classify_llm_stub.py -q    # stub client 校验 JSON schema
```

### Task 4.3 S5 审核服务 + 路由

**Files:** `backend/app/ads/services/review.py`、`backend/app/ads/routers/ads.py`

- [ ] **审核路由规则**（阈值放 `settings` 或 YAML）

```
conf >= 0.85 且 规则与 LLM 一致  → 抽检 5%
0.50 <= conf < 0.85              → 抽检 30%
conf < 0.50 或规则冲突            → 人工 100%
```

- [ ] **优先级排序**：`低置信 > verdict=negative > 自动执行过 > 其余`；写 `review_priority`（数值）
- [ ] **审核动作**（approve / reject / modify）：
  - 写 `operation_case.review_status / reviewed_by / reviewed_at`
  - 写 `label_reason(reason_code, evidence jsonb, free_text, author_type, corrects_reason_id)`
  - `context_fact` 补录接口：`POST /api/ads/context-facts`（`fact_type`: promo / stockout / competitor / margin_change / other）
- [ ] **API 清单**

| Method | Path | 用途 |
|---|---|---|
| GET | `/api/ads/overview` | 屏 1 台账（按动作族聚合、正负影响金额、操作数） |
| GET | `/api/ads/cases` | 案例列表（筛选：family / lifecycle / verdict / confidence / review_status） |
| GET | `/api/ads/cases/{id}` | 案例详情（前后窗口 + 对照组 + 原因 + 相似案例） |
| GET | `/api/ads/review/queue` | 待审队列（已按优先级排序） |
| POST | `/api/ads/review/{id}/decision` | 通过 / 拒绝 / 修改 + 理由 |
| POST | `/api/ads/context-facts` | 问题补充（落 context_fact） |
| GET | `/api/ads/plays` | playbook 列表（P6 用） |

- [ ] **测试**：`tests/test_ads_review.py`——路由阈值、优先级排序、approve→修改 → 生成 `label_reason`、context_fact 落库、同一 case 重复提交不产生脏数据。

### Task 4.4 审核页 `AdsReviewCenter.tsx`

- [ ] 左侧队列（按优先级、带置信度徽标、筛选器）
- [ ] 右侧三栏：变更前后指标对照表 + 动作/原因 + 相似历史案例 + 命中 playbook
- [ ] 理由录入：`reason_code` 必选、`evidence` 勾选指标、`free_text` 可选
- [ ] 「问题补充」按钮 → 选择 fact_type → 写 context_fact
- [ ] 键盘：`A` 通过 / `R` 拒绝（必须选原因）/ `M` 修改后通过
- [ ] 只在 `VITE_ADS_ENABLED=1` 时出现路由

---

## P5 Agent 运行时 + 执行闸门（1.5 天）

### Task 5.1 三 Agent + 三个 API

**Files:** `backend/app/ads/agent/{diagnose.py,decide.py,audit.py}`、`routers/ads.py` 增 3 个端点、`prompts/decide.md`、`prompts/audit.md`

- [ ] **诊断 Agent**：输入 = 实体状态 + 指标快照 + context_fact → 输出 symptoms + diagnosis + confidence
- [ ] **决策 Agent**：输入 = 诊断 + 检索 top-k 相似案例（按症状向量/字段匹配 + 同 lifecycle）+ 命中 playbook + 生命周期 → 输出 `action` + `evidence` + `missing_info`
- [ ] **审核质检 Agent**：输入 = 前两者输出 + 人工标注 → 输出 `{consistent: bool, conflicts: [...], missing_citations: [...]}`
- [ ] **三个 API**

| Method | Path | Body → Response |
|---|---|---|
| GET | `/api/ads/context?entity_level=&entity_id=&as_of=` | 状态 + 指标 + 相似案例 id + 命中 playbook |
| POST | `/api/ads/propose` | `{case_id, action, diagnosis, evidence, confidence, missing_info}` → 落 `agent_proposal`（含 `gate_result`） |
| POST | `/api/ads/feedback` | `{proposal_id, decision, human_reason_code, human_reason_text}` → 回填 `agent_proposal` + 追加 `label_reason` |

- [ ] **测试**：`tests/test_ads_agent_api.py`（stub LLM）；无 LLM Key 时 503 而非 500。

### Task 5.2 执行闸门 `agent/gate.py` + 影子模式

- [ ] **Gate 实现（7 条）、逐条单测**

```python
AUTO_PAUSE_REASONS = ("published_lt_7d", "cost_lt_2x_target_cpa", "not_zero_conversions",
                      "tracking_unhealthy", "lifecycle_mature", "recent_human_change",
                      "daily_auto_cap_reached")

def check_gate(case, action, ctx) -> GateResult:
    # 返回 allowed: bool, blocked_by: list[str], requires_approval: bool
```

硬规则：只允许 `status: PAUSED`；**禁止 REMOVE**；其余一切动作 → `requires_approval=True` → 回落到人工审批。

- [ ] **影子模式脚本** `backend/scripts/ads/shadow_run.py`

```powershell
uv run python scripts/ads/shadow_run.py --days 180 --as-of 2026-12-31
```

输出报告 `mock_data/shadow_report.json`：

```json
{
  "agreement_rate": 0.78,
  "total_cases": 1500,
  "divergent_cases": [{"case_id": 123, "agent": "...", "operator": "...", "agent_right": true, "reward_14d": 0.12}],
  "agent_right_on_divergence": {"count": 6, "rate": 0.55}
}
```

- [ ] **验收**：7 条闸门各写 1 个违反用例，逐条必须被拦；`shadow_run` 出报告且 `agent_right_on_divergence.count >= 3`（这是屏 3 的素材）

---

## P6 主动学习闭环 + 学习曲线（1.5 天）

### Task 6.1 golden set + 4 指标

**Files:** `backend/scripts/ads/eval_label.py`、`services/classification_eval.py`

- [ ] 建 `eval_set`（`eval_set / eval_case`）——从人工复检结果里分层抽 300 条冻结（按 `lifecycle_stage × operation_family × confidence` 分层）
- [ ] 指标计算（4 个）：
  - `auto_label_precision`：对 golden set 的 symptom / primary_cause / intent 分别算，报告加权值
  - `human_review_rate`：进入人工复检的比例
  - `human_minutes_per_1k`：模拟耗时（每个案例固定 3 分钟折算，或从审核事件时间差算）
  - `reason_reuse_rate`：人工理由沉淀后，被后续案例的检索结果命中比例
- [ ] **验收**

```powershell
uv run python scripts/ads/eval_label.py --run-id 1
uv run pytest tests/test_ads_eval_label.py -q
```

### Task 6.2 6 轮学习曲线

- [ ] 脚本 `backend/scripts/ads/run_learning_rounds.py`（或并入 `demo_prep.py`）：

```
for round in 1..6:
    run S4 打标（用 mock 审核员按 5% / 30% / 100% 路由抽检）
    → 抽检不符的 → 生成 label_reason（结构化）
    → 写入案例库（L3）与候选 playbook（L2）
    → eval_label.py 对 golden set 计算 4 指标
    → 写 eval_run / eval_result
```

- [ ] **验收标准（数字为演示目标，非硬编码）**：第 1 轮 `auto_label_precision ≈ 0.6`、`human_review_rate = 1.0`；第 6 轮 `auto_label_precision ≥ 0.9`、`human_review_rate ≤ 0.15`；`human_minutes_per_1k` 下降 ≥ 70%。**数字必须来自脚本真实输出**；达不到就调规则/检索，不要手改结果。

### Task 6.3 学习曲线页 `AdsLearningCurve.tsx`

- [ ] 折线图：4 指标 × 6 轮（Recharts，沿用现有前端依赖）
- [ ] 表格：每轮对应的 `prompt_version` / `ruleset_version` / 新增案例数 / 新增 playbook 数

---

## P7 真实接入预留（0.5 天）

### Task 7.1 Connector 协议 + Google 骨架

**Files:** `backend/app/ads/connectors/{base.py,google_ads.py}`、`backend/app/ads/connectors/README.md`、`backend/tests/test_ads_connector_contract.py`

- [ ] `base.py`：

```python
class RawRecord(TypedDict, total=False):
    resource: str; payload: dict; fetched_at: str

class SourceConnector(Protocol):
    def fetch(self, start_date: str, end_date: str) -> Iterator[RawRecord]: ...
```

- [ ] `google_ads.py`：只写骨架 + 8 条 GAQL 草稿（campaign / campaign_budget / ad_group / ad_group_ad / keyword_view / performance / change_event / change_status），全部 `raise NotImplementedError` 加 TODO 说明
- [ ] README 写清 3 个卡点：**Standard access 申请**、**OAuth Testing 状态 refresh token 7 天过期 → 切 Production 或服务账号**、**change_event 只保留 30 天 / Editor 改动需 change_status**
- [ ] 契约测试：`MockFileConnector` 必须通过同一套契约（`fetch()` 产出的 record 字段齐全）

---

## P8 演示准备（1 天）

### Task 8.1 `demo_prep.py`（一键预生成）

- [ ] 串起：`seed_mock_source → load_mock → run_pipeline(all stages) → 模拟审核 → learning rounds → shadow_run`
- [ ] 产出：`mock_data/cache/`（label_cache 落盘）、`mock_data/eval_runs.json`、`mock_data/shadow_report.json`
- [ ] 运行：

```powershell
cd backend
uv run python scripts/ads/demo_prep.py --all --seed 20261217
```

- [ ] 验收：断网条件下重复跑，结果一致（同一 seed 输出 sha 一致）

### Task 8.2 `live_demo_run.py`（现场 20 条）

- [ ] 从最新 30 天里选 20 条未审案例（其中预留 3-4 条会被人工纠正的）
- [ ] 现场真实调用 LLM 跑 S4 打标 → 走审核页 → 写 `label_reason` → 立即重跑 1 次检索，展示「这一条理由已影响下一条相似案例」
- [ ] 支持 `--offline` 回退：cache 命中则直接回放

### Task 8.3 演示检查清单（开始前 3 分钟）

- [ ] `docker compose -f docker-compose.db.yml up -d` 已起，`healthcheck` 绿
- [ ] `label_cache` 命中率 100%（`SELECT count(*) ...` 或 cache 目录可读）
- [ ] `--offline` 开关可用
- [ ] 20 条实跑样本已就绪（其中 3-4 条会被纠错）
- [ ] 四屏数据：`/api/ads/overview`、`/api/ads/cases/{id}`、`shadow_report.json`、`eval_runs.json`
- [ ] 失败预案：LLM 超时 → `--offline`；DB 没起 → 等 15s；网络全断 → 回放已缓存结果；时间被压缩 → 只讲屏 1 + 屏 4

---

## 测试命令速查

```powershell
# 后端全部（老+新）
cd backend
uv run pytest tests/ -q

# 只跑 ads 域
uv run pytest tests/ -q -k "ads"

# 关键链路验收（顺序执行）
uv run pytest tests/test_ads_isolation.py tests/test_ads_snapshot_diff.py tests/test_ads_oplog.py tests/test_ads_evaluate_truth.py tests/test_ads_classify_rules.py tests/test_ads_review.py tests/test_ads_gate.py -q

# 前端
cd ..
node --experimental-strip-types --test frontend/tests/ads*.test.ts
cd frontend && npm run build
```

---

## 风险与应对（执行期）

| 风险 | 应对 |
|---|---|
| mock 生成器不确定（set 迭代 / 时间） | 只用 `random.Random(seed)`；不遍历 set；时间戳全部来自参数 |
| 快照 140 万行回补慢 | 批量写入（COPY / execute_values）；按 `stat_date` 分批；必要时只回补最近 90 天用于演示 |
| 模拟投手生成的「坏操作」比例偏离（20%→实际不是） | 覆盖矩阵断言 + 操作数区间断言，偏差直接 fail 而不是静默通过 |
| LLM 现场爆/超时 | 所有 LLM 调用走 `cache_key`；`ads_offline=True` 可全缓存回放；`live_demo_run` 有 20 条兜底样本 |
| `change_event` 与快照 diff 同日重复计操作 | 合并规则：同日有 `api_change_event` 以它为准，标记 `has_intraday_changes`；单测覆盖 |
| 规则改了导致「学习曲线」数字反而降 | 每次改 prompt/规则跑 `eval_label.py` 做回归；曲线只认 `eval_run` 记录 |
| 老系统被 ads 改动波及 | 隔离守卫测试 + 老测试全绿作为每个 PR 的门禁 |

---

## 交付验收（对齐设计文档 §10）

| 阶段 | 验收 |
|---|---|
| P0 | `ads.upgrade head` 成功；`ads.*` 建表；老测试全绿 |
| P1 | seed 固定可复现；覆盖矩阵无空格；~1500 操作、50 SKU、3 账户、180 天 |
| P2 | 快照 diff 操作 == truth 操作（100%） |
| P3 | verdict 方向 vs truth 一致率 ≥ 90% |
| P4 | 规则 baseline 可用；无 LLM Key 不崩；理由结构化可统计；context_fact 可补录 |
| P5 | 7 条闸门逐条单测通过；只允许 PAUSED；影子报告产出 |
| P6 | 4 条指标曲线由 `eval_run` 真实输出 |
| P7 | Connector 契约测试通过；README 说明 3 个接入卡点 |
| P8 | 断网可重复；现场 20 条实跑成功；四屏数据齐 |
