# -*- coding: utf-8 -*-
"""S5 粗打标 · 规则引擎：从 before 窗口指标提炼症状，再按词表给出规则根因。"""
from __future__ import annotations

from typing import Any

from app.ads.domain import config as domain_config

SYMPTOM_PRIORITY = [
    "tracking_broken",
    "stockout",
    "zero_conversion",
    "budget_limited",
    "rank_limited",
    "low_roas",
    "value_drop",
    "low_ctr",
    "immature_data",
]

# 操作类型 → 根因先验（mock 中真值的因果与操作本身强相关；规则层用它做兜底）
OP_PRIOR_CAUSE: dict[tuple[str, str | None], str] = {
    ("budget", "increase"): "growth_opportunity",
    ("budget", "decrease"): "roas_below_target",
    ("bid", "increase"): "rank_limited",
    ("bid", "decrease"): "roas_below_target",
    ("status", "pause"): "roas_below_target",
    ("status", "enable"): "normal_fluctuation",
    ("creative", None): "low_ctr",
    ("structure", "remove"): "roas_below_target",
    ("targeting", None): "audience_saturation",
    ("keyword", None): "keyword_mismatch",
}

INTENT_BY_CAUSE = {
    "tracking_broken": "cleanup",
    "stockout": "stop_loss",
    "zero_conversion": "stop_loss",
    "budget_limited": "growth_expand",
    "rank_limited": "growth_expand",
    "roas_below_target": "cost_control",
    "value_drop": "stop_loss",
    "low_ctr": "test_creative",
    "keyword_mismatch": "cleanup",
    "audience_saturation": "growth_expand",
    "growth_opportunity": "growth_expand",
    "insufficient_data": "other",
    "normal_fluctuation": "other",
}


def _cause_from_symptom() -> dict[str, str]:
    mapping: dict[str, str] = {}
    for cause in domain_config.causes().get("causes", []):
        for sym in cause.get("from_symptoms", []):
            mapping.setdefault(sym, cause["code"])
    return mapping


def detect_symptoms(
    before_metrics: dict[str, Any],
    *,
    baseline_ctr: float | None = None,
    context_flags: list[str] | None = None,
    maturity_days: int | None = None,
    target_roas: float | None = None,
    target_cpa: float | None = None,
) -> list[str]:
    """before_metrics: {"7": summary, "14": summary, "28": summary}。"""
    b7 = before_metrics.get("7") or {}
    b14 = before_metrics.get("14") or {}
    flags = set(context_flags or [])
    syms: list[str] = []

    def num(d: dict[str, Any], k: str) -> float:
        v = d.get(k)
        return float(v) if v is not None else 0.0

    if "tracking_broken" in flags:
        syms.append("tracking_broken")
    if "stockout" in flags:
        syms.append("stockout")

    conv7 = num(b7, "conversions")
    cost7 = num(b7, "cost")
    if target_cpa and conv7 == 0 and cost7 >= 2.0 * target_cpa and "tracking_broken" not in flags:
        syms.append("zero_conversion")

    if num(b14, "budget_lost_is") >= 0.05:
        syms.append("budget_limited")
    if num(b14, "rank_lost_is") >= 0.10:
        syms.append("rank_limited")

    if target_roas and target_roas > 0:
        roas14 = num(b14, "roas")
        cost14 = num(b14, "cost")
        if cost14 > 0 and roas14 < 0.8 * target_roas:
            syms.append("low_roas")

    # 转化价值下滑：最近 7 天 vs 前 7 天（由 14 天窗口减 7 天窗口得到）下滑 ≥30%
    value7 = num(b7, "conversions_value")
    value14 = num(b14, "conversions_value")
    prev7 = value14 - value7
    if prev7 > 0 and value7 <= 0.70 * prev7:
        syms.append("value_drop")

    if baseline_ctr and baseline_ctr > 0:
        ctr14 = num(b14, "ctr")
        if ctr14 > 0 and ctr14 < 0.5 * baseline_ctr:
            syms.append("low_ctr")

    if maturity_days is not None and maturity_days < 14:
        syms.append("immature_data")

    return [s for s in SYMPTOM_PRIORITY if s in syms]


def rule_label(symptoms: list[str], op_family: str | None = None, op_direction: str | None = None) -> dict[str, Any]:
    cause_map = _cause_from_symptom()
    primary = None
    for sym in SYMPTOM_PRIORITY:
        if sym in symptoms and sym in cause_map:
            primary = cause_map[sym]
            break
    if primary is None:
        primary = OP_PRIOR_CAUSE.get((op_family, op_direction)) or OP_PRIOR_CAUSE.get((op_family, None)) or (
            "insufficient_data" if "immature_data" in symptoms else "normal_fluctuation"
        )
    secondary = []
    for sym in symptoms:
        c = cause_map.get(sym)
        if c and c != primary and c not in secondary:
            secondary.append(c)
    symptom_bonus = 0.08 * len(symptoms)
    confidence = round(min(0.80, 0.55 + symptom_bonus), 4)
    if primary in ("normal_fluctuation", "insufficient_data"):
        confidence = 0.40
    return {
        "primary_cause": primary,
        "intent_code": INTENT_BY_CAUSE.get(primary, "other"),
        "secondary_causes": secondary,
        "confidence": confidence,
    }
