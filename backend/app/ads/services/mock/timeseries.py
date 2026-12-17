# -*- coding: utf-8 -*-
"""Mock 日指标模型：由「状态 + 隐藏参数 + 季节因子 + 症状提示」算出当日指标。

设计要点：
- cost = min(desired_cost, budget)：be capped 时 search_budget_lost_is > 0
- bid 低 → search_rank_lost_is > 0；bid 高 → 点击与消耗更高
- 超预算扩张（budget_ratio > 1.2）时 ROAS 效率递减 → 解释「坏操作」为何亏
"""
from __future__ import annotations

import random
from datetime import date, timedelta
from typing import Any

ZERO_METRICS = {
    "impressions": 0,
    "clicks": 0,
    "cost_micros": 0,
    "conversions": 0.0,
    "conversions_value": 0.0,
    "search_impression_share": 0.0,
    "search_budget_lost_is": 0.0,
    "search_rank_lost_is": 0.0,
}


def clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def season_factor(day_idx: int, start: date, promo_windows: list[tuple[int, int]]) -> float:
    day = start + timedelta(days=day_idx)
    f = 1.06 if day.weekday() >= 5 else 0.98
    for s, e in promo_windows:
        if s <= day_idx <= e:
            f *= 1.35
    return f


def efficiency(budget_ratio: float) -> float:
    """预算相对初始值的效率曲线：≤1.2 不惩罚，超出后线性衰减。"""
    if budget_ratio <= 1.2:
        return 1.0
    return max(0.55, 1.0 - 0.2 * (budget_ratio - 1.2))


def apply_hint(m: dict[str, Any], hint: str | None) -> None:
    """在窗口内人为注入可被规则识别的症状（只影响指标展示，不改变状态）。"""
    if not hint:
        return
    if hint == "budget_limited":
        m["search_budget_lost_is"] = max(m["search_budget_lost_is"], 0.30)
    elif hint == "rank_limited":
        m["search_rank_lost_is"] = max(m["search_rank_lost_is"], 0.58)
    elif hint == "zero_conversion":
        m["conversions"] = 0.0
        m["conversions_value"] = 0.0
    elif hint == "low_roas":
        breakeven = 3.3333
        m["conversions_value"] = round(m["cost_micros"] / 1_000_000 * breakeven * 0.72, 2)
        m["conversions"] = round(m["conversions_value"] / 60.0, 2)
    elif hint == "low_ctr":
        m["clicks"] = max(0, int(m["clicks"] * 0.40))
        if m["impressions"] > 0:
            m["impressions"] = max(m["clicks"], m["impressions"])


def entity_metrics(
    entity: dict[str, Any],
    *,
    day_idx: int,
    day: date,
    season: float,
    rng: random.Random,
    eff_active: bool,
    budget_ratio: float,
    hint: str | None = None,
) -> dict[str, Any]:
    if not eff_active:
        return dict(ZERO_METRICS)

    meta = entity["meta"]
    attrs = entity["attrs"]
    level = entity["entity_level"]

    if level == "campaign":
        aggressiveness = clamp(
            (attrs.get("target_cpa_micros", meta["initial_target_cpa_micros"]) / meta["initial_target_cpa_micros"]), 0.4, 2.5
        )
        aggressiveness *= clamp(
            (meta["initial_target_roas"] / max(0.1, attrs.get("target_roas", meta["initial_target_roas"]))) ** 0.5,
            0.5, 2.0,
        )
    else:
        aggressiveness = clamp(attrs.get("cpc_bid_micros", meta["initial_bid_micros"]) / meta["initial_bid_micros"], 0.4, 2.5)

    noise = rng.uniform(0.93, 1.07)
    quality = meta.get("quality", 1.0)
    volume = season * noise * (aggressiveness ** 0.5) * quality

    base_cost = meta["base_cost"]
    desired_cost = base_cost * volume
    cap = base_cost * budget_ratio
    cost = min(desired_cost, cap)
    budget_lost = 0.0 if desired_cost <= 0 else max(0.0, 1.0 - cap / desired_cost)
    rank_lost = clamp(0.6 * (1.0 - aggressiveness), 0.0, 0.65) if aggressiveness < 1.0 else 0.0

    base_roas = meta["breakeven_roas"] * meta["roas_mult"]
    decline_day = meta.get("decline_day")
    if decline_day is not None and day >= decline_day:
        base_roas *= 0.78
    roas = base_roas * efficiency(budget_ratio) * quality * rng.uniform(0.95, 1.05)

    cpc = meta["base_cpc"] * (0.8 + 0.2 * aggressiveness)
    clicks = int(round(cost / max(0.05, cpc))) if cost > 0 else 0
    ctr = clamp(meta["base_ctr"] * quality * rng.uniform(0.9, 1.1), 0.002, 0.5)
    impressions = int(round(clicks / ctr)) if clicks > 0 else 0
    value = cost * roas
    conversions = round(value / max(1.0, meta.get("aov", 60.0)), 2)

    m = {
        "impressions": impressions,
        "clicks": clicks,
        "cost_micros": int(round(cost * 1_000_000)),
        "conversions": conversions,
        "conversions_value": round(value, 2),
        "search_impression_share": round(clamp(1.0 - rank_lost, 0.05, 1.0), 4),
        "search_budget_lost_is": round(clamp(budget_lost, 0.0, 0.95), 4),
        "search_rank_lost_is": round(clamp(rank_lost, 0.0, 0.95), 4),
    }
    apply_hint(m, hint)
    return m
