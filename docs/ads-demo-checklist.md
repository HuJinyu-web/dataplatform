# Google Ads 决策中台 · 演示检查清单（P8）

> 状态以 2026-12-17 本机实跑为准：`uv run python scripts/ads/demo_prep.py --force-seed` 全流程通过（seed 4.7s / load 3.2s / pipeline ~77s）。

## 环境
- [x] `docker compose -f docker-compose.db.yml up -d`：容器 `dataplatform-db-dev` healthy，宿主机端口 5433
- [x] `backend/.env` 的 `DATABASE_URL` 指向 `localhost:5433/aiwxchat`
- [x] `uv run alembic upgrade head`：ads 下 23 张业务表 + alembic_version（新增 analysis_session、analysis_message、product_analysis、meeting_record）
- [x] `uv run pytest tests/test_ads_isolation.py tests/test_ads_llm.py -q` → 5 passed
- [x] `frontend`：`npm run build`（`tsc && vite build`）通过

## 数据准备（seed 输出 `mock_data/source/_stats.json`）
- [x] 1332 个实体（36 campaign / 144 ad_group / 288 ad / 864 keyword）、188,739 行日快照与日指标
- [x] 操作事件 1,487 次，动作族分布：budget 634 / bid 426 / status 124 / creative 112 / keyword 91 / targeting 89 / structure 11（无 unknown）
- [x] 商品 50 SKU、商品日销 6,914 行、目标设定 53 行、上下文事实 19 条
- [x] `ads.operation_case` = 2,819（1,332 CREATED + 1,487 操作），其中带 mock truth 1,487
- [x] 覆盖矩阵 launch/growth/mature × 7 个动作族全部命中（decline 阶段 mock 未触发，属数据分布问题，不影响流程）
- [x] `ads.product_analysis` = 30（roas_below_target 7 / rank_limited 7 / growth_opportunity 6 / low_ctr 3 / normal_fluctuation 3 / zero_conversion 2 / budget_limited 2），全 pending，待人工审核
- [x] `ads.analysis_session` = 48（daily_chat 36 / weekly_meeting 12）+ `ads.analysis_message` = 397

## 流水线自检（各 stage 输出见 demo_prep.log）
- [x] normalize：`fact_performance_daily` 188,739
- [x] snapshot：`snapshot_entity_daily` 188,739；快照 diff 事件归到「操作发生当天」
- [x] oplog：api_change_event 全部与 diff 事件合并（无重复计数），op_family / lifecycle_stage / learning_state 落库
- [x] evaluate：verdict 分布 positive 1,204 / negative 1,049 / neutral 469 / unknown 97（未满 14 天为 unknown）
- [x] classify：默认纯规则（离线）；label_source = rule / memory
- [x] review：pending 807 / auto_approved 2,011（低置信 100% 人工，中置信抽检 30%，高置信抽检 5%）
- [x] agents：`agent_proposal` 与 case 一一对应，shadow 1,117 / blocked 1,702，gate_result 含 7 条闸门明细
- [x] eval：golden set 60 条 + playbook 13 条（带 support/win 计数）
- [x] curve：6 轮 accuracy 0.700 → 0.833 → 0.833 → 0.833 → 0.867 → 0.867；f1 0.758 → 0.860 → 0.860 → 0.860 → 0.893 → 0.893（纠错→记忆→重打标闭环生效）

## API / 前端（TestClient 冒烟全绿）
- [x] `GET /api/ads/health`
- [x] `GET /api/ads/overview`（总数 / verdicts / review_status / label_sources / top_causes / proposals / golden_set / latest_eval）
- [x] `GET /api/ads/cases`（分页 + review_status / verdict / q 过滤）
- [x] `GET /api/ads/cases/{id}`（含 before/after 7-14-28 窗口、对照组、truth、reasons、proposals）
- [x] `GET /api/ads/review/queue`（priority 降序）
- [x] `POST /api/ads/cases/{id}/review`（approved / rejected / modified → 回写 label_reason）
- [x] `GET /api/ads/playbooks`、`POST /api/ads/playbooks/refresh`
- [x] `GET /api/ads/agent/proposals`、`POST /api/ads/agent/proposals/{id}/feedback`
- [x] `GET /api/ads/eval/curves`（6 轮 4 指标 + golden set 信息）
- [x] 前端页面：`/ads` 概览、`/ads/cases` 案例列表+详情+审核、`/ads/review` 审核队列、`/ads/agent` Agent 评审、`/ads/eval` 学习曲线
- [x] 前端新页面：`/ads/analysis` 广告分析对话（48 条，左列表+右对话详情）、`/ads/audit` 审核中心（Tab1 产品分析审核 30 条 + Tab2 操作案例审核）、`/materials` 资料库（新增会议记录上传，写 `ads.meeting_record`）、`/students` 改名「产品管理」
- [x] `GET /api/ads/analysis/sessions`（48 条 + by_type 统计）、`GET /api/ads/analysis/sessions/{id}`（含 messages + 关联产品分析）
- [x] `GET /api/ads/product-analyses`（分页 + review_status/correctness/value_rating/q）、`GET /api/ads/product-analyses/summary`、`GET /api/ads/product-analyses/{id}`
- [x] `POST /api/ads/product-analyses/{id}/review`（approved/partial/rejected + correctness + value_rating + 理由/评语，回写 reviewed_at）
- [x] `GET/POST/DELETE /api/ads/meeting-records`（multipart 上传 .txt/.md，2MB 限制，UTF-8/GBK 自动解码）

## 离线回放 / LLM
- [x] 分类默认不走 LLM（`--use-llm` 才启用）；`.env` 有 DEEPSEEK_API_KEY 时也不会误触发
- [x] `core.llm` 缓存 + `ADS_OFFLINE=true` 回放由单测覆盖（test_ads_llm.py）
- [x] 同 seed 重跑 mock 数据逐字节一致（random.Random 统一序列）

## 演示动线建议（3 分钟）
1. `/ads` 概览：2819 案例 / 待审数 / verdict 分布 / 最新 curve 指标
2. `/ads/review`：挑一条高优先级待审（低置信 + 负面 verdict）→ 改成 truth 根因提交 → 理由库回写
3. `/ads/agent`：看同一 case 的三 Agent 提案与 7 闸门（review_cleared / risk_guard 会把它挡在影子之外）
4. `/ads/eval`：6 轮曲线说明「人工纠正 → 理由库记忆 → 模型变准」
