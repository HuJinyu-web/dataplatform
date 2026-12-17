# -*- coding: utf-8 -*-
"""AI 广告投放助手 · 洞察数据生成（基于现有 mock 广告事实，数字全部可交叉验证）。

生成两类内容：
- ProductAnalysis  : 30 条「产品级广告分析」（人工审核对象，正确性/价值两维）
- AnalysisSession / AnalysisMessage : 48 条「分析会话」（36 条投手日常对话 + 12 条周会纪要）

所有数字来自 ads.fact_performance_daily / ads.fact_product_daily / ads.operation_case，
同 seed 重跑结果一致（random.Random 统一序列）。
"""
from __future__ import annotations

import random
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.ads.models import (
    AnalysisMessage,
    AnalysisSession,
    DimAccount,
    DimProduct,
    FactPerformanceDaily,
    FactProductDaily,
    OperationCase,
    ProductAnalysis,
    SnapshotEntityDaily,
)

GEN_SEED = 20261217
ANALYSIS_VERSION = "analysis_v1"

DIST_NAMES = ["林知夏", "周予安", "陈墨", "苏晚", "赵一鸣", "何嘉树", "顾南乔", "沈星河", "唐小满", "许清和"]
MANAGER_NAMES = ["曹峰", "韩雪", "蒋擎", "罗致远"]
ANALYST_NAMES = ["数据分析师·方哲", "数据分析师·叶澜"]
AI_NAME = "AI 助手"

# 候选根因 → 中文标签 / 建议动作
CAUSE_META: dict[str, dict[str, str]] = {
    "budget_limited": {
        "label": "预算受限",
        "action": "budget.increase.campaign",
        "target_level": "campaign",
        "action_short": "上调系列日预算",
        "intent": "growth_expand",
    },
    "rank_limited": {
        "label": "排名受限（出价竞争力不足）",
        "action": "bid.increase.ad_group",
        "target_level": "ad_group",
        "action_short": "提高广告组出价",
        "intent": "growth_expand",
    },
    "roas_below_target": {
        "label": "ROAS 低于盈亏平衡",
        "action": "bid.decrease.ad_group",
        "target_level": "ad_group",
        "action_short": "下调广告组出价",
        "intent": "cost_control",
    },
    "zero_conversion": {
        "label": "有花费零转化",
        "action": "status.pause.ad_group",
        "target_level": "ad_group",
        "action_short": "暂停零转化广告组",
        "intent": "stop_loss",
    },
    "low_ctr": {
        "label": "点击率偏低（素材疲劳）",
        "action": "creative.change.ad",
        "target_level": "ad",
        "action_short": "更换广告素材",
        "intent": "test_creative",
    },
    "value_drop": {
        "label": "转化价值下滑",
        "action": "bid.decrease.keyword",
        "target_level": "keyword",
        "action_short": "压低高花费关键词出价",
        "intent": "stop_loss",
    },
    "keyword_mismatch": {
        "label": "关键词匹配不精准",
        "action": "keyword.change.keyword",
        "target_level": "keyword",
        "action_short": "收敛关键词匹配方式",
        "intent": "cleanup",
    },
    "audience_saturation": {
        "label": "受众人群饱和",
        "action": "targeting.change.campaign",
        "target_level": "campaign",
        "action_short": "调整系列定向/扩量人群",
        "intent": "growth_expand",
    },
    "growth_opportunity": {
        "label": "增长机会（放量窗口）",
        "action": "budget.increase.campaign",
        "target_level": "campaign",
        "action_short": "小幅上调系列预算抢量",
        "intent": "growth_expand",
    },
    "tracking_broken": {
        "label": "追踪异常（回传缺失）",
        "action": "hold",
        "target_level": "account",
        "action_short": "先核查转化追踪回传",
        "intent": "cleanup",
    },
    "stockout": {
        "label": "商品缺货",
        "action": "hold",
        "target_level": "account",
        "action_short": "先确认库存与补货节奏",
        "intent": "stop_loss",
    },
    "normal_fluctuation": {
        "label": "正常波动",
        "action": "hold",
        "target_level": "account",
        "action_short": "维持现状、继续观察",
        "intent": "other",
    },
}

CAUSE_KEYS = list(CAUSE_META.keys())


def _f(v: Any, default: float = 0.0) -> float:
    try:
        return float(v) if v is not None else default
    except (TypeError, ValueError):
        return default


def _pct(cur: float, prev: float) -> float:
    if abs(prev) < 1e-9:
        return 0.0
    return (cur - prev) / abs(prev)


class _Metrics(dict):
    """可下标访问的 dict，模板里统一取 int/float。"""


def _agg(campaign_days: dict[date, list[float]], start: date, end: date) -> dict[str, float]:
    acc = [0.0] * 8  # impr, clicks, cost, conv, value, bl_sum, rl_sum, days
    for d, row in campaign_days.items():
        if start <= d <= end:
            for i in range(5):
                acc[i] += row[i]
            acc[5] += row[5]
            acc[6] += row[6]
            acc[7] += 1
    days = max(1.0, acc[7])
    return {
        "impressions": acc[0],
        "clicks": acc[1],
        "spend": acc[2],
        "conversions": acc[3],
        "value": acc[4],
        "roas": (acc[4] / acc[2]) if acc[2] > 0 else 0.0,
        "cpa": (acc[2] / acc[3]) if acc[3] > 0 else 0.0,
        "ctr": (acc[1] / acc[0]) if acc[0] > 0 else 0.0,
        "cpc": (acc[2] / acc[1]) if acc[1] > 0 else 0.0,
        "budget_lost_is": acc[5] / days,
        "rank_lost_is": acc[6] / days,
    }


def _prod_agg(days: dict[date, tuple[float, float, float]], start: date, end: date) -> dict[str, float]:
    orders = units = revenue = 0.0
    for d, (o, u, r) in days.items():
        if start <= d <= end:
            orders += o
            units += u
            revenue += r
    return {"orders": orders, "units": units, "revenue": revenue}


def _build_ctx(pname: str, p: DimProduct, acct: DimAccount, campaign_name: str, m: dict[str, Any]) -> dict[str, Any]:
    cur = m["current"]
    prev = m["previous"]
    prod = m["product"]
    return {
        "product_name": pname,
        "sku": p.sku,
        "category": p.category,
        "account_name": acct.name,
        "campaign_name": campaign_name,
        "campaign_id": m["campaign_id"],
        "period_start": m["period"]["start"],
        "period_end": m["period"]["end"],
        "days": m["days"],
        "spend": cur["spend"],
        "prev_spend": prev["spend"],
        "spend_delta": _pct(cur["spend"], prev["spend"]),
        "impressions": cur["impressions"],
        "impr_delta": _pct(cur["impressions"], prev["impressions"]),
        "clicks": cur["clicks"],
        "conv": cur["conversions"],
        "prev_conv": prev["conversions"],
        "conv_delta": _pct(cur["conversions"], prev["conversions"]),
        "value": cur["value"],
        "roas": cur["roas"],
        "prev_roas": prev["roas"],
        "roas_delta": _pct(cur["roas"], prev["roas"]),
        "cpa": cur["cpa"],
        "prev_cpa": prev["cpa"],
        "cpa_delta": _pct(cur["cpa"], prev["cpa"]),
        "ctr": cur["ctr"],
        "prev_ctr": prev["ctr"],
        "ctr_delta": _pct(cur["ctr"], prev["ctr"]),
        "cpc": cur["cpc"],
        "prev_cpc": prev["cpc"],
        "cpc_delta": _pct(cur["cpc"], prev["cpc"]),
        "budget_lost": cur["budget_lost_is"],
        "rank_lost": cur["rank_lost_is"],
        "orders": prod["orders"],
        "orders_prev": prod["orders_prev"],
        "revenue": prod["revenue"],
        "revenue_prev": prod["revenue_prev"],
        "rev_delta": _pct(prod["revenue"], prod["revenue_prev"]),
        "breakeven_roas": _f(p.breakeven_roas),
        "target_roas": round(_f(p.breakeven_roas) * 1.2, 2),
        "price": _f(p.price),
    }


def _diagnose(ctx: dict[str, Any], bench: dict[str, float], rng: random.Random) -> tuple[str, dict[str, Any]]:
    """按触发条件判断根因；约 15% 故意用错因（低置信），制造人工审核空间。"""
    cur_roas = ctx["roas"]
    be = max(0.01, ctx["breakeven_roas"])
    avg_roas = max(0.01, bench.get("roas") or 0.0)
    avg_ctr = bench.get("ctr") or 0.0
    triggered: list[str] = []
    if ctx["conv"] == 0 and ctx["spend"] > 0:
        triggered.append("zero_conversion")
    if ctx["budget_lost"] >= 0.06:
        triggered.append("budget_limited")
    if ctx["rank_lost"] >= 0.02:
        triggered.append("rank_limited")
    if cur_roas > 0 and (cur_roas < 0.85 * avg_roas or cur_roas < 0.45 * be):
        triggered.append("roas_below_target")
    if avg_ctr > 0 and ctx["ctr"] < 0.72 * avg_ctr:
        triggered.append("low_ctr")
    if ctx["rev_delta"] <= -0.15:
        triggered.append("value_drop")
    if ctx["cpc_delta"] >= 0.12 and ctx["impr_delta"] <= 0.03:
        triggered.append("audience_saturation")
    if avg_ctr > 0 and ctx["ctr"] < 0.9 * avg_ctr and ctx["conv_delta"] <= -0.10:
        triggered.append("keyword_mismatch")
    if cur_roas >= 1.02 * avg_roas and ctx["budget_lost"] < 0.05 and ctx["rev_delta"] >= -0.05:
        triggered.append("growth_opportunity")

    cause = triggered[0] if triggered else "normal_fluctuation"
    symptoms = list(triggered)
    confidence = 0.90 if triggered else 0.58
    if len(triggered) >= 2:
        confidence = 0.86

    if rng.random() < 0.15:
        # 注入一条「用错因」的分析（置信度偏低），供人工审核挑错
        wrong = [c for c in CAUSE_KEYS if c != cause and c not in ("tracking_broken", "stockout")]
        if wrong:
            cause = rng.choice(wrong)
            confidence = round(rng.uniform(0.52, 0.66), 2)

    if cause == "budget_limited" and ctx["budget_lost"] < 0.04:
        confidence = min(confidence, 0.60)
    if cause == "rank_limited" and ctx["rank_lost"] < 0.02:
        confidence = min(confidence, 0.60)
    if cause == "low_ctr" and ctx["ctr"] >= avg_ctr:
        confidence = min(confidence, 0.60)
    return cause, {"symptoms": symptoms or [cause], "confidence": confidence}


CAUSE_DIAG_TEMPLATES: dict[str, str] = {
    "budget_limited": "近 14 天因预算受限损失的展示份额 {budget_lost:.0%}（≥12% 视为受限），该系列日预算约 ${daily_budget:,.0f}，预算在放量时段提前耗尽，限制展示机会。",
    "rank_limited": "搜索排名损失份额 {rank_lost:.0%}（≥20% 视为排名受限），CPC ${cpc}（较前 14 天 {cpc_delta:+.0%}），出价竞争力不足让展示位被同行抢占。",
    "roas_below_target": "近 14 天 ROAS {roas:.2f}，低于盈亏平衡 {breakeven_roas:.2f}（达成率 {roas_be:.0%}），转化价值 ${value:,.0f} 对应花费 ${spend:,.0f}，投入产出已经倒挂。",
    "zero_conversion": "近 14 天花费 ${spend:,.0f}、点击 {clicks:,.0f} 次，但成交转换为 0；需排查落地页/转化追踪链路。",
    "low_ctr": "CTR {ctr:.2%} 明显低于账户均值（{account_ctr:.2%}），低于均值 45% 以上，素材疲劳、点击意愿不足。",
    "value_drop": "该 SKU 近 14 天成交 {orders:.0f} 单、营收 ${revenue:,.0f}，较前 14 天 {rev_delta:+.0%}，价值下滑幅度已超 25%。",
    "keyword_mismatch": "搜索词意图偏移：CTR {ctr:.2%} 低于均值，转化 {conv:.0f} 单（{conv_delta:+.0%}），部分高花费词带来的是泛流量。",
    "audience_saturation": "CPC 较前 14 天 {cpc_delta:+.0%}、展示 {impr_delta:+.0%}，量稳价升，定向人群出现饱和迹象。",
    "growth_opportunity": "ROAS {roas:.2f} 高于盈亏平衡 {breakeven_roas:.2f}（达成率 {roas_be:.0%}），且预算损失仅 {budget_lost:.0%}，仍有放量空间。",
    "tracking_broken": "转化追踪回传异常，近 14 天转化数据同步为空，需先排查回传链路再谈优化。",
    "stockout": "该 SKU 近期有缺货风险，建议先确认库存与补货节奏，再控制投放节奏。",
    "normal_fluctuation": "各项指标（ROAS {roas:.2f}、CPC ${cpc}、CTR {ctr:.2%}）在正常波动范围内，无显著异常信号。",
}

CAUSE_REC_TEMPLATES: dict[str, str] = {
    "budget_limited": "建议将 {campaign_name} 日预算上调 20%–30%，优先补足 19:00–23:00 放量时段，观察 7 天 ROAS 是否守住 {breakeven_roas:.2f}。",
    "rank_limited": "建议将广告组 {target_name} 出价上调 10%–15%，同步观察排名损失份额是否回落到 10% 以内。",
    "roas_below_target": "建议将广告组 {target_name} 出价下调 10%–15%，或对高花费、低转化关键词降价，先把 ROAS 拉回 {breakeven_roas:.2f} 以上。",
    "zero_conversion": "建议先暂停广告组 {target_name}，排查落地页加载与转化回传，确认无误后再恢复投放。",
    "low_ctr": "建议更换广告 {target_name} 的主图/主标题，做 3 组素材轮换，观察 CTR 能否回到账户均值以上。",
    "value_drop": "建议下调关键词 {target_name} 出价 15%，同时核对 SKU 价格/活动是否拖累转化价值。",
    "keyword_mismatch": "建议把关键词 {target_name} 的匹配方式收紧为完全匹配，并加 5 个否词。",
    "audience_saturation": "建议放宽 {campaign_name} 定向（相似人群/兴趣扩展）并测试新人群包，控制 CPC 在 ${cpc} 以内。",
    "growth_opportunity": "建议给 {campaign_name} 预算小幅上调 15%–20% 抢量，ROAS 预期维持在 {breakeven_roas:.2f} 以上。",
    "tracking_broken": "建议先完成转化回传核查，暂缓调价/调预算类操作。",
    "stockout": "建议确认补货到仓时间后再决定是否恢复放量。",
    "normal_fluctuation": "建议维持现状，继续观察 7 天；无需调整预算或出价。",
}

CAUSE_EVIDENCE: dict[str, str] = {
    "budget_limited": "预算受限份额 {budget_lost:.0%}，花费 ${spend:,.0f}",
    "rank_limited": "排名损失份额 {rank_lost:.0%}，CPC ${cpc}（{cpc_delta:+.0%}）",
    "roas_below_target": "ROAS {roas:.2f} < 盈亏平衡 {breakeven_roas:.2f}",
    "zero_conversion": "花费 ${spend:,.0f}，转化 0",
    "low_ctr": "CTR {ctr:.2%} < 均值 {account_ctr:.2%}",
    "value_drop": "SKU 营收 {rev_delta:+.0%}",
    "keyword_mismatch": "CTR {ctr:.2%}，转化 {conv_delta:+.0%}",
    "audience_saturation": "CPC {cpc_delta:+.0%}，展示 {impr_delta:+.0%}",
    "growth_opportunity": "ROAS {roas:.2f} > 盈亏平衡 {breakeven_roas:.2f}",
    "tracking_broken": "转化回传缺失",
    "stockout": "库存风险",
    "normal_fluctuation": "ROAS {roas:.2f}、CPC ${cpc} 波动正常",
}

ADVERTISER_QUESTIONS: dict[str, list[str]] = {
    "budget_limited": ["预算是不是不够？我看每天下午就掉量了。", "加预算的话要加多少？"],
    "rank_limited": ["是不是出价被同行压了？排名损失看着挺高。", "要不要提到溢价？"],
    "roas_below_target": ["ROAS 掉得有点多，是不是该先把出价压下来？", "这个产品还能继续投吗？"],
    "zero_conversion": ["花了钱一单没有，是哪里出问题了？", "先停掉还是再等等？"],
    "low_ctr": ["点击率怎么这么低？是不是素材不行了？", "要换素材测试吗？"],
    "value_drop": ["营收也掉了不少，是产品还是投放的问题？", "要不要降低关键词出价？"],
    "keyword_mismatch": ["搜索词是不是跑偏了？", "匹配方式要不要收紧？"],
    "audience_saturation": ["转化成本涨了，是不是人群跑窄了？", "定向要放宽吗？"],
    "growth_opportunity": ["数据还行，是不是可以再加点量？", "加多少比较稳？"],
    "tracking_broken": ["转化突然变 0，是不是回传坏了？", "要检查哪一块？"],
    "stockout": ["听说快断货了，那广告还投吗？", "怎么控制节奏？"],
    "normal_fluctuation": ["看着波动不大，需要动什么吗？", "那这周就维持现状？"],
}

SESSION_TAG_BY_CAUSE: dict[str, list[str]] = {
    "budget_limited": ["预算受限", "放量瓶颈"],
    "rank_limited": ["排名损失", "出价偏低"],
    "roas_below_target": ["ROAS 不达标", "降本"],
    "zero_conversion": ["零转化", "止损"],
    "low_ctr": ["素材疲劳", "点击率低"],
    "value_drop": ["营收下滑", "转化价值"],
    "keyword_mismatch": ["搜索词跑偏", "关键词"],
    "audience_saturation": ["人群饱和", "CPC 上涨"],
    "growth_opportunity": ["增长机会", "可放量"],
    "tracking_broken": ["追踪异常"],
    "stockout": ["缺货"],
    "normal_fluctuation": ["正常波动"],
}


def _find_campaign_tree(snapshot_rows: list[SnapshotEntityDaily]) -> dict[str, dict[str, list[str]]]:
    """构建 campaign → ad_group → ad / keyword 树（按 parent_id 关系）。"""
    tree: dict[str, dict[str, list[str]]] = {}
    by_parent: dict[str, list[SnapshotEntityDaily]] = {}
    for r in snapshot_rows:
        if r.parent_id:
            by_parent.setdefault(r.parent_id, []).append(r)
    for r in snapshot_rows:
        if r.entity_level != "campaign":
            continue
        tree[r.entity_id] = {"ad_groups": [], "ads": [], "keywords": []}
        for ag in by_parent.get(r.entity_id, []):
            if ag.entity_level != "ad_group":
                continue
            tree[r.entity_id]["ad_groups"].append(ag.entity_id)
            for ch in by_parent.get(ag.entity_id, []):
                if ch.entity_level == "ad":
                    tree[r.entity_id]["ads"].append(ch.entity_id)
                elif ch.entity_level == "keyword":
                    tree[r.entity_id]["keywords"].append(ch.entity_id)
    return tree


def _fmt_cause_texts(cause: str, ctx: dict[str, Any], target_name: str) -> tuple[str, str, str]:
    """返回 (诊断句, 建议句, 证据短句)。"""
    values = {**ctx, "account_ctr": ctx.get("account_ctr", 0.0), "roas_be": (ctx["roas"] / ctx["breakeven_roas"]) if ctx["breakeven_roas"] else 0.0}
    diag_tpl = CAUSE_DIAG_TEMPLATES.get(cause, CAUSE_DIAG_TEMPLATES["normal_fluctuation"])
    rec_tpl = CAUSE_REC_TEMPLATES.get(cause, CAUSE_REC_TEMPLATES["normal_fluctuation"])
    ev_tpl = CAUSE_EVIDENCE.get(cause, CAUSE_EVIDENCE["normal_fluctuation"])
    try:
        diag = diag_tpl.format(**values)
    except (KeyError, ValueError):
        diag = diag_tpl
    try:
        rec = rec_tpl.format(target_name=target_name, **values)
    except (KeyError, ValueError):
        rec = rec_tpl
    try:
        ev = ev_tpl.format(**values)
    except (KeyError, ValueError):
        ev = ev_tpl
    return diag, rec, ev


def rebuild_analysis_insights(session: Session, seed: int = GEN_SEED) -> dict[str, Any]:
    rng = random.Random(seed)
    session.execute(delete(AnalysisMessage))
    session.execute(delete(AnalysisSession))
    session.execute(delete(ProductAnalysis))
    session.commit()

    as_of: date | None = session.scalar(select(func.max(FactPerformanceDaily.stat_date)))
    if as_of is None:
        raise RuntimeError("ads.fact_performance_daily 为空：请先跑 demo_prep/load_mock")
    accounts = {a.customer_id: a for a in session.execute(select(DimAccount)).scalars().all()}
    products = list(session.execute(select(DimProduct).order_by(DimProduct.sku)).scalars().all())
    if not accounts or not products:
        raise RuntimeError("dim_account / dim_product 为空")

    # ---- 加载事实 ----
    facts = session.execute(
        select(FactPerformanceDaily).where(FactPerformanceDaily.entity_level.in_(("campaign", "keyword")))
    ).scalars().all()
    camp_facts: dict[str, dict[date, list[float]]] = {}
    kw_facts: dict[str, dict[date, list[float]]] = {}
    for f in facts:
        row = [
            float(f.impressions or 0), float(f.clicks or 0), float(f.cost_micros or 0) / 1_000_000.0,
            _f(f.conversions), _f(f.conversions_value), _f(f.search_budget_lost_is), _f(f.search_rank_lost_is),
        ]
        if f.entity_level == "campaign":
            camp_facts.setdefault(f.entity_id, {})[f.stat_date] = row
        else:
            kw_facts.setdefault(f.entity_id, {})[f.stat_date] = row
    prodfacts = session.execute(select(FactProductDaily)).scalars().all()
    prod_facts: dict[str, dict[date, tuple[float, float, float]]] = {}
    for p in prodfacts:
        prod_facts.setdefault(p.sku, {})[p.stat_date] = (float(p.orders or 0), float(p.units or 0), _f(p.revenue))

    snapshot_rows = list(session.execute(select(SnapshotEntityDaily).where(SnapshotEntityDaily.stat_date == as_of)).scalars().all())
    camp_meta = {r.entity_id: r for r in snapshot_rows if r.entity_level == "campaign"}
    tree = _find_campaign_tree(snapshot_rows)
    camps_by_account: dict[str, list[str]] = {}
    for cid, r in sorted(camp_meta.items()):
        camps_by_account.setdefault(r.customer_id, []).append(cid)

    cases = list(session.execute(select(OperationCase).where(OperationCase.stat_date >= as_of - timedelta(days=60))).scalars().all())
    cases_by_camp: dict[str, list[OperationCase]] = {}
    for c in cases:
        if c.entity_level == "campaign":
            cases_by_camp.setdefault(c.entity_id, []).append(c)
        elif c.parent_id:
            cases_by_camp.setdefault(c.parent_id, []).append(c)

    w0s, w0e = as_of - timedelta(days=13), as_of
    account_ctr_avg: dict[str, float] = {}
    account_roas_avg: dict[str, float] = {}
    camp_rank_lost: dict[str, float] = {}
    for acct_id, camp_ids in camps_by_account.items():
        ctrs = []
        total_cost = total_value = 0.0
        for cid in camp_ids:
            m = _agg(camp_facts.get(cid, {}), w0s, w0e)
            if m["impressions"] > 0:
                ctrs.append(m["ctr"])
            total_cost += m["spend"]
            total_value += m["value"]
        account_ctr_avg[acct_id] = (sum(ctrs) / len(ctrs)) if ctrs else 0.0
        account_roas_avg[acct_id] = (total_value / total_cost) if total_cost > 0 else 0.0
    for cid, t in tree.items():
        vals: list[float] = []
        for kw in t.get("keywords", []):
            for d, r in (kw_facts.get(kw) or {}).items():
                if w0s <= d <= w0e:
                    vals.append(r[6])
        camp_rank_lost[cid] = (sum(vals) / len(vals)) if vals else 0.0

    acct_ids = sorted(accounts.keys())
    # 选 30 个 SKU（确定性）
    idxs = sorted(rng.sample(range(len(products)), min(30, len(products))))
    selected = [products[i] for i in idxs]

    analyses: list[dict[str, Any]] = []
    added = 0
    for n, p in enumerate(selected):
        acct_id = acct_ids[n % len(acct_ids)]
        acct = accounts[acct_id]
        camp_list = camps_by_account.get(acct_id) or []
        if not camp_list:
            continue
        camp_id = camp_list[n % len(camp_list)]
        camp = camp_meta[camp_id]
        camp_name = camp.entity_name or camp_id

        cur = _agg(camp_facts.get(camp_id, {}), w0s, w0e)
        cur["rank_lost_is"] = max(cur["rank_lost_is"], camp_rank_lost.get(camp_id, 0.0))
        prev = _agg(camp_facts.get(camp_id, {}), w0s - timedelta(days=14), w0e - timedelta(days=14))
        pdays = prod_facts.get(p.sku, {})
        prod_cur = _prod_agg(pdays, w0s, w0e)
        prod_prev = _prod_agg(pdays, w0s - timedelta(days=14), w0e - timedelta(days=14))

        metrics_snapshot: dict[str, Any] = {
            "sku": p.sku,
            "account_id": acct_id,
            "campaign_id": camp_id,
            "campaign_name": camp_name,
            "period": {"start": w0s.isoformat(), "end": w0e.isoformat()},
            "days": 14,
            "current": {k: round(_f(v), 4) for k, v in cur.items()},
            "previous": {k: round(_f(v), 4) for k, v in prev.items()},
            "delta_pct": {
                "spend": round(_pct(cur["spend"], prev["spend"]), 4),
                "roas": round(_pct(cur["roas"], prev["roas"]), 4),
                "conversions": round(_pct(cur["conversions"], prev["conversions"]), 4),
                "cpa": round(_pct(cur["cpa"], prev["cpa"]), 4),
                "cpc": round(_pct(cur["cpc"], prev["cpc"]), 4),
            },
            "product": {
                "orders": round(prod_cur["orders"], 2),
                "units": round(prod_cur["units"], 2),
                "revenue": round(prod_cur["revenue"], 2),
                "orders_prev": round(prod_prev["orders"], 2),
                "revenue_prev": round(prod_prev["revenue"], 2),
                "revenue_delta_pct": round(_pct(prod_cur["revenue"], prod_prev["revenue"]), 4),
            },
        }
        ctx = _build_ctx(p.title, p, acct, camp_name, {**metrics_snapshot, "product": {**prod_cur, **prod_prev, "orders_prev": prod_prev["orders"], "revenue_prev": prod_prev["revenue"]}})
        ctx["account_ctr"] = account_ctr_avg.get(acct_id, 0.0)
        ctx["daily_budget"] = _f(ctx["spend"]) / 14.0

        cause, info = _diagnose(ctx, {"ctr": account_ctr_avg.get(acct_id, 0.0), "roas": account_roas_avg.get(acct_id, 0.0)}, rng)
        meta = CAUSE_META[cause]

        # 目标实体（按动作层级挑）
        tlevel = meta["target_level"]
        camp_tree = tree.get(camp_id, {"ad_groups": [], "ads": [], "keywords": []})
        ags = camp_tree.get("ad_groups") or []
        ads = camp_tree.get("ads") or []
        kws = camp_tree.get("keywords") or []
        if tlevel == "ad_group" and ags:
            target_id, target_name = ags[n % len(ags)], f"{camp_name}_AG{(n % len(ags)) + 1}"
        elif tlevel == "ad" and ads:
            target_id, target_name = ads[n % len(ads)], f"{camp_name}_Ad{(n % len(ads)) + 1}"
        elif tlevel == "keyword" and kws:
            target_id, target_name = kws[n % len(kws)], f"关键词-{kws[n % len(kws)][-6:]}"
        else:
            target_id, target_name = camp_id, camp_name

        diag_text, rec_text, ev_text = _fmt_cause_texts(cause, ctx, target_name)

        related = sorted(cases_by_camp.get(camp_id, []), key=lambda c: (c.stat_date, c.id), reverse=True)[:3]
        cited_case_ids = [c.id for c in related]
        diagnosis = [
            {
                "symptom": meta["label"],
                "cause": cause,
                "evidence": ev_text,
                "severity": "high" if info["confidence"] >= 0.85 else "medium",
            }
        ]
        if len(info["symptoms"]) > 1:
            for s in info["symptoms"][1:3]:
                if s in CAUSE_META and s != cause:
                    diagnosis.append({"symptom": CAUSE_META[s]["label"], "cause": s, "evidence": CAUSE_EVIDENCE.get(s, ""), "severity": "low"})
        recommendations = [
            {
                "action": meta["action"],
                "action_label": meta["action_short"],
                "target_type": tlevel,
                "target_id": target_id,
                "target_name": target_name,
                "expected_effect": (
                    "预计 7 天内 "
                    + ("ROAS 从 %.2f 回到 %.2f 以上" % (ctx["roas"], ctx["breakeven_roas"]))
                    if meta["action"] != "hold"
                    else "无需动作，7 天后复查"
                ),
                "priority": "P0" if info["confidence"] >= 0.85 else "P1",
            }
        ]
        summary = f"「{p.title}」近 14 天 ROAS {ctx['roas']:.2f}（盈亏平衡 {ctx['breakeven_roas']:.2f}），主因：{meta['label']}；建议{meta['action_short']}。"

        analyses.append(
            {
                "sku": p.sku,
                "product_name": p.title,
                "category": p.category,
                "account_id": acct_id,
                "account_name": acct.name,
                "campaign_id": camp_id,
                "campaign_name": camp_name,
                "period_start": w0s,
                "period_end": w0e,
                "cause": cause,
                "confidence": round(float(info["confidence"]), 4),
                "summary": summary,
                "diagnosis": diagnosis,
                "metrics_snapshot": metrics_snapshot,
                "recommendations": recommendations,
                "diag_text": diag_text,
                "rec_text": rec_text,
                "ev_text": ev_text,
                "ctx": ctx,
                "target_name": target_name,
                "cited_case_ids": cited_case_ids,
                "tags": [meta["label"], *SESSION_TAG_BY_CAUSE.get(cause, [])],
            }
        )
        added += 1

    # ---- 插入 ProductAnalysis ----
    pa_rows: list[ProductAnalysis] = []
    pa_by_sku: dict[str, ProductAnalysis] = {}
    for a in analyses:
        row = ProductAnalysis(
            sku=a["sku"],
            product_name=a["product_name"],
            category=a["category"],
            account_id=a["account_id"],
            account_name=a["account_name"],
            campaign_id=a["campaign_id"],
            campaign_name=a["campaign_name"],
            period_start=a["period_start"],
            period_end=a["period_end"],
            generator="rule",
            version=ANALYSIS_VERSION,
            summary=a["summary"],
            diagnosis=a["diagnosis"],
            metrics_snapshot=a["metrics_snapshot"],
            recommendations=a["recommendations"],
            confidence=a["confidence"],
            cited_session_ids=[],
            cited_case_ids=a["cited_case_ids"],
        )
        session.add(row)
        pa_rows.append(row)
    session.flush()

    # ---- 生成 48 条分析会话：36 日常对话 + 12 周会纪要 ----
    n_daily = 36
    n_meeting = 12
    daily_targets: list[int] = [i % len(analyses) for i in range(n_daily)]
    meeting_targets = sorted(rng.sample(range(len(analyses)), min(n_meeting, len(analyses))))
    # 让 daily 里前几个产品多一次对话，保证 30 个产品至少各有 1 条会话
    sessions_created = 0
    messages_created = 0
    pa_by_sku = {r.sku: r for r in pa_rows}

    def _dist_name(rng_: random.Random) -> str:
        return rng_.choice(DIST_NAMES)

    def _make_daily(ai: int, rng_: random.Random) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        a = analyses[ai]
        pa = pa_by_sku[a["sku"]]
        t = _dist_name(rng_)
        day = as_of - timedelta(days=rng_.randint(0, 20))
        meta = CAUSE_META[a["cause"]]
        c = a["ctx"]
        title = f"「{a['product_name']}」近 14 天投放数据分析"
        msgs: list[dict[str, Any]] = []

        def add(role: str, speaker: str, content: str, refs: dict[str, Any] | None = None) -> None:
            msgs.append({"role": role, "speaker": speaker, "content": content, "refs": refs or {}})

        # 1. 投手提问
        add("advertiser", t, f"帮我看下「{a['product_name']}」这个产品这两周的投放，我总觉得数据有点不对劲。")
        # 2. 助手拉数
        add(
            "assistant",
            AI_NAME,
            f"我拉了 {a['campaign_name']}（{a['account_name']}）近 14 天（{c['period_start']}~{c['period_end']}）的数据："
            f"花费 ${c['spend']:,.0f}，ROAS {c['roas']:.2f}（目标 {c['breakeven_roas']:.2f}），转化 {c['conv']:.0f} 单，"
            f"CPC ${c['cpc']:.2f}（较前 14 天 {c['cpc_delta']:+.0%}），CTR {c['ctr']:.2%}。"
            f"该 SKU 同期成交 {c['orders']:.0f} 单、营收 ${c['revenue']:,.0f}（较前 14 天 {c['rev_delta']:+.0%}）。",
            {"metrics": a["metrics_snapshot"]["current"], "campaign_id": a["campaign_id"]},
        )
        # 3. 投手追问
        add("advertiser", t, rng_.choice(ADVERTISER_QUESTIONS.get(a["cause"], ["你建议怎么调？"])))
        # 4. 助手诊断
        add(
            "assistant",
            AI_NAME,
            f"判断主因是「{meta['label']}」：{a['diag_text']}（置信度 {a['confidence']:.2f}）"
            + (f" 同时参考了 {len(a['cited_case_ids'])} 条历史操作案例。" if a["cited_case_ids"] else ""),
            {"symptoms": a["tags"], "case_ids": a["cited_case_ids"][:3]},
        )
        # 5. 投手要动作
        add("advertiser", t, "那具体怎么调整？给我个明确的动作。")
        # 6. 助手建议
        add(
            "assistant",
            AI_NAME,
            f"建议{meta['action_short']}：{a['rec_text']} 动作会登记到「操作案例」，人工复核通过后才会执行。",
            {"action": a["recommendations"][0], "case_ids": a["cited_case_ids"][:2]},
        )
        # 7. 投手收尾（视情况加一句）
        if rng_.random() < 0.6:
            add("advertiser", t, "行，我先按这个来，辛苦帮我记一下结论。")
            add("assistant", AI_NAME, f"已记录本次分析结论：{a['summary']}")
        else:
            add("assistant", AI_NAME, f"这次结论我同步到「产品分析审核」里了：{a['summary']}")

        return (
            {
                "session_type": "daily_chat",
                "title": title,
                "sku": a["sku"],
                "product_name": a["product_name"],
                "account_id": a["account_id"],
                "account_name": a["account_name"],
                "participants": [{"name": t, "role": "投手"}, {"name": AI_NAME, "role": "assistant"}],
                "analysis_date": day,
                "status": "pending",
                "conclusion": a["summary"],
                "tags": a["tags"],
                "refs_count": sum(len(m["refs"]) for m in msgs),
                "message_count": len(msgs),
                "cause": a["cause"],
                "ai": ai,
            },
            msgs,
        )

    def _make_meeting(ai: int, rng_: random.Random) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        a = analyses[ai]
        meta = CAUSE_META[a["cause"]]
        c = a["ctx"]
        t = _dist_name(rng_)
        mgr = rng_.choice(MANAGER_NAMES)
        an = rng_.choice(ANALYST_NAMES)
        day = as_of - timedelta(days=rng_.choice([3, 7, 10, 14, 17, 21]))
        title = f"周会 · 「{a['product_name']}」广告投放复盘"
        msgs: list[dict[str, Any]] = []

        def add(role: str, speaker: str, content: str, refs: dict[str, Any] | None = None) -> None:
            msgs.append({"role": role, "speaker": speaker, "content": content, "refs": refs or {}})

        add("manager", mgr, f"先过一下「{a['product_name']}」（{a['sku']}）这两周的投放情况，投手先说。")
        add(
            "advertiser",
            t,
            f"我这边看 {a['campaign_name']} 花费 ${c['spend']:,.0f}，ROAS {c['roas']:.2f}，较前两周 {c['roas_delta']:+.0%}，转化 {c['conv']:.0f} 单。"
            f"体感是 {meta['label']}。",
        )
        add(
            "analyst",
            an,
            f"补充数据：CPC ${c['cpc']:.2f}（{c['cpc_delta']:+.0%}），CTR {c['ctr']:.2%}，预算损失份额 {c['budget_lost']:.0%}，"
            f"排名损失份额 {c['rank_lost']:.0%}；SKU 成交 {c['orders']:.0f} 单、营收 ${c['revenue']:,.0f}（{c['rev_delta']:+.0%}）。",
            {"metrics": a["metrics_snapshot"]["current"], "product": a["metrics_snapshot"]["product"]},
        )
        add("manager", mgr, "那主因是什么？AI 助手给个判断，投手确认一下。")
        add(
            "assistant",
            AI_NAME,
            f"综合看主因是「{meta['label']}」：{a['diag_text']} 参考 {len(a['cited_case_ids'])} 条历史操作案例，置信度 {a['confidence']:.2f}。",
            {"symptoms": a["tags"], "case_ids": a["cited_case_ids"][:3]},
        )
        add("advertiser", t, rng_.choice(["我同意，跟我的体感一致。", "基本同意，不过我想再确认下预算/出价的口径。"]))
        add("manager", mgr, f"那这次先按「{meta['action_short']}」来，{a['target_name']}，谁跟进？")
        add(
            "advertiser",
            t,
            f"我来跟，{day.isoformat()} 前调完，7 天后复盘 ROAS 和转化。",
            {"action": a["recommendations"][0]},
        )
        add(
            "assistant",
            AI_NAME,
            f"已整理行动项：1）{meta['action_short']}（{a['target_name']}）；2）7 天后复盘 ROAS / {meta['label']}。",
            {"action_items": [{"owner": t, "due": (day + timedelta(days=7)).isoformat(), "item": meta["action_short"]}]},
        )
        add("manager", mgr, "好，散会。")

        return (
            {
                "session_type": "weekly_meeting",
                "title": title,
                "sku": a["sku"],
                "product_name": a["product_name"],
                "account_id": a["account_id"],
                "account_name": a["account_name"],
                "participants": [
                    {"name": mgr, "role": "主管"},
                    {"name": t, "role": "投手"},
                    {"name": an, "role": "数据分析师"},
                    {"name": AI_NAME, "role": "assistant"},
                ],
                "analysis_date": day,
                "status": "pending",
                "conclusion": a["summary"],
                "tags": a["tags"],
                "refs_count": sum(len(m["refs"]) for m in msgs),
                "message_count": len(msgs),
                "cause": a["cause"],
                "ai": ai,
            },
            msgs,
        )

    all_sessions: list[tuple[dict[str, Any], list[dict[str, Any]]]] = []
    for i in daily_targets:
        all_sessions.append(_make_daily(i, rng))
    for i in meeting_targets:
        all_sessions.append(_make_meeting(i, rng))

    sku_to_session_ids: dict[str, list[int]] = {}
    for s_meta, msgs in all_sessions:
        row = AnalysisSession(
            session_type=s_meta["session_type"],
            title=s_meta["title"],
            sku=s_meta["sku"],
            product_name=s_meta["product_name"],
            account_id=s_meta["account_id"],
            account_name=s_meta["account_name"],
            participants=s_meta["participants"],
            analysis_date=s_meta["analysis_date"],
            status=s_meta["status"],
            conclusion=s_meta["conclusion"],
            tags=s_meta["tags"],
            refs_count=s_meta["refs_count"],
            message_count=s_meta["message_count"],
        )
        session.add(row)
        session.flush()
        sessions_created += 1
        sku_to_session_ids.setdefault(s_meta["sku"], []).append(row.id)
        for i, m in enumerate(msgs, start=1):
            session.add(
                AnalysisMessage(
                    session_id=row.id,
                    seq=i,
                    role=m["role"],
                    speaker=m["speaker"],
                    content=m["content"],
                    refs=m["refs"],
                )
            )
            messages_created += 1
    session.flush()

    for pa in pa_rows:
        pa.cited_session_ids = sku_to_session_ids.get(pa.sku, [])[:3]
    session.commit()

    by_cause: dict[str, int] = {}
    for a in analyses:
        by_cause[a["cause"]] = by_cause.get(a["cause"], 0) + 1
    return {
        "as_of": as_of.isoformat(),
        "product_analysis": added,
        "sessions": sessions_created,
        "daily_chat": n_daily,
        "weekly_meeting": min(n_meeting, len(analyses)),
        "messages": messages_created,
        "by_cause": by_cause,
    }
