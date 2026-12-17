# 跨境电商数据中台改造总体设计

> 日期：2026-12-17
> 状态：设计稿（待评审）
> 范围：AiWxChat → 跨境电商数据中台；真实渠道接入暂不做，源数据先用 mock 工厂生成；重点打磨「清洗 → 脱敏 → 机器分类标注 → 人工审核 → 消费使用」全链路，同时预留经营数仓（B 面）。

---

## 1. 背景与目标

### 1.1 现状

现有项目是面向「微信聊天 → 销售培训话术」的 AI 数据加工平台，核心链路已经跑通：

```
微信 SQLite (Msg/Msg)
  → WeChatETL (services/etl.py)        → raw_chats
  → AdminService (services/admin.py)     → staging_conversations（按时间窗切块 + 规则预分类 + 脱敏 + 摘要）
  → 人工审核 (LabelingView / admin 路由) → labeled_conversations（暂存区 approve/publish）
  → KnowledgeBuilder / RAG / Extractor   → knowledge_chunks / knowledge_articles → AI 问答
  → training_data / export              → ShareGPT / Alpaca / OpenAI / JSONL
```

已有底座：FastAPI + SQLAlchemy、PostgreSQL 17 + pgvector、JWT、TOS 素材库、React 前端、DashScope embedding + DeepSeek/OpenAI/豆包 LLM 封装。

### 1.2 改造目标

改造成 **跨境电商数据中台**，两条数据面共用一套主数据与治理体系：

- **A 面：对话知识中台（客服/运营）** —— 保留并强化现有流水线：多渠道多语言客服对话 → 清洗 → 脱敏 → 机器预标注 → 人工审核 → RAG / 知识提炼 / 训练数据导出。
- **B 面：经营分析数仓** —— 新增：商品/SKU、订单、广告、物流、结算、汇率 → ODS/DWD/DWS/ADS → 指标口径 → 看板；并与 A 面通过「订单/客户/店铺」主数据打通。

### 1.3 本次范围与非目标

| 做 | 不做（本阶段） |
|---|---|
| 设计 A+B 总体架构、数据模型、流水线各阶段规格 | 对接真实平台 API（Amazon SP-API / Shopify / IMAP 等），只留连接器接口 |
| mock 源数据工厂（含 ground truth，用于评测） | 真实生产数据迁移 |
| 以 mock 数据跑通 A 面全链路 | 重型数仓集群（ClickHouse/Doris 等），先用轻量方案 |
| B 面最小可用：mock 经营数据 → dbt 模型 → 核心指标 | 复杂权限审批流、多租户计费 |

---

## 2. 总体架构

```
┌──────────────────────────────────────────────────────────────────────────────────────┐
│  Mock 源数据工厂  mock_data/  (seeded · 多语言 · 多市场 · 带 ground truth)             │
│   ├─ A: 客服会话 (Amazon站内信/邮件/Shopify聊天/WhatsApp/评价/售后工单) + 系统噪声      │
│   └─ B: 店铺·SKU·订单·物流·广告·结算·汇率                                            │
└───────────────┬──────────────────────────────────────────────────────────────────────┘
                │ 落盘 JSONL / 导入脚本（幂等、可重放、保留原始 payload）
┌───────────────▼──────────────────────────────────────────────────────────────────────┐
│  贴源层 ODS  (不可变)                                                                 │
│   raw_messages / raw_reviews      │  ods_orders / ods_products / ods_ads / ods_fx ...  │
└───────────────┬───────────────────┴──────────────────────────────────────────────────┘
                │
┌───────────────▼───────────────────────────── A 面：对话知识流水线 ─────────────────────┐
│ ① 清洗 Clean       归一化·去噪·去引用/签名·语言识别·按时间窗/主题切段·合并同角色消息     │
│ ② 脱敏 Mask        PII 识别(多国规则+模型) → span 存库 → 渲染 masked 文本 → token 映射   │
│ ③ 机器标注 Classify 规则层 + LLM 层 → scenario/language/sentiment/quality/flags + 置信度  │
│ ④ 人工审核 Review  优先级队列·原/净对照·PII 高亮·修正·批量审批·审计事件·质检抽检       │
│ ⑤ 消费 Use         ┌ RAG 客服 Copilot（带引用·按站点/语言过滤）                        │
│                    ├ 知识提炼 knowledge_articles（SOP/回复模板/多语言）                 │
│                    ├ 数据集导出（ShareGPT/Alpaca/OpenAI，manifest+去重+零 PII 校验）    │
│                    └ 质量看板 & 评测集（分类准确率 / 脱敏召回 / 审核吞吐）               │
└───────────────┬──────────────────────────────────────────────────────────────────────┘
                │ 主数据：store / marketplace / customer(masked) / order_token / sku
┌───────────────▼───────────────────────────── B 面：经营数仓 ──────────────────────────┐
│  ODS → DWD (dim_* / fct_order_line / fct_shipment / fct_ad_daily / fct_settlement)    │
│      → DWS (store×marketplace×sku×day) → ADS 指标 mart（GMV/毛利/ACOS/退款率…）         │
│  → 指标 API / 经营看板；并与 A 面联动（如"物流延误相关会话占比"×"退款率"）              │
└──────────────────────────────────────────────────────────────────────────────────────┘
```

**技术选型建议**

| 关注点 | 选择 | 理由 |
|---|---|---|
| OLTP / 流水线 / 向量 | 继续用 PostgreSQL 17 + pgvector，新增 schema `dw` 承载数仓层 | 规模在 mock/早期业务量级完全够用，不引入新组件 |
| 数仓建模 | `analytics/` 目录下 dbt（`dbt-postgres`，可平滑切 `dbt-duckdb` 做本地分析） | SQL 即模型，可测试、可文档化、可做血缘 |
| 调度 | 先用脚本 + `pipeline_runs` 运行表；后续接 APScheduler / Airflow | 现项目没有任何调度，先保证脚本可重放、可重跑 |
| 迁移 | 引入 Alembic，替代 `schema_sync.py` 手工补列 | 新表多，手工补列会失控 |
| 分类/抽取 LLM | 复用现有 OpenAI 兼容封装（DeepSeek/Ark/OpenAI） | 配置化 provider |

---

## 3. 领域模型（A 面）

### 3.1 统一对象

| 对象 | 说明 | 对应现有表 |
|---|---|---|
| `Store` / `marketplace` | 店铺（租户隔离单位）、站点（US/UK/DE/FR/JP…） | 新增（+ `tenant_id`/`store_id` 贯穿全表） |
| `Customer` | 渠道侧客户身份（脱敏后的 buyer id / 邮箱哈希），国家、locale | `Contact` 改造 |
| `ConversationThread` | 一次对话线程：channel + store + customer + 关联 order_id + language + status | `Session` 改造 |
| `RawMessage` | 贴源消息，不可变，保留 `raw_payload` | `RawChat` 改造 |
| `Segment`（暂存） | 清洗切段后的对话块（待审/已审/已拒） | `StagingConversation` 改造 |
| `LabeledSegment` | 人工审核后的金标数据 | `LabeledConversation` 改造 |
| `KnowledgeDocument` / `KnowledgeChunk` | 非对话知识源（产品、政策、FAQ、物流 SLA）与切片 | `KnowledgeChunk` 扩展来源类型 |
| `KnowledgeArticle` | 提炼后的可复用知识（场景→客户说法→推荐回复→要点） | 保留，加 `language`/`scenario`/适用范围 |
| `ReviewEvent` | 审核动作流水（append-only：谁、何时、改了什么、原因） | 新增 |
| `PipelineRun` | 每次流水线执行记录（阶段、参数、输入/输出条数、耗时、状态） | 新增 |
| `PiiSpan` | 原文中识别出的 PII 位置、类型、脱敏策略、token | 新增 |

### 3.2 RawMessage 关键字段（替代微信语义）

| 字段 | 说明 |
|---|---|
| `id`, `external_id`, `thread_id`, `store_id`, `channel` | 幂等键 `(channel, external_id)`；渠道：`amazon_message / email / shopify_chat / whatsapp / review / ticket / mock` |
| `marketplace`, `language` | 站点与语言（语言由清洗阶段检测写入） |
| `sender_type` | `customer / agent / bot / system`（替代 `is_sender`） |
| `msg_type` | 归一化：`text / image / file / review / system / structured`（原微信 1/3/34/43 等映射） |
| `content` | 原文，不可改 |
| `raw_payload` JSONB | 渠道原始结构、邮件头等 |
| `timestamp` | 统一 `timestamptz`（UTC）；不再混用秒/毫秒 |
| `ingested_at` | 入湖时间 |

### 3.3 跨境电商场景分类体系（替代 DataCategory）

配置化在 `domain/ecom/taxonomy.yml`，枚举值同步到 `DataCategory`/新 `EcomScenario`：

| 场景 code | 中文 | 典型示例（多语言） |
|---|---|---|
| `product_consult` | 商品咨询 | 材质、兼容性、尺码、型号、套装内容 |
| `pricing_promo` | 价格/促销/议价 | 优惠码、批发价、match price、bundle 折扣 |
| `shipping_logistics` | 物流时效/追踪/清关 | Where is my order、tracking、customs delay |
| `payment_tax` | 支付/关税/发票 | VAT、duty、card declined、invoice |
| `order_change` | 改单/取消/地址修改 | cancel order、change address |
| `return_refund` | 退换货/退款 | return label、refund status、exchange size |
| `after_sales_quality` | 质量/破损/少件/错发 | broken、missing parts、wrong item |
| `complaint_review` | 差评/投诉/索赔 | 1-star review、chargeback threat |
| `stock_availability` | 缺货/补货/预售 | restock ETA、backorder |
| `compliance_cert` | 认证/合规/侵权 | CE/FCC、REACH、patent |
| `other` / `casual` / `spam` / `system` | 其他/闲聊/垃圾/系统 | 低价值或丢弃 |

**独立维度（不要塞进分类）**：`language`、`marketplace`、`channel`、`sentiment`、`urgency`、`resolution_status`、`order_related`、`quality_score(0-10)`、`flags`（`complaint_risk / legal_risk / escalate / has_pii` 等）。

---

## 4. Mock 源数据工厂（核心先行项）

### 4.1 设计原则

1. **确定性**：固定随机种子（可传 `--seed`），重复生成结果一致，便于评测对比。
2. **带 ground truth**：每条会话/消息附 `_truth`（scenario、language、sentiment、pii_spans、is_noise、quality_tier），用于自动计算清洗/脱敏/分类指标——这是「mock 数据不只是摆设」的关键。
3. **覆盖矩阵**：场景 × 语言 × 渠道 × 是否有订单 × 是否含 PII × 是否含噪声，保证每一格都有样本。
4. **真实感**：真实多语言模板（母语写法，不是直译腔）、真实平台单号格式、真实产品类目、跨时区时间戳、混合语言、回复引用链、邮件签名。
5. **可回溯**：mock 原始文件落盘 `mock_data/source/*.jsonl`，loader 只读文件入 ODS，保证与真实接入同构（将来换 connector 只换读取端）。

### 4.2 数据集清单

| 文件 | 粒度 | 规模（建议） | 关键字段 |
|---|---|---|---|
| `stores.jsonl` | 店铺 | 3 | store_id, name, marketplaces, currency |
| `products.jsonl` | SKU/Listing | 30–50 | sku, spu, title(multi-lang), category, price_local, currency, cost, weight, stock |
| `customers.jsonl` | 客户 | 150 | customer_hash, country, locale, channel_ids |
| `orders.jsonl` | 订单 | 400–600 | order_id, store, marketplace, currency, items(sku,qty,price), status, created_at |
| `shipments.jsonl` | 物流 | 与订单关联 | tracking_no, carrier, shipped_at, delivered_at, sla_days, status |
| `ad_daily.jsonl` | 广告日表 | 90 天 × 活动 | date, campaign, sku, impressions, clicks, spend, sales |
| `settlements.jsonl` | 结算/费用 | 月度 | order_id, commission, fba_fee, shipping_fee, other_fee |
| `fx_rates.jsonl` | 汇率日表 | 90 天 | date, currency, rate_to_usd |
| `conversations.jsonl` | 线程+消息+truth | 250–400 线程 / 2500–4000 消息 | thread, messages[], truth{scenario, language, sentiment, pii_spans, noise} |
| `reviews.jsonl` | 评价 | 150 | review_id, sku, order_id, rating, text, marketplace, language, date |
| `policies_faq.jsonl` | 非对话知识源 | 30–60 文档 | doc_type(policy/faq/sla/product), title, body, language, marketplace, sku |

### 4.3 会话生成规则

- **渠道模板**：`amazon_message`（短、模板化、常带 order id）、`email`（含引用头、签名、附件占位）、`shopify_chat`（口语、碎片化多条）、`whatsapp`（短句+emoji）、`review`（成段评价）。
- **线程结构**：客户首问 → 客服追问/回复 → 客户补充（夹带 PII/订单号）→ 客服方案 → 客户确认/不满；穿插：机器人自动回复、系统事件、离题闲聊、一次性发 3–5 条短消息、中英混说。
- **噪声注入**：纯 emoji、"ok thanks"、广告加好友、退订回复、自动回复 "We're currently offline"、重复发送。
- **PII 注入**（要能被正则命中，也要有变体）：邮箱、E.164/本地手机号、收货地址（美/德/日格式）、收件人姓名、订单号（`#112-3456789-1234567`、`#10042`）、物流单号（`1Z999AA10123456784`、UPS/FedEx 12 位）、卡号/Luhn 合法测试卡号、IBAN、PayPal 邮箱、IP、带 token 的链接。
- **多语言**：至少 `en / es / de / fr / ja`（可配），混入少量中英夹杂；分类关键词词库同步维护 5 种语言。
- **经营与对话关联**：每条会话 60% 绑定一个真实存在的 mock `order_id`（以 token 形式出现在文本里），便于做「物流延误会话 → 退款率」联动分析。

### 4.4 生成与加载

```
scripts/
  seed_mock_source.py          # 生成 mock_data/source/*.jsonl
  load_mock_source.py          # JSONL → ODS 表（幂等 upsert，记录 pipeline_runs）
```

- 生成器模块化：`backend/app/services/mock_source/{master.py, orders.py, conversations.py, reviews.py, planner.py}`，模板与词表放 `domain/ecom/mock_templates/`。
- 加载器与「真实 connector」实现同一 `SourceConnector` 协议：`fetch() -> Iterator[RawRecord]`，后续接 IMAP/API 只加 adapter。

---

## 5. A 面五段流水线规格

> 原则：每一阶段**输出落库、可重跑、可审计**；记录级状态机
> `raw → cleaned → masked → auto_labeled → in_review → approved | rejected → published → indexed/exported`。
> 每一阶段写 `pipeline_runs`，失败可断点重跑。

### 5.1 ① 清洗 Clean

| 项 | 规则 |
|---|---|
| 文本归一化 | Unicode NFKC、去零宽字符、压缩空白、HTML 实体反转义 |
| 渠道结构剥离 | 邮件引用链（`>`、`On … wrote:`、`-----Original Message-----`）、签名档、模板页脚 |
| 噪声丢弃（记录原因不删原文） | 系统事件、自动回复/OOO、纯表情/附件占位、纯链接、纯 "ok/thanks/好的" 类短回复、垃圾广告（多语言词库） |
| 线程切段 | 按空闲间隔（默认 30 分钟，可配）+ 最大轮数（如 20）+ 主题偏移；合并同角色连续消息；保留 `source_message_ids` |
| 语言识别 | `langdetect`/`fasttext`，短文本回退到线程语言或 LLM；写 `language` + 置信度 |
| 角色映射 | `sender_type → customer / agent`；合并后消息用 `role` 表示 |
| 订单关联 | 从消息中抽取订单号/物流单号（**脱敏前**先抽取）→ 转为 token 关联到 `order_id`，用于追溯与 B 面联动 |

**改造点**：现有 `AdminService.preprocess_session` 语义保留，但要去掉 `@chatroom`、`msg_type` 微信判断、`MIN_TIMESTAMP` 常量（挪配置）；修正时间窗口单位不一致（`admin.py` 中 `window_seconds * 1000` vs `knowledge.py` 直接用秒）——统一为 UTC 时间戳 + 秒。`labeling.py` 的 `clean` 是第二套并行实现，应下线并收敛到 `AdminService` 一条路径。

### 5.2 ② 脱敏 Mask（先于 LLM 标注与向量化）

**识别类型与默认策略**（配置在 `domain/ecom/pii_policy.yml`）：

| 类型 | 示例 | 默认策略 |
|---|---|---|
| `email` | `jane.doe@example.com` | 掩码 `a***@example.com` |
| `phone` | `+1-415-555-0132` / `0151 12345678` | 掩码保留尾 4 位 |
| `address` | 收货地址/邮编 | 整体替换为 `[ADDRESS]` |
| `person_name` | 收件人 | `[NAME]`（可用 NER 辅助） |
| `order_id` | `#112-3456789-1234567` | **tokenize**：`[ORDER:xxxxxxxx]`，保留可关联性 |
| `tracking_no` | `1Z…` | tokenize：`[TRACKING:xxxxxxxx]` |
| `card` / `iban` | Luhn 校验后识别 | 全遮蔽（仅留尾 4） |
| `ip` / `url_token` | | 掩码 |
| `platform_user_id` | buyer id | tokenize |

**实现要点**

- 两阶段：`detect()` 产出 `PiiSpan(raw_start, raw_end, pii_type, strategy, token)`；`render()` 按 span 生成 masked 文本。**原文永不修改**，masked 结果存 `masked_text`/`conversation_json`。
- 多国规则：美国电话/邮编、欧洲 VAT/IBAN、日本地址、平台单号正则；再叠一层可选的 NER/LLM 兜底（仅对规则未命中的高疑片段）。
- **token 映射表**：`PiiToken(token_hash, type, encrypted_value, store_id)`，HMAC key 存配置；保证「同一订单号在不同会话里 token 一致」，同时页面不可反查原文（除非有解密权限）。
- **红线**：外部 LLM 只接收 masked 文本；`staging / labeled / knowledge_chunks / embedding 输入 / 导出文件` 全部只写 masked；`/logs` 不记原文。
- 复核 UI：审核页原文侧高亮 PII span 类型，可手工补漏/取消误判，修改重渲染。
- **评测**：与 mock `_truth.pii_spans` 比对，输出各类型 P/R 与漏检样本清单。

**改造点**：`services/filter.py` 的 `desensitize()` 正则保留思路，但迁到独立 `services/pipeline/mask.py`，补多国规则、span 记录、token 映射；`SALES_VALUABLE_KEYWORDS`、`CHITCHAT_PATTERNS` 等硬编码词库迁到 YAML 并按语言拆文件。

### 5.3 ③ 机器分类标注 Classify

**双层架构：规则层（必跑） + LLM 层（可选，配置启用）**

```
masked_text ──▶ 规则层 (lexicon × 语言, 平台单号/物流/退款等正则, 渠道先验)
                    │ 产出 scenario_candidates, flags, 初步质量分, 置信度
                    ▼
              LLM 层（仅对候选/低置信/多主题片段，或全量）
                    │ 严格 JSON schema + few-shot；temperature=0；schema 校验 + 重试
                    ▼
              merge/仲裁 → 写入 staging: auto_scenario, auto_language, auto_sentiment,
                           auto_quality_score, auto_summary, auto_suggested_answer, confidence, labeler_version
```

| 输出字段 | 说明 |
|---|---|
| `scenario`（主）+ `secondary_scenarios` | 来自 3.3 分类体系 |
| `language` | 清洗阶段结果（LLM 复核） |
| `sentiment` / `urgency` | customer 侧 |
| `quality_score` 0–10 | 可复用价值：信息完整性、是否有明确 solution、是否多轮闭环 |
| `resolution_status` | resolved / unresolved / no_agent_reply |
| `order_related` | 是否含订单/物流 token |
| `flags` | complaint_risk / legal_risk / escalate / duplicate / prompt_injection |
| `auto_summary`, `auto_suggested_answer` | 供审核员参考 |
| `confidence` + `labeler_version(model, prompt_hash, ruleset_version)` | 复现与评测 |

**关键设计**

- **提示词集中管理**：`domain/ecom/prompts/{classify,quality,extract,suggest}.md`，带版本号；prompt 末尾放 few-shot（每种语言每场景 1–2 例）。
- **无 LLM Key 也要能跑**：规则层单独可产出（记为 baseline），LLM 缺席时 `confidence` 降权并全部进入人工审核。
- **置信度路由**：`confidence ≥ 0.85 且规则一致` → 预标为「高置信建议」（可批量审核）；`0.5–0.85` → 普通待审；`<0.5` 或规则冲突 → 高优先待审；明显垃圾/系统 → 直接建议拒绝并留审计。
- **评测闭环**：`scripts/eval_auto_label.py` 对 mock truth 算 scenario 的 micro/macro F1、按语言/渠道的准确率、混淆矩阵；改 prompt/词库后一键回归。
- **人工修正回流**：审核员改过的 case 保存为 `ReviewEvent`，可导出为 few-shot 候选池（筛选后人工确认再入 Prompt）。

**改造点**：`filter.py` 中 `DataFilter.classify_content` + `LLMContentClassifier` 迁移/合并为 `pipeline/classify.py`；`LLMQualityScorer` 的 prompt 换成电商客服版本并纳入版本管理；`admin.py::_auto_classify_block/_auto_quality_score/_extract_qa` 改为调用新分类器。

### 5.4 ④ 人工审核 Review

**队列与优先级**（`staging_conversations` 扩展字段支撑）

- 排序权重：低置信 > 含投诉/法律风险 flag > 含 order token 且高价值场景 > 普通；支持按 scenario / language / channel / marketplace / confidence 区间 / 是否有 PII / 质量分筛选。
- 支持快捷键：通过（A）、拒绝（R，需选原因）、修改后通过（M）。

**审核界面（改造 `LabelingView` + `AdminView`）**

```
┌───────────────────────────────┬───────────────────────────────┐
│ 原文（PII 高亮，不可改）        │ 脱敏后对话（可编辑）             │
│  jane.doe@example.com  [email] │  a***@example.com              │
│  #112-3456...  [order→token]   │  [ORDER:8f3a2c]                │
├───────────────────────────────┴───────────────────────────────┤
│ AI 建议：scenario=return_refund  language=en  quality=8       │
│          sentiment=negative  confidence=0.72  flags=…          │
│ [✓采纳] [改场景 ▾] [改质量 ▾] [备注]  [通过] [拒绝(选原因)]     │
└───────────────────────────────────────────────────────────────┘
```

**审核规则**

- 审核人的修改只写 `human_*` 字段，原始 auto_* 保留（对比分析）；`LabeledSegment` 发布时优先 human。
- **批量通过护栏**：只允许对 `confidence ≥ 阈值 且 无风险 flag` 的项批量通过；其余必须逐条。
- **审计流水**：`review_events(segment_id, reviewer_id, action, before, after, reason, created_at)`，append-only。
- **质检**：按比例抽检双盲复核，计算审核员一致性（Cohen's κ）/纠错率；审核员效率统计（条/小时，通过率）。
- **派生失效**：已发布段被修改/撤回时，标记对应 `knowledge_chunks`/`knowledge_articles` 为 `dirty`，下次重建时重算（防止 RAG 用到旧内容）。
- 待审数据锁定：领取即锁定（`reviewer_id` + 超时释放），避免多人重复审。

**改造点**：合并 `StagingConversation`（admin 路径）与 `LabeledConversation`（labeling 路径）为一套状态机；`/api/labeling/*` 与 `/api/admin/*` 路由重新划分（review 队列、审核动作、统计），前端加 PII 高亮、置信度徽标、筛选器。

### 5.5 ⑤ 消费使用 Use

#### 5.5.1 RAG / 客服 Copilot
- 入库范围：`approved` 的 LabeledSegment（masked）+ 非对话知识源（产品/政策/FAQ/SLA）。
- 检索：向量（多语言 embedding）+ 关键词（`pg_trgm`/全文）+ 元数据过滤（`marketplace / language / scenario / store_id / sku`）；可选 rerank。
- 回答：先识别查询语言 → 用该语言回答；**强制带引用**（来源 segment/doc id 可跳转原审核页）；低相关则明确「无依据」；禁止输出 PII。
- 提供「回复草稿」模式：给定客户消息 → 生成回复草稿 + 引用依据，供坐席确认。
- 反馈：采纳/点踩写入，供评测与知识补全。

#### 5.5.2 知识提炼
- 从 `approved` 段（含多语言）与政策文档提炼 `KnowledgeArticle`：场景、客户说法、推荐回复、要点、适用语言/站点、置信度。
- 沿用现有余弦去重（`Extractor._is_duplicate`）；新增 `language`、`marketplace`、`verified_by`；审核界面支持编辑/下架。

#### 5.5.3 数据集导出
- 过滤：`status=approved` + scenario 集合 + language + quality + 是否高风险 + 日期。
- 去重（相似会话聚类）+ 导出前**零 PII 断言扫描**（正则复扫 + 失败列出命中）。
- 格式：ShareGPT（system prompt 多语言化，按 scenario+language 选择）、Alpaca、OpenAI Chat、JSONL。
- **Manifest**：导出批次 id、筛选条件、条数、语言/场景分布、labeler/prompt 版本、文件 sha256、时间；`dataset_exports` 表记录。
- 可选 train/val/test 切分与合成增强（`data_generator` 改造）。

#### 5.5.4 质量看板（A 面内置）
- 流水线漏斗：raw → cleaned → masked → auto_labeled → reviewed(pass rate) → published。
- 自动标注准确率（对 mock gold / 人工修正计算）；脱敏召回；审核吞吐与纠错率；场景/语言分布；PII 类型分布；LLM 调用次数与耗时。

---

## 6. B 面：经营数仓（轻量 dbt on PostgreSQL）

### 6.1 分层与模型

```
analytics/models/
  staging/        stg_*     读 ODS，改类型/时区/币种字段，一个源表一个模型
  intermediate/   int_*     口径统一：订单行展开、退款归属、汇兑换算、费用归集
  marts/core/     dim_store / dim_marketplace / dim_product(SCD2 版本) / dim_date / dim_currency_rate
                  fct_order_line / fct_shipment / fct_ad_daily / fct_inventory_daily / fct_settlement
  marts/ads/      ads_*     指标宽表（店铺×站点×SKU×日 / 店铺×月）
  marts/cs/       cs_*      客服侧指标（场景占比、解决率、质量分、审核进度） + 与订单/退款关联
```

### 6.2 核心指标口径（先定义清楚再写 SQL，放 `analytics/metrics.yml`）

| 指标 | 口径要点 |
|---|---|
| GMV | 订单行 `qty × unit_price`，按日汇率折 USD；取消/退款单是否扣除另列，不混用 |
| 净销售额 | GMV − 退款 − 折扣 |
| 订单数 / 客单价 | 去重 order_id / 净销售额 ÷ 订单数 |
| 退款率 | 退款订单（或退款行金额）÷ 订单数（金额） |
| 平台佣金 / FBA / 运费 | 来自 `fct_settlement` |
| 毛利 / 毛利率 | 净销售额 − 商品成本 − 平台费用 − 物流费用 − 广告花费 |
| 广告花费 / ACOS / ROAS / TACOS | spend / ad_sales /（spend÷ad_sales）/（spend÷总销售额） |
| 周转天数 / 断货率 | 基于 `fct_inventory_daily`，先 mock 库存日表 |
| 客服侧 | 各 scenario 会话量/占比、未解决率、低质量分占比、差评相关会话数、审核通过率 |

### 6.3 与 A 面的联动分析（mock 可演示）
- `cs_logistics_delay_rate × refund_rate`（按站点/周）：验证「物流延误 → 退款」。
- 某 SKU 相关 `after_sales_quality` 会话激增 vs 评分下降。
- 订单关联 token → 会话；所有跨面关联只用 token/hash，不暴露 PII。

### 6.4 交付形态
- 第一阶段：dbt 模型 + `scripts/run_dw.py`（`dbt build`）→ SQL 指标表。
- 看板：先接 Metabase/Superset 更快；或在现有前端新增「经营看板」页（ECharts/Recharts），走 `/api/analytics/*` 只读接口。

---

## 7. 治理与平台能力

| 主题 | 设计 |
|---|---|
| 多租户/权限 | 所有业务表带 `tenant_id`、`store_id`；角色：`annotator / reviewer / ops / admin`；查询统一经依赖注入过滤（`require_store_scope`） |
| 配置化 | `backend/app/domain/ecom/{taxonomy.yml, pii_policy.yml, pii_patterns.yml, lexicons/{en,es,de,fr,ja}.yml, prompts/*.md, mock_templates/*.json}`；代码里不写死场景/关键词/prompt |
| 运行与血缘 | `pipeline_runs(id, stage, status, params_json, stats_json, started_at, finished_at, error)`；记录级 `stage_status` |
| 数据质量 | 阶段断言：条数守恒（clean 丢弃率上限）、脱敏后零原始 PII、分类字段枚举合法、语言分布突变告警、导出前复扫 |
| 幂等/重放 | 消息幂等键 `(channel, external_id)`；segment 幂等键 `(thread_id, start_ts, end_ts)`；所有 stage 支持按 run/日期重跑 |
| 迁移 | Alembic 接管；`schema_sync.py` 停止新增；旧表一次性迁移脚本（wxid → channel/customer_hash） |
| 安全合规 | 原文不发给外部 LLM；token 加密存储；下载/导出全走服务端鉴权；操作审计；mock 数据本身不含真实个人信息 |
| 可观测 | 结构化日志（不含原文/PII）；关键阶段耗时与 LLM token 用量入库 |

---

## 8. 现有代码改造映射

### 8.1 保留/轻改（底座不动）

| 模块 | 处理 |
|---|---|
| `auth`、`User`、JWT 依赖 | 保留；`role` 扩展 `reviewer/annotator/ops`，加 store 作用域 |
| `services/embedding.py` | 保留；维度改配置（`EMBEDDING_DIM`），提供 reindex 脚本 |
| `services/rag*.py`、`routers/knowledge.py` | 保留主逻辑；检索加 `marketplace/language/scenario` 过滤 + 引用返回 |
| `services/training_data.py`、`routers/export.py` | 保留格式；system prompt 换电商多语言模板；加 manifest 与 PII 断言 |
| `services/tos_service.py`、`materials`（前端 `MaterialView`） | 保留能力；素材分类从 `course/report` 换 `product_image / listing / compliance_cert / logistics_screenshot / brand_asset`；文案换词 |
| `services/quality_scorer.py`、`routers/custom.py` | 换 prompt/分类；`custom` 可保留为手工补充高质量样本 |

### 8.2 重点改造

| 模块 | 改造内容 |
|---|---|
| `models/chat.py` | 按第 3 节重构/新增表与字段；`DataCategory` → `EcomScenario`；新增 `PiiSpan/PiiToken/ReviewEvent/PipelineRun/KnowledgeDocument`；加 `store_id/language/marketplace/channel` |
| `services/etl.py` | 退役微信专用解析；替换为 `connectors/`（`MockFileConnector` 先行，接口同真实 connector）+ `load_mock_source.py` |
| `services/admin.py`、`services/staging_text.py` | 按 5.1/5.3 重写清洗与预标注编排；跑 `pipeline_runs` |
| `services/filter.py` | 拆成 `pipeline/mask.py`（脱敏）+ `pipeline/classify.py`（规则分类）+ 配置化词库 |
| `routers/labeling.py`、`routers/admin.py` | 合并为统一审核队列 API + 动作 API + 统计 API；去掉 `MIN_TIMESTAMP`、`sender_wxid`、硬编码「销售/客户」 |
| `services/knowledge.py` | 去 `@chatroom`/微信字段；支持非对话知识源；检索过滤 |
| `services/extractor.py`、`rag_distiller.py` | 多语言 prompt；产出字段加 language/marketplace；来源改为 LabeledSegment |
| `frontend/src/components/ChatView.tsx` | 仿微信 → 多渠道会话/工单视图：渠道图标、站点/语言/场景徽标、订单卡、客户信息侧栏、PII 高亮 |
| `frontend/src/components/LabelingView.tsx`、`AdminView.tsx` | 审核队列 + 原/净对照 + AI 建议卡 + 批量护栏 + 流水线运行视图 |
| `frontend/src/components/PrimarySidebar.tsx`、`appRoutes.ts`、`App.tsx` | 导航重排：会话工作台 / 审核中心 / 知识库与 Copilot / 知识提炼 / 数据集 / 经营看板 / 系统；文案全面换词 |
| `config.py` | 加 `domain config 路径`、`min_timestamp` 移除、`embedding_dim`、mask key、LLM 模型/开关；微信路径下线 |

### 8.3 下线/延后

- `Student*`、`student_report_binding`、`student_reports.py`、`StudentManagement.tsx`、`routers/students.py`（教育培训专属）；若后续需要「客服坐席管理」，另建轻量 `agents` 表，不复用学生模型。
- `Quiz*`、`QuizView` 延后，可选改造成客服话术抽测。
- 微信语音/`voice_path`、笔刷打码 `mask_service`（如不做图片素材）、`rag-llm` 批量导出中与微信相关的分支。

---

## 9. 目标目录结构（新增/改动）

```
backend/app/
  domain/ecom/                     # 配置与词表（新增）
    taxonomy.yml  pii_policy.yml  pii_patterns.yml
    lexicons/{en,es,de,fr,ja}.yml  prompts/  mock_templates/
  models/
    crm.py  message.py  staging.py  knowledge.py  review.py  pipeline.py  # 或重构 chat.py
  connectors/                      # SourceConnector 协议 + mock file connector
  services/
    mock_source/                   # 源数据工厂（master/orders/conversations/reviews/...）
    pipeline/{clean.py, mask.py, classify.py, evaluate.py, orchestrator.py}
    review/  (队列与审核逻辑)
  routers/{review.py, pipeline.py, analytics.py, ...}
analytics/
  dbt_project.yml  models/{staging,intermediate,marts}  metrics.yml
mock_data/source/*.jsonl           # 生成产物（可 .gitignore，脚本可再生）
scripts/
  seed_mock_source.py  load_mock_source.py
  run_pipeline.py  eval_auto_label.py  build_dw.py  reindex_embeddings.py
frontend/src/components/
  ConversationWorkbench.tsx  ReviewCenter.tsx  PipelineView.tsx  AnalyticsDashboard.tsx ...
tests/
  golden/ (mock 小样本)  test_mask.py  test_classify.py  test_clean.py  test_pipeline_idempotent.py
```

---

## 10. 实施计划与验收标准

| 阶段 | 内容 | 交付 | 验收 |
|---|---|---|---|
| P0 领域基座 | Alembic 接入；新模型/字段；`domain/ecom` 配置；多租户字段 | 迁移脚本、配置、taxonomy | 新库可建；配置改词库不需改代码 |
| P1 Mock 工厂 | 主数据/订单/会话/评价生成 + loader | `seed_mock_source.py` 产出 ~300 线程/5 语言/10+ 场景 | 固定 seed 前后一致；覆盖矩阵每格有样本；带 truth |
| P2 清洗+脱敏 | clean / mask 流水线、PiiSpan/Token、评测脚本 | `run_pipeline.py --stage clean,mask` + `eval` 报告 | 高风险 PII 召回 ≥99%（mock 上）；staging 零原始邮箱/手机/地址/卡号 |
| P3 分类标注 | 规则层 + LLM 层 + 置信度 + 评测 | `--stage classify` + eval | 规则 baseline 可用；LLM 开启后 scenario 准确率达标（可按 mock 调 targets，如 ≥85%）；无 Key 不崩 |
| P4 审核中心 | 统一队列、原/净对照、PII 高亮、审核动作、审计事件、批量护栏、质检统计 | 新 API + `ReviewCenter` | 通过→labeled、拒绝→留原因、修改可追溯；派生失效正确 |
| P5 消费 | RAG 过滤+引用、多语言提炼、导出 manifest+零 PII 断言、A 面看板 | 改造后的问答/提炼/导出 + 看板 | 导出复扫 0 命中；回答 100% 带引用；看板指标与评审一致 |
| P6 B 面 | mock 经营数据 → dbt 分层 → 核心指标 mart → 看板/接口 | `analytics/` + `build_dw.py` + `AnalyticsDashboard` | 指标口径核对通过（GMV/退款/毛利可与明细对账）；A×B 联动图可见 |
| P7 预留 | 真实 connector 接口文档与骨架；调度接入 | `connectors/README` | 新增渠道只需实现接口 |

---

## 11. 待确认事项

1. 多语言范围：`en / es / de / fr / ja` 是否合适？是否需要加 `pt / it / ar`？
2. LLM 可用性：现在是否已配 DeepSeek/Ark Key？规则层 baseline 必须独立可用（默认按此设计）。
3. B 面载体：先 dbt-postgres + SQL/接口，还是直接上 Metabase/Superset？前端是否要自建「经营看板」页？
4. 旧数据：现有 `aiwxchat` 库/微信表是否需要迁移兼容，还是直接按新 schema 重建？
5. 学员/考核模块：直接删除，还是保留为「客服坐席培训考核」？
