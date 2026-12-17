# -*- coding: utf-8 -*-
"""模拟审核员：给学习闭环造「人工纠错」样本（仅 mock 演示用，真实接入后由人审产出）。"""
from __future__ import annotations

from typing import Any

REASON_TEXT = {
    "budget_limited": "预算已打满且 ROAS 达标，扩预算优先",
    "growth_opportunity": "ROAS 明显高于盈亏线，属于可放量机会",
    "roas_below_target": "ROAS 低于目标，应控本或止血",
    "zero_conversion": "连续 7 天零转化且花费超过 2 倍目标 CPA，应暂停",
    "rank_limited": "排名受限导致曝光损失，提高出价可拿回流量",
    "low_ctr": "CTR 显著低于基线，先换素材再谈放量",
    "value_drop": "转化价值环比下滑超 30%，先排查落地页或断货",
    "tracking_broken": "转化恒 0 且花费偏高，先查追踪再动手",
    "stockout": "商品断货期间不应继续投放",
    "keyword_mismatch": "搜索词与关键词匹配过宽，收紧匹配方式",
    "audience_saturation": "人群饱和，定向需要扩展",
    "insufficient_data": "数据天数不足，先观察",
    "normal_fluctuation": "正常波动，无需动作",
}


def judge_label(truth: dict[str, Any], label: dict[str, Any]) -> bool:
    """模拟审核员判定：根因与意图都与真值一致才算对。"""
    return (
        label.get("primary_cause") == truth.get("truth_primary_cause")
        and label.get("intent_code") == truth.get("truth_intent")
    )


def make_reason(case_like: dict[str, Any], truth: dict[str, Any] | None = None) -> dict[str, Any]:
    """生成结构化理由（reason_code + evidence + free_text）。"""
    source = truth or case_like
    cause = source.get("truth_primary_cause") or source.get("primary_cause") or "normal_fluctuation"
    return {
        "reason_code": f"cause_{cause}",
        "evidence": {
            "primary_cause": cause,
            "intent": source.get("truth_intent") or source.get("intent_code"),
            "case_id": case_like.get("id"),
        },
        "free_text": REASON_TEXT.get(cause, "按规则保守处理"),
    }
