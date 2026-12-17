# -*- coding: utf-8 -*-
"""S4 效果评估：前/后窗口 × (7/14/28) + 对照组 + 净利润增量 reward + verdict。"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ads.domain import config as domain_config
from app.ads.models import FactPerformanceDaily, OperationCase

# (impressions, clicks, cost, conversions, value, budget_lost, rank_lost)
Fact = tuple[float, float, float, float, float, float, float]


def _zero_fact() -> list[float]:
    return [0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]


def _add(acc: list[float], f: Fact) -> None:
    for i in range(7):
        acc[i] += f[i]


def _sub(acc: list[float], f: Fact) -> None:
    for i in range(7):
        acc[i] -= f[i]


def _summarize(acc: list[float], n_days: int = 1) -> dict[str, float | None]:
    impr, clicks, cost, conv, value, bl, rl = acc
    days = max(1, n_days)
    return {
        "impressions": round(impr, 2),
        "clicks": round(clicks, 2),
        "cost": round(cost, 4),
        "conversions": round(conv, 4),
        "conversions_value": round(value, 4),
        "roas": round(value / cost, 4) if cost > 0 else 0.0,
        "ctr": round(clicks / impr, 6) if impr > 0 else 0.0,
        "cpc": round(cost / clicks, 4) if clicks > 0 else 0.0,
        "cpa": round(cost / conv, 4) if conv > 0 else None,
        "budget_lost_is": round(bl / days, 4),
        "rank_lost_is": round(rl / days, 4),
    }


def _profit(acc: list[float], margin: float) -> float:
    return acc[4] * margin - acc[2]


def _reward(before: list[float], after: list[float], margin: float) -> float:
    denom = max(before[2], after[2], 1.0)
    return (_profit(after, margin) - _profit(before, margin)) / denom


def load_fact_index(session: Session) -> tuple[dict[tuple, dict[date, Fact]], dict[tuple, dict[date, list[float]]]]:
    per_entity: dict[tuple, dict[date, Fact]] = defaultdict(dict)
    agg: dict[tuple, dict[date, list[float]]] = defaultdict(dict)
    stmt = select(
        FactPerformanceDaily.stat_date,
        FactPerformanceDaily.customer_id,
        FactPerformanceDaily.entity_level,
        FactPerformanceDaily.entity_id,
        FactPerformanceDaily.impressions,
        FactPerformanceDaily.clicks,
        FactPerformanceDaily.cost_micros,
        FactPerformanceDaily.conversions,
        FactPerformanceDaily.conversions_value,
        FactPerformanceDaily.search_budget_lost_is,
        FactPerformanceDaily.search_rank_lost_is,
    )
    for r in session.execute(stmt):
        fact: Fact = (
            float(r.impressions or 0),
            float(r.clicks or 0),
            float(r.cost_micros or 0) / 1_000_000.0,
            float(r.conversions or 0),
            float(r.conversions_value or 0),
            float(r.search_budget_lost_is or 0),
            float(r.search_rank_lost_is or 0),
        )
        key = (r.entity_level, r.customer_id, r.entity_id)
        per_entity[key][r.stat_date] = fact
        agg_key = (r.entity_level, r.customer_id)
        bucket = agg[agg_key]
        if r.stat_date not in bucket:
            bucket[r.stat_date] = _zero_fact()
        _add(bucket[r.stat_date], fact)
    return per_entity, agg


def _window_sum(days_map: dict[date, Any], start: date, end: date) -> tuple[list[float], int]:
    acc = _zero_fact()
    n = 0
    for d, f in days_map.items():
        if start <= d <= end:
            _add(acc, f)
            n += 1
    return acc, n


def _control_sum(
    agg_days: dict[date, list[float]], entity_days: dict[date, Fact], start: date, end: date
) -> tuple[list[float], int]:
    acc = _zero_fact()
    n = 0
    for d, f in agg_days.items():
        if start <= d <= end:
            _add(acc, f)
            if d in entity_days:
                _sub(acc, entity_days[d])
            n += 1
    return acc, n


def evaluate_case(
    case: OperationCase,
    entity_days: dict[date, Fact],
    agg_days: dict[date, list[float]],
    *,
    as_of: date,
    margin: float,
    windows: list[int],
    maturity_days: int,
    pos_threshold: float,
    neg_threshold: float,
) -> dict[str, Any]:
    """纯函数：算一条 case 的 before/after/control/reward/verdict。"""
    t = case.stat_date
    before_metrics: dict[str, Any] = {}
    after_metrics: dict[str, Any] = {}
    rewards: dict[int, float] = {}
    control_rewards: dict[int, float] = {}

    for w in windows:
        b, nb = _window_sum(entity_days, t - timedelta(days=w), t - timedelta(days=1))
        a, na = _window_sum(entity_days, t + timedelta(days=1), t + timedelta(days=w))
        before_metrics[str(w)] = _summarize(b, nb)
        after_metrics[str(w)] = _summarize(a, na)
        cb, _ncb = _control_sum(agg_days, entity_days, t - timedelta(days=w), t - timedelta(days=1))
        ca, _nca = _control_sum(agg_days, entity_days, t + timedelta(days=1), t + timedelta(days=w))
        rewards[w] = round(_reward(b, a, margin), 4)
        control_rewards[w] = round(_reward(cb, ca, margin), 4)

    net = {w: round(rewards[w] - control_rewards[w], 4) for w in windows}

    maturity = (as_of - t).days
    mature = maturity >= maturity_days

    b14, _ = _window_sum(entity_days, t - timedelta(days=14), t - timedelta(days=1))
    a14, _ = _window_sum(entity_days, t + timedelta(days=1), t + timedelta(days=14))
    delta_conv = round(a14[3] - b14[3], 4)
    delta_cost = round(a14[2] - b14[2], 4)

    if not mature:
        verdict = "unknown"
    elif net.get(14) is not None and net[14] > pos_threshold:
        verdict = "positive"
    elif net.get(14) is not None and net[14] < neg_threshold:
        verdict = "negative"
    else:
        verdict = "neutral"

    return {
        "before_metrics": before_metrics,
        "after_metrics": after_metrics,
        "control_group": {
            "basis": "same level × customer aggregate (excl. entity)",
            "control_reward_7d": control_rewards.get(7),
            "control_reward_14d": control_rewards.get(14),
            "control_reward_28d": control_rewards.get(28),
            "raw_reward_7d": rewards.get(7),
            "raw_reward_14d": rewards.get(14),
            "raw_reward_28d": rewards.get(28),
        },
        "reward_7d": net.get(7),
        "reward_14d": net.get(14),
        "reward_28d": net.get(28),
        "delta_conversions_14d": delta_conv,
        "delta_cost_14d": delta_cost,
        "verdict": verdict,
        "data_maturity_days": maturity,
        "is_mature": mature,
    }


def evaluate_all_cases(session: Session, as_of: date | None = None) -> dict[str, Any]:
    cfg = domain_config.evaluation()
    windows = [int(w) for w in cfg.get("windows", [7, 14, 28])]
    maturity_days = int(cfg.get("maturity_days", 14))
    margin = float(cfg.get("gross_margin", 0.30))
    verdict_cfg = cfg.get("verdict", {})
    pos_threshold = float(verdict_cfg.get("positive_threshold", 0.02))
    neg_threshold = float(verdict_cfg.get("negative_threshold", -0.02))

    per_entity, agg = load_fact_index(session)
    if as_of is None:
        max_dates = [max(days) for days in per_entity.values() if days]
        as_of = max(max_dates) if max_dates else date.today()

    cases = session.execute(select(OperationCase)).scalars().all()
    stats = {"cases": len(cases), "positive": 0, "negative": 0, "neutral": 0, "unknown": 0}
    for case in cases:
        key = (case.entity_level, case.customer_id, case.entity_id)
        entity_days = per_entity.get(key, {})
        agg_days = agg.get((case.entity_level, case.customer_id), {})
        res = evaluate_case(
            case,
            entity_days,
            agg_days,
            as_of=as_of,
            margin=margin,
            windows=windows,
            maturity_days=maturity_days,
            pos_threshold=pos_threshold,
            neg_threshold=neg_threshold,
        )
        for attr, val in res.items():
            setattr(case, attr, val)
        stats[res["verdict"]] = stats.get(res["verdict"], 0) + 1
    session.commit()
    stats["as_of"] = as_of.isoformat()
    return stats
