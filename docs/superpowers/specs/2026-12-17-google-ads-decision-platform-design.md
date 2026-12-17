# Google Ads 投放决策中台 详细设计

> 日期：2026-12-17
> 状态：设计稿（待评审）
> 定位：面向「广告投放决策」的数据中台 + 内置 Agent 运行时。本版以 mock 数据跑通全链路并支撑现场演示，同时为真实 Google Ads API 接入预留同构接口。

---

## 1. 核心判断：这不是数据加工中台，是决策回路

原设想是「接 API → 分类操作 → 推断原因 → 喂给 Agent 学习 → 微调模型」的单向管道。这个方向成立，但有三处必须修正：

| 原设想 | 修正 | 原因 |
|---|---|---|
| 操作分类为「追加预算 / 关闭广告 / 降低预算」 | 改为两级：**动作族 × 方向 × 层级** | 「关闭广告」是关 campaign、ad group、ad 还是 keyword？原因与影响差 10 倍 |
| 深究「ROAS 过低、低转化、低曝光」等原因 | 原因必须分三层：**症状 / 诊断 / 意图** | 「ROAS 低」是症状不是原因，混在一起标注会导致标签体系崩溃 |
| Agent 自主更新提示词 | 改为**三层提示词，仅最外层自动演进** | 自改 system prompt 不可评测、会漂移、无法回溯 |
| 数据够规模后微调 | 微调推迟到第 3 阶段 | 单账户 1 个月数据量下，微调只能学到格式与标签分布 |

**正确的形态是一个闭环：**

```
Observe 每日快照 → Detect 诊断 → Decide Agent 提议 → Act 执行/审批
      ↑                                                    ↓
      └────────── Learn 案例库 / 套路卡 / 评测集 ←── Evaluate 效果回填
```

中台的交付物不是「一个 JSONL 文件」，而是三个 API + 三类消费者：

| API | 用途 | 消费者 |
|---|---|---|
| `GET /ads/context` | 返回实体当前状态 + 指标快照 + 相似历史案例 + 命中套路卡 | 在线 Agent |
| `POST /ads/propose` | Agent 建议落库（含依据、置信度、缺失信息） | 在线 Agent |
| `POST /ads/feedback` | 人工审批结论 + 事后效果回填 | 人 / 调度任务 |

三类消费者：**在线 Agent**（读 context 做决策）、**离线训练与评测**（读案例做学习曲线、golden set 回归、微调数据集）、**人**（投手看台账、主管看 SOP）。

---

## 2. Google Ads 侧的五条硬约束

这些约束直接决定架构，不是实现细节。

### 2.1 变更日志保留期约 30 天，绩效数据可长期回溯

`change_event` / `change_status` 这类资源官方保留期约 30 天（以官方文档为准），而 `campaign` / `ad_group_ad` / `keyword_view` 的 `segments.date` 报表可以拉很久。

**结论：只有一次机会。** 必须从第一天起做「每日全量快照 + diff」，不能只依赖变更日志。快照同时提供训练数据里的 `state`，一举两得。

### 2.2 转化归因滞后，最近 7-14 天的 ROAS 是假的

Google Ads 按点击日期归因，转化会在之后数天到数周陆续回填。用「最近 3 天 ROAS 掉了」判断「该降预算」，会让训练集系统性错误。

**结论：** 每条案例带 `data_maturity_days`；**T+14 之后的数据才能进训练集**；「数据未成熟」必须作为显式假症状出现在诊断层，否则 LLM 会把归因延迟解释成「转化变差」。

### 2.3 账户时区 + micros + 账户币种

`segments.date` 按账户时区切日；金额字段均为 micros（1/1,000,000）；币种是 `customer.currency_code`。

**结论：** 日期以账户时区为准再转 UTC；金额统一 micros → decimal → 折 USD；绝不在业务 SQL 里散着做单位换算。

### 2.4 配额与访问等级（官方数字，2026-12）

Google Ads API 是**官方授权的 pull API**，不是爬虫：鉴权用 OAuth2 + developer token，没有验证码、没有 IP 封禁、没有反爬风控。会被卡住的只有配额、访问等级、OAuth 配置三件事。

**每日配额（按 developer token）**：

| 访问等级 | 每日 API 操作数 |
|---|---|
| Test | 15,000（仅测试账户） |
| Explorer | 2,880（生产账户）/ 15,000（测试账户） |
| Basic | 15,000（测试与生产账户均可） |
| Standard | 不限（生产账户） |

**关键细节**：
- 一次 `Search`/`SearchStream` 请求记 **1 次操作**，与返回多少行、多少批无关；有效 page token 的翻页不计数
- 有独立 QPS 限流（按 customer ID 与 Google Cloud 项目分别做 token bucket），超限返回 `RESOURCE_TEMPORARILY_EXHAUSTED`，需指数退避 + jitter
- 单条 gRPC 响应 ≤ 64 MB；`IN` 条件 ≤ 20,000 项；单次 mutate ≤ 10,000 操作
- `change_event`：查询窗口必须在过去 30 天内；必须带 `LIMIT`，单次 ≤ 10,000 行（按时间戳翻页）；变更最多延迟约 3 分钟可见；**Google Ads Editor 的改动不出现在 change_event 中**，需用 `change_status` 补

**容量核算**：每日快照约 6~8 次 SearchStream（campaign / ad_group / ad / keyword_view / ad_group_ad / campaign_budget），3 账户 ≈ 20~30 次/天，Basic 的 15,000/天有几百倍余量。180 天回补若按天跑约 4,000 次，同样在额度内。

**真正的风险不是技术，是审批**：Standard 访问需要申请审核且通常要求已有真实投放与 MCC；OAuth consent screen 若停留在 Testing 状态，refresh token 只有 7 天有效期 —— 每日定时任务会在一周后静默失效。要么把应用切到 Production，要么用服务账号（domain-wide delegation）。

**结论：** 演示路径与落地路径分离。演示用 mock，落地再接真 API，两者共用同一 `SourceConnector` 接口。

### 2.5 被驳回的推荐是免费金矿

`RecommendationService` 中被 dismiss 的推荐，等价于「系统建议做 X，投手决定不做」——天然的负样本与隐含决策标注，几乎无人使用。

---

## 3. 领域模型

### 3.1 操作分类：动作族 × 方向 × 层级

平铺分类的问题在于「关闭广告」不区分层级。完整标识为 `(动作族, 方向, 层级)`，编码如 `budget.decrease.campaign`、`status.pause.keyword`。

| 动作族 | 适用层级 | 关键变更字段 | 经济含义 |
|---|---|---|---|
| `budget` 预算 | campaign_budget | `amount_micros` ↑/↓ | 放量 / 控本 |
| `status` 状态 | campaign / ad_group / ad / keyword / asset | `status` → PAUSED / ENABLED / REMOVED | 止损 / 重启 / 清理 |
| `bid` 出价 | campaign / ad_group | `target_roas`、`target_cpa_micros`、策略切换、`cpc_bid_micros` | 效率校准 |
| `targeting` 定向 | campaign / ad_group / criterion | geo、language、schedule、device modifier、audience 加/排 | 收窄 / 扩量 |
| `keyword` 关键词 | keyword / criterion | 增、暂停、删、匹配方式变更、否词 | 需求结构修正 |
| `creative` 素材 | ad / asset | headline / description 增删、`final_url`、pin | 点击率优化 |
| `structure` 结构 | campaign / ad_group | 新建、复制、迁移 | 测试 / 重组 |

方向枚举：`up / down / on / off / add / remove / change`。

配置在 `backend/app/ads/domain/taxonomy.yml`，代码中不硬编码。

### 3.2 原因本体：三层分离

这是整个系统最重要的设计物，决定标注一致性能否成立。

| 层 | 内容 | 数据来源 | 责任人 |
|---|---|---|---|
| **L1 症状**（客观可测） | 低 ROAS / 零转化 / 高 CPA / 高 CPC / 低 CTR / 预算受限 / 排名受限 / 展示份额丢失 / 转化价值下滑 / **数据未成熟** | 纯规则计算，不经 LLM | 系统 100% 自动 |
| **L2 诊断**（推断） | 出价不足 / 受众错配 / 落地页问题 / 转化追踪断链 / 商品被拒登 / 需求季节性 / 竞争加剧 / 归因延迟 | 规则优先，LLM 兜底 | 系统推断 + 抽检 |
| **L3 意图**（投手真实想法） | 增长扩张 / 止损 / 控本 / 预算再分配 / 合规风险 / 清理结构 / 测试新素材 | **拿不到，必须问人或从沟通记录挖** | 投手本人 |

规则要点：

- 一条案例可有多个原因：`primary_cause` + `secondary_causes` + 各自置信度。强行单标签会在审核阶段产生争议。
- L1 必须纯规则，LLM 只做 L2 / L3。
- 「数据未成熟」是显式假症状，命中时该案例**不进入训练集**，只做留档。

判据表（配置于 `domain/causes.yml`）：

| 症状 | 判据 | 常见诊断 | 常见动作 |
|---|---|---|---|
| 预算受限 | `search_budget_lost_is > 0.20` 且 ROAS 达标 | 效率健康但量不足 | 加预算 |
| 排名受限 | `search_rank_lost_is > 0.50` | 出价过低 / 质量分低 | 提价 / 优化素材 |
| 零转化高花费 | cost > 阈值 且 14 天 conversions = 0 | 追踪断链 / 无效流量 / 需求错配 | 暂停 / 查追踪 |
| ROAS 低 | `conversions_value / cost < 目标 × 0.8` 持续 7d 且数据成熟 | 受众错配 / 落地页 / 客单价下滑 | 降预算 / 收窄定向 |
| CTR 低 | CTR < 同类目基准 × 0.5 | 素材相关性不足 | 换素材 / 加否词 |
| 转化价值下滑 | `conversions_value` 环比 -30% | 客单价 / 退款 / 季节性 | 联动毛利数据看 |

### 3.3 生命周期阶段：两层，不能合并

用户补的「推广期 / 增长期 / 稳定期」维度是这套系统的分水岭。加入后，「低 ROAS 所以降预算」这条规则会直接失效，而这恰恰是对的。

**SKU 级 `product_lifecycle`**（判定口径：上架天数 + 累计订单数双条件）：

| 阶段 | 判定口径 | 主看指标 | ROAS 容忍度 | 该做的动作 | 禁止的动作 |
|---|---|---|---|---|---|
| 推广期 `launch` | 上架 ≤ 30 天 且 累计订单 < 10 | 曝光、CTR、加购、首单成本、学习期是否结束 | 允许低于盈亏平衡（烧钱换数据） | 加预算、扩词、测素材 | 暂停（除非花费严重超阈）、降预算 |
| 增长期 `growth` | 30~90 天 且 ROAS ≥ 盈亏平衡 × 1.1 | ROAS 边际、CPA、份额 | ≥ 盈亏平衡 | 加预算（≤20%）、扩量、复制成功结构 | 大改出价策略 |
| 稳定期 `mature` | > 90 天 且 转化稳定 | 毛利率、TACOS、边际 ROAS | ≥ 盈亏平衡 × 1.3 | 控本、收割、预算再分配 | 频繁调价 |
| 衰退期 `decline` | 转化连续下滑 / 库存清完 | 清货效率、边际成本 | 只看清货成本 | 降价清货、关停 | 加预算 |

**campaign 级 `campaign_learning_state`**：新建后约 2 周学习期；智能出价目标值调整后重新进入学习期。

**盈亏平衡 ROAS = 1 / 毛利率。** 这是中台最值钱的一个数字，也是给老板讲故事的支点：「账户整体 ROAS 2.4 看着不错，但毛利率 22%，盈亏平衡线 4.5，整体在亏。」

### 3.4 目标设定：先人工，后公式

本期 `target_cpa` / `target_roas` **由人工设定**，写入 `dim_target_setting`（按账户 / campaign / SKU 三级作用域，时间版本化）。后续接公式引擎时，`source` 从 `manual` 切到 `formula`，公式输出写同一张表、**不覆盖历史值**，保证任何历史案例都能用当时的目标复算。

公式化时的建议口径（`domain/formulas.yml`，先留空实现）：

| 指标 | 公式 | 说明 |
|---|---|---|
| 盈亏平衡 ROAS | `1 / 毛利率` | 最基础的生死线 |
| 目标 ROAS | `盈亏平衡 ROAS × (1 + 目标利润率)` | 覆盖成本并赚取目标利润 |
| 目标 CPA | `客单价 × 毛利率 × 可接受获客成本占比` | 从生意指标反推 |
| 生命周期系数 | 推广期 ×0.7 / 增长期 ×1.0 / 稳定期 ×1.3 | 同一指标不同阶段不同阈值 |

**为什么必须时间版本化**：如果目标值只存一行、随时被覆盖，那么「这个操作当时是否合理」就无法复算，历史案例会随目标调整被静默改写，训练集也会随之漂移。

### 3.5 核心表

```sql
-- ODS：操作流水，不可变
ods_change_event
  id, customer_id, entity_level, entity_id, entity_key,
  change_type, changed_fields text[], old_value jsonb, new_value jsonb,
  changed_at timestamptz, client_type,
  source,                 -- api_change_event | snapshot_diff
  raw_payload jsonb, ingested_at, run_id

-- 每日全量快照（既是 state，也是 diff 的依据）
snapshot_entity_daily
  stat_date, customer_id, entity_level, entity_id, entity_name, parent_id,
  status, budget_micros, bid_strategy, target_roas, target_cpa_micros,
  lifecycle_stage, campaign_learning_state,
  metrics jsonb, currency_code, fx_rate_to_usd, account_timezone,
  unique(stat_date, customer_id, entity_level, entity_id)

-- 指标事实表（已归一化）
fact_performance_daily
  stat_date, customer_id, entity_level, entity_id,
  impressions, clicks, cost, conversions, conversions_value,
  search_impression_share, search_budget_lost_is, search_rank_lost_is,
  ctr, cpc, cpa, roas,
  data_maturity_days, is_mature,
  unique(stat_date, customer_id, entity_level, entity_id)

-- 产品与毛利
dim_product
  sku, spu, title, category, launch_date, cost, price, gross_margin,
  breakeven_roas, lifecycle_stage, lifecycle_updated_at

-- ★ 目标设定（必须时间版本化）
-- 判断「ROAS 低于目标」「CPA 超过目标」必须用「当时生效」的目标值，
-- 否则历史案例会随目标调整而被静默改写，无法复算。
dim_target_setting
  id, customer_id, scope_level, scope_id,     -- account | campaign | sku
  effective_from date, effective_to date,      -- NULL 表示至今生效
  target_cpa, target_roas, target_tacos, max_budget_micros,
  source,                                      -- manual | formula
  formula_code,                                -- source=formula 时记录公式版本
  set_by, note, created_at

-- 操作分类字典
dim_operation_type
  code, family, direction, level, display_name,
  economic_intent, requires_approval, is_auto_executable

-- ★ 核心：案例表
operation_case
  id, case_no, customer_id, entity_level, entity_id, entity_name,
  operation_type_code, occurred_at, changed_fields text[], delta jsonb,
  -- 变更前
  before_state jsonb, before_7d jsonb, before_14d jsonb, before_28d jsonb,
  lifecycle_stage, campaign_learning_state, data_maturity_days,
  -- 变更后
  after_7d jsonb, after_14d jsonb, after_28d jsonb,
  control_group jsonb, reward_7d, reward_14d, reward_28d,
  verdict,                        -- positive | neutral | negative | unknown
  -- 标注
  symptoms text[], primary_cause, secondary_causes jsonb,
  intent_code, label_confidence, label_source,   -- rule | llm | human | hybrid
  label_version, prompt_version,
  -- 审核
  review_status, review_priority, reviewed_by, reviewed_at,
  is_auto_executed, auto_exec_result,
  created_at, updated_at

-- ★ 最贵资产：结构化理由
label_reason
  id, case_id, reason_code, evidence jsonb, free_text,
  author_type, author_id,        -- agent | human
  corrects_reason_id,            -- 人工纠正了哪条机器理由
  created_at

-- 外部业务上下文
context_fact
  id, customer_id, fact_type,    -- promo | stockout | competitor | margin_change | other
  scope_level, scope_id, start_date, end_date,
  payload jsonb, note, created_by, created_at

-- 套路卡（可被 Agent 引用与演进）
playbook
  id, version, code, title, lifecycle_stage, operation_family,
  condition jsonb, recommended_action jsonb,
  support_case_count, success_rate,
  status,                        -- draft | active | deprecated
  source,                        -- auto_mined | human
  approved_by, created_at

-- ★ Agent 建议与自纠错枢纽
agent_proposal
  id, agent_run_id, case_id, customer_id, entity_id,
  proposal_type,                 -- diagnose | decide | execute
  diagnosis jsonb, action jsonb, evidence jsonb, confidence,
  missing_info jsonb,            -- 「问题补充」：缺什么上下文
  retrieved_case_ids bigint[], playbook_codes text[],
  prompt_version, model,
  gate_result jsonb,
  decision,                      -- accepted | rejected | modified | auto_executed
  human_reason_code, human_reason_text, decided_by, decided_at,
  outcome_7d jsonb, outcome_14d jsonb,
  created_at

-- 评测
eval_set / eval_case / eval_run / eval_result

-- 流水线运行
pipeline_run
  id, stage, params jsonb, stats jsonb, status,
  started_at, finished_at, error
```

---

## 4. 流水线五段

原则：每阶段输出落库、可重跑、可审计；记录级状态机
`raw → normalized → snapshotted → oplogged → evaluated → auto_labeled → in_review → approved | rejected → published`。

### S1 归一化

| 项 | 规则 |
|---|---|
| 金额 | micros → decimal，按 `fx_rate` 折 USD，保留原币种字段 |
| 日期 | 账户时区切日 → 存 `stat_date`（date）+ UTC 时间戳 |
| 实体键 | `(customer_id, entity_level, entity_id)` 全局唯一 |
| 枚举 | 状态、出价策略、币种统一映射到内部枚举 |
| 指标 | 派生 ctr / cpc / cpa / roas / TACOS 统一在此计算，下游不重算 |

### S2 快照与操作识别

#### S2.1 每日快照怎么开启（Google 没有这个开关，要自己建）

Google Ads 原生只有两样东西，都不够用：

| 原生能力 | 局限 |
|---|---|
| `change_event` / `change_status` | 保留期约 30 天；只有变更本身，没有当时的指标快照 |
| 后台「更改历史」页面 | 只能人工看，无 API 导出全量 |

所以「开启快照」= **自己建一个每日定时任务**。落地形态：

| 环节 | 做法 |
|---|---|
| 拉取 | 每日账户时区 00:30，用 GAQL 全量拉实体属性 + 当日指标 |
| 落库 | `INSERT ... ON CONFLICT (stat_date, customer_id, entity_level, entity_id) DO UPDATE`，天然幂等可重跑 |
| diff | 与 T-1 快照逐字段比对，产出 `ods_change_event`（`source = snapshot_diff`） |
| 调度 | demo 阶段用 `run_pipeline.py --stage snapshot`；生产用 APScheduler / 容器内 cron / Windows 任务计划 |
| 回补 | mock：T-180 循环到 T-1；真实 API：从账户创建日或报表可回溯的最早日期一次补齐 |
| 留存 | **永久保留，不设 TTL**。这是训练集里的 `state`，删了就永久丢失 |

**快照要存哪些字段**（决定 diff 能识别出什么操作）：

```
实体身份  customer_id / entity_level / entity_id / entity_name / parent_id / status
预算      budget_micros / budget_explicitly_shared / budget_period
出价      bid_strategy / target_roas / target_cpa_micros / cpc_bid_micros
定向      geo_targets[] / languages[] / ad_schedule / device_bid_modifiers
关键词    keyword_count / negative_keyword_count / match_type_distribution
素材      ad_count / asset_count / final_url_hash
当日指标  impressions / clicks / cost / conversions / conversions_value / IS 系列
```

**容量估算**：3 账户 × 约 2,600 实体（campaign 10 + ad_group 100 + ad 500 + keyword 2,000）× 180 天 ≈ 140 万行。PostgreSQL 单表无压力；超过 500 万行时按 `stat_date` 做月分区。

**演示阶段怎么「开启」**：不需要真的等 180 天。`seed_mock_source.py` 生成 180 天的每日快照序列，`run_pipeline.py --stage snapshot` 同时支持 `--date`（单日）与 `--backfill 180`（批量回补）两种模式，一次循环就把 180 天快照 + diff 全部产出来。真实接入时把 `MockFileConnector` 换成 `GoogleAdsConnector`，流水线一行不改。

#### S2.2 操作识别流程

1. 每日全量拉取实体快照 → 写 `snapshot_entity_daily`
2. 与 T-1 快照逐字段 diff → 生成 `ods_change_event`（`source = snapshot_diff`）
3. 若真实 API 可用，拉 `change_event` 合并去重（`source = api_change_event`），补齐 `client_type`、`user_email` 等快照拿不到的字段
4. 识别操作类型 → `dim_operation_type.code`
5. 计算 `lifecycle_stage` 与 `campaign_learning_state`
6. 合并同一时刻同一实体的多字段变更（例如同时改预算和出价）→ 一条案例 + `changed_fields[]`

### S3 效果评估（reward）

每条操作构造三段对比：

| 项 | 定义 |
|---|---|
| 变更前 | `before_7d` / `before_14d` / `before_28d`（按变更时刻向前切窗） |
| 变更后 | `after_7d` / `after_14d` / `after_28d` |
| 对照组 | 同 customer、同 entity_level、同 operation_type **未发生**的相似实体，按变更前 28 天指标向量做最近邻取 top-3 |

```
reward = (after_rate − before_rate) − (control_after_rate − control_before_rate)
verdict = positive | neutral | negative，按 reward 与业务阈值判定
```

关键：`reward_14d` / `reward_28d` 在对应窗口成熟后才计算，所以**流水线天然滞后 14 天入库**，这是设计的一部分而非缺陷。

### S4 粗打标（规则 + LLM 双层）

```
before/after 指标 + 操作 + 生命周期 + context_fact
        │
        ├─ L1 症状：纯规则计算 → symptoms[]（含「数据未成熟」假症状）
        │
        ├─ L2 诊断：规则优先命中（预算受限/排名受限/追踪异常/拒登）
        │           LLM 兜底处理剩余组合
        │
        └─ L3 意图：LLM 从 (症状+诊断+动作+生命周期+上下文) 推断 intent_code
                    严格 JSON schema + few-shot + temperature=0 + schema 校验重试
        ↓
confidence = f(规则命中数, LLM 自评, 该组合的历史准确率)
写 label_source = rule | llm | hybrid
```

要求：

- **无 LLM Key 也必须能跑**：规则层单独产出 baseline，`confidence` 降权，全部进人工审核。
- 提示词集中管理在 `domain/prompts/{diagnose,intent}.md`，带版本号，落 `prompt_version`。
- 每条案例的标注结果附 `label_version`（`ruleset_version + prompt_hash + model`），保证可复现与可回归。

### S5 人工审核

**置信度分层路由**（对应需求中的抽检策略）：

| 置信度 | 处理 | 说明 |
|---|---|---|
| ≥ 0.85 且规则与 LLM 一致 | 5% 抽检 | 高确定性 |
| 0.50 ~ 0.85 | 30% 抽检 | 中等 |
| < 0.50 或规则与 LLM 冲突 | 100% 人工复检 | 低确定性 |

**优先级排序**：低置信 > `verdict = negative`（操作做错了）> 自动执行过的 > 其余。

**审核界面**：

```
┌─────────────────────────────┬─────────────────────────────┐
│ 变更前 7/14/28 天指标 + 趋势图 │ 变更内容：budget.decrease   │
│ impressions / cost / conv   │ campaign  从 800 → 500      │
│ roas 1.1 / cpa 42 / IS 18%  │ 发生时间 / 操作来源          │
├─────────────────────────────┴─────────────────────────────┤
│ AI 建议：症状=[ROAS低, 预算受限]  诊断=受众错配             │
│          意图=控本  置信度=0.72                            │
│ [采纳] [改意图 ▾] [改诊断 ▾] [补充理由]                     │
├───────────────────────────────────────────────────────────┤
│ 变更后 7/14/28 天效果 + 对照组对比 + verdict=positive       │
├───────────────────────────────────────────────────────────┤
│ 相似历史案例 3 条 · 命中套路卡 2 条                          │
│ [通过] [拒绝(选原因)] [需要补充信息 →]                       │
└───────────────────────────────────────────────────────────┘
```

**结构化理由录入（必须）**：

- `reason_code`（必选，枚举可统计）
- `evidence`（勾选支撑该判断的指标字段，可验证）
- `free_text`（可选自由补充）

只有自由文本无法评测，只有 code 无法泛化，三者缺一不可。

**「问题补充」沉淀机制**：人工发现机器判断错误是因为缺上下文（断货、大促、竞品降价），在审核界面直接新建一条 `context_fact`。下次同类案例自动带出该上下文。这是自纠错机制中最有复利的部分——**补的不是一条样本，是一条可复用的上下文**。

---

## 5. 主动学习闭环

### 5.1 四个核心指标（给老板看的证据链）

| 指标 | 定义 | 目标 |
|---|---|---|
| `auto_label_precision` | 自动打标在 golden set 上的准确率 | Day1 ~62% → Day30 ≥90% |
| `human_review_rate` | 进入人工复检的比例 | 100% → ≤15% |
| `human_minutes_per_1k` | 每千条案例人工工时 | 下降 ≥70% |
| `reason_reuse_rate` | 人工理由沉淀后，在后续案例中被复用命中的比例 | 持续上升 |

**这四条曲线必须真跑出来，不能 PPT 画。** 所以 mock 工厂必须内置「模拟投手 + 模拟审核员」，见第 7 节。

### 5.2 冻结 golden set

从人工复检结果中分层抽样 300 条冻结为评测集（按生命周期 × 动作族 × 置信度分层）。任何规则 / 提示词 / 模型变更后跑一遍回归，防止「准确度提升了」是自我感觉。

### 5.3 三条学习路径，生效速度不同

| 路径 | 生效速度 | 机制 | 护栏 |
|---|---|---|---|
| 理由 → few-shot 案例库（L3 检索） | 立刻 | 复检理由直接进案例库，下次相似案例自动带出 | 只读，零风险 |
| 理由 → 套路卡（L2 playbook） | 天级 | 多条相似理由聚类成规则卡 | 需 `support_case_count` + `success_rate` 门槛，人工准入 |
| 理由 → 微调（SFT / DPO） | 周级 / 月级 | 累积到规模后微调 | 需 golden set 回归；复用 `training_data.to_dpo_pairs` |

### 5.4 三层提示词架构

| 层 | 内容 | 谁来改 | 护栏 |
|---|---|---|---|
| **L1 骨架** | system prompt、输出 schema、硬约束 | 人工维护，版本化 | 改动必须过 golden set 回归 |
| **L2 套路卡** | 「ROAS<1.2 且预算受限>30% 时降预算而非暂停」这类规则卡 | Agent 从数据生成**候选**，人工/评测准入 | 每条卡带样本数与成功率，低于阈值自动降权 |
| **L3 案例检索** | 每次决策时从案例库检索 top-k 相似历史案例注入 | **完全自动** | 只读，不改逻辑 |

「Agent 自主更新提示词」落在这三层：L3 完全自动、L2 有准入、L1 人工。想要的效果 90% 都能拿到，但可控可回滚可评测。

---

## 6. Agent 运行时

### 6.1 三 Agent 分工

| Agent | 输入 | 输出 | 职责 |
|---|---|---|---|
| **诊断 Agent** | 实体状态 + 指标 + context_fact | `symptoms[]` + `diagnosis` + `confidence` | 回答「现在出了什么问题」 |
| **决策 Agent** | 诊断结果 + 检索案例 + 命中套路卡 + 生命周期 | `action` + `evidence` + `missing_info` | 回答「该做什么」 |
| **审核质检 Agent** | 前两者的输出 + 人工标注 | 一致性检查、引用完整性、与套路卡冲突检查 | 回答「这个结论靠不靠谱」 |

拆三个而不是一个的原因：出错时能定位是哪一环错了，且诊断与决策可分别评测。

### 6.2 执行闸门

**只有「暂停」允许自动执行，其余全部人工审批后人工执行。**

自动暂停必须**同时**满足 7 条：

1. 发布满 7 天（自首次获得曝光起算）
2. 累计花费 ≥ 2 × 目标 CPA
3. 转化数 = 0，**且使用 T+7 已回填数据**，不是实时数据
4. 追踪健康：转化 action 近 7 天在其他实体有转化记录 + 落地页可达 + 无政策拒登
5. 生命周期 ≠ 稳定期（稳定期突然零转化更可能是追踪问题）
6. 该实体 7 天内无人工调整（避免人机打架）
7. 当日自动执行 < 5 次

附加约束：

- 只允许 `status → PAUSED`，**禁止 `REMOVE`**（删除不可逆）
- 每次自动执行写 `agent_proposal`，7/14 天后回填 `outcome` → 生成纠错样本
- 支持一键批量回滚
- 冷静期：同一实体 14 天内不得再改出价目标；预算单次调整 ≤ 20~30%，调整后 7 天内不再调

### 6.3 影子模式（演示主武器）

Agent 只看不发，对过去 N 天的真实操作逐一生成建议，与投手真实决策对比：

- **一致率**：Agent 与投手决策相同的比例
- **分歧案例**：Agent 建议 vs 投手决策，附双方理由
- **分歧事后验证**：用 `reward` 判断谁对——这是「Agent 已经能看出人犯的错」的证据

---

## 7. Mock 数据工厂

### 7.1 规模（本轮）

3 个账户 / 50 个 SKU / 180 天 / 约 1500 次操作。

### 7.2 生成顺序与产物

```
scripts/seed_mock_source.py
  ① 主数据      accounts / campaigns / ad_groups / ads / keywords / products(含毛利)
  ② 生命周期    每个 SKU 的 launch_date + 180 天销量曲线（推广→增长→稳定→衰退）
  ③ 日指标      按生命周期 × 季节 × 竞争 × 噪声生成 impressions/clicks/cost/conv/value
                含刻意埋入的异常：预算受限、排名受限、零转化、追踪断链、断货
  ④ 操作流水    「模拟投手」按套路卡决策 + 20% 犯错 + 10% 风格差异
  ⑤ ground truth 每条操作带 _truth{operation_type, primary_cause, intent, is_good_action}
```

### 7.3 模拟投手（关键）

没有它就跑不出学习曲线，演示就退化成 PPT。

- 按预设套路卡决策，覆盖全部 7 个动作族 × 4 个生命周期阶段
- 20% 概率犯错（做出事后 `verdict = negative` 的操作）—— 这是 Agent 能「看出人犯错」的素材
- 10% 概率风格差异（同样症状不同动作）—— 用来演示「个人风格 vs 通用规律」

### 7.4 模拟审核员

- 按 `_truth` 判断 Agent 打标对错
- 从 `_truth` 生成结构化理由（`reason_code` + `evidence` + `free_text`）
- 高置信案例按 5% 抽检、中置信 30%、低置信 100%，与真实策略一致
- 每轮审核结果回流 → 下一轮 Agent 准确率提升 → **真实的学习曲线**

### 7.5 加载与真实接入同构

```python
class SourceConnector(Protocol):
    def fetch(self) -> Iterator[RawRecord]: ...
```

`MockFileConnector` 与未来的 `GoogleAdsConnector` 实现同一接口，替换时只换读取端。

---

## 8. 工程方案：同仓双域 + 留壳换芯

### 8.1 与现有 AiWxChat 的重合度实测

| 层 | 总行数 | 可直接复用 | 需重写 |
|---|---|---|---|
| `backend/app` | 14,571 | ~1,300（9%） | ~83% |
| `frontend/src` | 12,035 | ~1,800（15%） | ~80% |

可复用的只有无领域语义的通用设施：`auth` + `deps` + `User`、`models/database`、`config`、`services/embedding`、`services/tos_service`、`training_data` 的格式转换器（含 `to_dpo_pairs`）。

不可复用的根本原因不是行数，是**范式不同**：现有 pipeline 90% 是文本切块 + 中文 NLP，广告中台 70% 是结构化时序聚合 + SQL 窗口函数 + 事件流 diff。

同时现有代码存在语义污染（`@chatroom`、`msg_type` 微信编码、`MIN_TIMESTAMP` 硬编码、`DataCategory` 枚举、中文 PII 正则）与一处单位不一致隐患（`window_seconds * 1000` 与秒级时间戳混用），改造排查成本高于收益。

### 8.2 方案对比

| 方案 | 工作量 | 风险 |
|---|---|---|
| 在现有代码上改造 | 22-28 人天 | 高：删 1 万行后的引用断裂、现有测试全废、语义污染排查 |
| 完全重写（含前端壳） | 18-22 人天 | 中：重复造 auth / 布局 / 导出轮子 |
| **同仓双域 + 留壳换芯** | **12-15 人天** | **低：完全不碰老代码** |

### 8.3 目录结构

```
d:\dataplatform\
├── backend/app/
│   ├── core/                     # 新增：从老代码抽出的通用层
│   │   ├── database.py  config.py  auth.py
│   │   └── llm.py                # 新写：统一 LLM 客户端（现有代码在 5 处内联创建）
│   ├── ads/                      # 新增：广告中台独立领域包
│   │   ├── models/
│   │   ├── services/{ingest,snapshot,oplog,evaluate,label,review}/
│   │   ├── agent/{diagnose,decide,audit,gate}/
│   │   ├── domain/{taxonomy.yml,lifecycle.yml,causes.yml,prompts/}
│   │   └── routers/
│   └── (现有 AiWxChat 代码，一行不改，保持可运行)
├── frontend/src/
│   ├── ads/                      # 新增，复用 Toast / ConfirmDialog / LoginPage / api 壳
│   └── (现有组件保留)
├── mock_data/source/*.jsonl
└── scripts/
    ├── seed_mock_source.py       # 生成 mock 源数据
    ├── load_mock.py              # 幂等加载到 ads schema
    ├── run_pipeline.py           # 跑 S1~S4
    ├── eval_label.py             # golden set 回归
    └── shadow_run.py             # 影子模式对比
```

### 8.4 三个关键决策

1. **同一 PostgreSQL 实例，schema 隔离**（`aiwxchat` / `ads`），一套 `docker-compose` 同时跑两个系统。
2. **AiWxChat 不删除，降级为「意图语料源」**。投手在聊天里说「这个 ROAS 太低先关掉」——这是 L3 意图标注最真实的 ground truth，作为 S4 的补充输入源。旧系统从「垃圾」变成「新系统的上下文数据源」。
3. **迁移引入 Alembic**，替代现有 `schema_sync.py` 手工补列；`ads` schema 独立管理。

### 8.5 旧系统（AI 课程销售）怎么处置：不删，分三层

| 层 | 处理 | 理由 |
|---|---|---|
| **复用层** | `auth` / `deps` / `User` / `database` / `config` / `embedding` / `tos_service` / 格式转换器 → 抽到 `core/` | 新系统直接依赖，删了要重写 |
| **保留层** | 对话/聊天相关（`ChatView`、`LabelingView`、`knowledge`、`rag`）→ 代码保留，导航隐藏 | 投手的聊天记录是 L3 意图的唯一真实语料源 |
| **下线层** | 教育专属（`StudentManagement`、`Quiz*`、`student_reports`）→ 从导航与路由移除，代码归档 | 与广告中台零关系，对外演示不该出现 |

**为什么现在不做物理删除：**

1. **当前 workspace 没有 `.git`**（已确认 `NO .git DIRECTORY`）—— 删除不可逆，零回滚能力。这是最强的一条理由。
2. 演示时老板可能想看「原来那套」，删了就没有了。
3. 通用设施仍是新系统的复用来源。

**执行顺序**：先 `git init` 建立版本控制 → 再做下线（导航 / 路由级隐藏）→ 一期稳定后才考虑物理删除。物理删除放到 P7 之后，且只删 `__pycache__`、旧 mock 数据、演示环境里的敏感 `.env`。

---

## 9. 演示脚本（现场跑，4 屏）

| 屏 | 内容 | 一句话 |
|---|---|---|
| 1 台账 | 180 天 1,500 次操作，按 7 个动作族分桶，每类算出「正向/负向影响金额」 | 「我们发现 23% 的操作是亏钱的」 |
| 2 案例钻取 | 变更前指标 → 变更 → 后 7/14/28 天效果 → 对照组 → 推断原因 → 生命周期 → 投手风格 | 「每一次操作都能被拆解成可学习的一课」 |
| 3 影子对比 | Agent 与投手一致率 78%；22% 分歧中 6 个操作事后证明是错的 | 「Agent 已经能看出人犯的错」 |
| 4 学习曲线 | 自动打标准确率 62%→91%，人工复检率 100%→12%，每千条工时 -73% | 「这意味着 3 个月后打标基本不用人」 |

**主线仍是技术路线（按你的选择），但只用第 4 屏那张曲线承载**，架构图放附录。老板听不懂架构，听得懂「人工量下降 73%」。

### 9.1 必须预生成数据包，同时保留「现场实跑一小段」

| 项 | 处理 | 原因 |
|---|---|---|
| mock 源数据 | 预生成并入库，固定 seed | 现场生成 180 天数据不可控 |
| S1~S3 流水线结果 | 预跑完，结果落表 | 140 万行快照现场跑必然超时 |
| LLM 标注结果 | 预跑 + 落 `label_cache`，`--offline` 读缓存 | 现场网络 / API Key / 限流不可控 |
| 学习曲线 6 轮 | 预跑并存 `eval_run` | 现场跑不出「30 天曲线」 |
| **现场实跑 20 条** | 抽 20 条未标注案例，真实调 LLM → 打标 → 审核 → 理由入库 → 影响下一轮检索 | **证明不是假数据，这是唯一有说服力的部分** |

演示前 3 分钟检查清单：DB 已启动、`label_cache` 命中率 100%、`--offline` 开关可用、20 条实跑样本已就绪（且刻意包含会被人工纠正的样本，这样才有戏看）。

### 9.2 现场演示的失败预案

| 故障 | 预案 |
|---|---|
| LLM 超时 / 限流 | 切 `--offline`，用缓存结果继续，话术转为「这是刚才真实跑出的结果」 |
| 数据库未起 | `docker compose up -d` 后等 15 秒，脚本自带 `wait-for-db` |
| 网络完全不可用 | 全程 offline 模式，20 条实跑改为「回放已录制的调用日志」 |
| 演示时间被压缩 | 只讲第 1 屏与第 4 屏，第 2、3 屏作为附录截图 |

---

## 10. 实施计划与验收

| 阶段 | 内容 | 交付 | 验收 |
|---|---|---|---|
| P0 基座 | `core/` 抽取 + `ads` 骨架 + Alembic + schema 隔离 | 可建库、可启动、两系统并存 | 老系统功能不受影响 |
| P1 Mock 工厂 | 主数据 / 生命周期 / 日指标 / 操作流水 / 模拟投手 / 模拟审核员 | `seed_mock_source.py` 产出 3 账户 50 SKU 180 天 | 固定 seed 可复现；覆盖矩阵每格有样本；带 ground truth |
| P2 归一化与快照 | S1 + S2 | `run_pipeline.py --stage normalize,snapshot` | 快照 diff 出的操作与 mock 真值 100% 一致 |
| P3 效果评估 | S3 + 对照组构造 | `--stage evaluate` | reward 与 mock 埋入的真值方向一致率 ≥ 90% |
| P4 粗打标与审核 | S4 + S5 + 分层路由 + 结构化理由 + context_fact | `--stage label,review` + 审核界面 | 规则 baseline 可用；无 LLM Key 不崩；理由可统计 |
| P5 Agent 与闸门 | 三 Agent + 执行闸门 + 影子模式 | `/context` `/propose` `/feedback` + 影子报告 | 闸门 7 条全部生效；自动执行可回滚 |
| P6 学习曲线 | golden set + 回归 + 学习曲线看板 | `eval_label.py` + 曲线页 | 四条指标曲线真实跑出，非人工构造 |
| P7 预留 | 真实 Google Ads Connector 接口骨架 | `connectors/README` + 空实现 | 换 Connector 不改流水线 |

---

## 11. 风险与待确认

| 项 | 风险 | 应对 |
|---|---|---|
| Google Ads API Standard 访问 | 申请可能耗时 | 演示与落地分离，mock 先行；Connector 接口预留 |
| 变更日志 30 天保留期 | 接入上线前历史操作永久丢失 | 上线第一天即开启每日快照，不等数据齐 |
| 转化归因延迟 | 训练集标签系统性错误 | `data_maturity` 闸门，T+14 才入训练集 |
| 只有毛利 + Ads 数据 | 断货、大促两类高频原因解释不了 | 审核界面提供 `context_fact` 手工补录入口 |
| 样本量不足 | 微调无意义 | 微调推迟到 P7 之后；跨账户 / 跨季度累积后再评估 |
| 演示曲线造假风险 | 老板追问即穿帮 | 曲线必须由模拟投手 + 模拟审核员真实跑出 |
| 自动执行误伤 | 误关正常广告 | 7 条闸门 + 只暂停不删除 + 一键回滚 + 当日次数上限 |
| **无版本控制** | 当前 workspace 无 `.git`，任何删除不可回滚 | P0 第一件事 `git init` + 首次全量提交 |
| 演示现场失败 | 网络 / LLM 限流 / 库未起 | 预生成数据包 + `--offline` 缓存 + 失败预案（见 9.1 / 9.2） |

### 11.1 已确认

| 项 | 结论 |
|---|---|
| 推广期累计订单阈值 | 设为 **10**（与设计一致） |
| 目标 CPA / ROAS 来源 | 本期**人工设定**，落 `dim_target_setting` 时间版本化；后续接公式引擎（见 3.4） |
| 演示形式 | 现场跑，但必须预生成数据包，仅保留 20 条现场实跑（见 9.1） |
| 旧系统处置 | 不物理删除，分「复用 / 保留 / 下线」三层处理（见 8.5） |
| Mock 规模 | 3 账户 / 50 SKU / 180 天 / 约 1500 次操作 |
| 自动执行护栏 | 中档 + 7 条闸门（含追踪健康度），仅允许暂停，禁止删除 |
| Agent 形态 | 三 Agent：诊断 / 决策 / 审核质检 |
