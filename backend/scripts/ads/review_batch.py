#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""阶段 3：把审核队列里的 pending case 审一遍（模拟投手真值，走真实 submit_review 路径）。

每条审核都写入 label_reason 为结构化理由（reason_code + evidence + free_text），
并更新 case 标签，供下一轮学习曲线作为「人工纠错记忆」。

用法（在 backend 目录）：
    uv run python scripts/ads/review_batch.py          # 审完全部 pending
    uv run python scripts/ads/review_batch.py --limit 200   # 只审前 200 条（按优先级）
    uv run python scripts/ads/review_batch.py --mode simulate   # 只统计，不写库
"""
from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ads.models import LabelReason, OperationCase
from app.config import get_settings
from app.ads.services import review as review_service

# 症状 → 可验证的支撑证据指标（词表对应 causes.yml.evidence_metrics）
SYMPTOM_EVIDENCE: dict[str, list[str]] = {
    "tracking_broken": ["conversions_7d", "external_context"],
    "stockout": ["external_context", "conversions_14d"],
    "budget_limited": ["budget_lost_is_14d", "cost_14d", "roas_14d"],
    "rank_limited": ["rank_lost_is_14d", "ctr_14d"],
    "zero_conversion": ["conversions_7d", "cost_7d", "tracking_broken"],
    "low_roas": ["roas_14d", "cost_14d", "conversions_value_14d"],
    "low_ctr": ["ctr_14d", "external_context"],
    "value_drop": ["conversions_value_14d", "external_context"],
    "immature_data": ["lifecycle_stage"],
}

DEFAULT_EVIDENCE = ["cost_14d", "lifecycle_stage", "external_context"]

REASON_TEXT = {
    "budget_limited": "预算已打满且 ROAS 达标，扩预算优先；但该条标注判断有误，按预算受限处理。",
    "growth_opportunity": "ROAS 明显高于盈亏线，属于可放量机会。",
    "roas_below_target": "ROAS 低于目标，应控本或止血。",
    "zero_conversion": "连续 7 天零转化且花费超过 2 倍目标 CPA，应暂停。",
    "rank_limited": "排名受限导致曝光损失，提高出价可拿回流量。",
    "low_ctr": "CTR 显著低于基线，先换素材再谈放量。",
    "value_drop": "转化价值环比下滑超 30%，先排查落地页或断货。",
    "tracking_broken": "转化恒 0 且花费偏高，先查追踪再动手。",
    "stockout": "商品断货期间不应继续投放。",
    "keyword_mismatch": "搜索词与关键词匹配过宽，收紧匹配方式。",
    "audience_saturation": "人群饱和，定向需要扩展。",
    "insufficient_data": "数据天数不足，先观察。",
    "normal_fluctuation": "正常波动，无需动作。",
}


def evidence_for(symptoms: list[str] | None) -> list[str]:
    ev: list[str] = []
    for s in symptoms or []:
        ev.extend(SYMPTOM_EVIDENCE.get(s, []))
    ev = list(dict.fromkeys(ev))
    return ev or DEFAULT_EVIDENCE


def judge(case: OperationCase) -> tuple[str, str, str, str, list[str]]:
    """模拟人工判断：标注与真值一致→通过；不一致→驳回并给出纠正理由。"""
    ok = (
        case.primary_cause == case.truth_primary_cause
        and case.intent_code == case.truth_intent
    )
    correct_cause = case.truth_primary_cause or case.primary_cause or "normal_fluctuation"
    if ok:
        return (
            "approved",
            f"cause_{case.primary_cause or correct_cause}",
            f"与真值一致：{REASON_TEXT.get(correct_cause, '按规则保守处理')}",
            list(dict.fromkeys(evidence_for(case.symptoms) + ["lifecycle_stage"])),
        )
    return (
        "rejected",
        f"cause_{correct_cause}",
        f"根因应为 {correct_cause}（原标注 {case.primary_cause} 与事后事实不符）：{REASON_TEXT.get(correct_cause, '按规则保守处理')}",
        evidence_for(case.symptoms),
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="阶段 3：审核队列过一遍（结构化理由）")
    parser.add_argument("--limit", type=int, default=0, help="最多审多少条（0 = 全部 pending）")
    parser.add_argument("--mode", choices=["simulate", "write"], default="write")
    args = parser.parse_args()

    from sqlalchemy import create_engine

    engine = create_engine(get_settings().database_url, pool_pre_ping=True)

    stats = {"pending": 0, "approved": 0, "rejected": 0, "errors": 0}

    with Session(engine) as session:
        stmt = (
            select(OperationCase)
            .where(OperationCase.review_status == "pending")
            .order_by(OperationCase.review_priority.desc(), OperationCase.stat_date.desc())
        )
        if args.limit and args.limit > 0:
            stmt = stmt.limit(args.limit)
        cases = session.execute(stmt).scalars().all()
        stats["pending"] = len(cases)

        for case in cases:
            decision, reason_code, reason_text, evidence = judge(case)
            truth_cause = reason_code[len("cause_"):] if reason_code.startswith("cause_") else reason_code
            if args.mode == "simulate":
                stats[decision] += 1
                continue
            try:
                review_service.submit_review(
                    session=session,
                    case_id=case.id,
                    decision=decision,
                    primary_cause=truth_cause if decision == "rejected" else None,
                    intent_code=case.truth_intent if decision == "rejected" else None,
                    reason_code=reason_code,
                    evidence=evidence,
                    reason_text=reason_text,
                    note=f"阶段 3 队列过审；truth_cause={case.truth_primary_cause}",
                    reviewer="reviewer_sim",
                )
                stats[decision] += 1
            except Exception as exc:  # noqa: BLE001
                session.rollback()
                print(f"case {case.id} 审核失败: {exc}", file=sys.stderr)
                stats["errors"] += 1

    print(
        {"queue": stats["pending"], "approved": stats["approved"], "rejected": stats["rejected"], "errors": stats["errors"]}
    )


if __name__ == "__main__":
    main()
