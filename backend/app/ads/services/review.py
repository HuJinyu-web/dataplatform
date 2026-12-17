# -*- coding: utf-8 -*-
"""S6 审核路由：按置信度分桶随机抽检 + 优先级排序；人工审核回写理由库。"""
from __future__ import annotations

import random
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ads.models import LabelReason, OperationCase
from app.config import get_settings
from .classifier import signature


def sample_decision(case_id: int, rate: float) -> bool:
    if rate >= 1.0:
        return True
    if rate <= 0.0:
        return False
    rng = random.Random((int(case_id) * 2654435761) % (2**32))
    return rng.random() < rate


def compute_priority(case: OperationCase) -> float:
    conf = float(case.label_confidence or 0.0)
    cost7 = ((case.before_metrics or {}).get("7") or {}).get("cost") or 0.0
    priority = (1.0 - conf) * 60.0 + min(40.0, float(cost7) * 0.5)
    if case.verdict == "negative":
        priority += 20.0
    if case.is_mature is False:
        priority += 5.0
    return round(priority, 2)


def route_case(case: OperationCase, settings) -> tuple[str, float]:
    conf = float(case.label_confidence or 0.0)
    if conf >= settings.ads_review_auto_confidence:
        rate = settings.ads_review_auto_sample_rate
    elif conf >= settings.ads_review_mid_confidence:
        rate = settings.ads_review_mid_sample_rate
    else:
        rate = 1.0
    sampled = sample_decision(case.id, rate)
    return ("pending" if sampled else "auto_approved"), compute_priority(case)


def route_all(session: Session) -> dict[str, Any]:
    settings = get_settings()
    cases = session.execute(select(OperationCase)).scalars().all()
    stats: dict[str, Any] = {"pending": 0, "auto_approved": 0, "skipped_manual": 0}
    for case in cases:
        if case.review_status not in (None, "pending", "auto_approved"):
            stats["skipped_manual"] += 1
            continue
        status, priority = route_case(case, settings)
        case.review_status = status
        case.review_priority = priority
        stats[status] = stats.get(status, 0) + 1
    session.commit()
    return stats


def submit_review(
    session: Session,
    case_id: int,
    *,
    decision: str,
    primary_cause: str | None = None,
    intent_code: str | None = None,
    secondary_causes: list[str] | None = None,
    reason_code: str | None = None,
    reason_text: str | None = None,
    evidence: list[str] | None = None,
    reviewer: str = "reviewer",
    note: str | None = None,
) -> dict[str, Any]:
    case = session.get(OperationCase, case_id)
    if case is None:
        raise KeyError(f"case not found: {case_id}")
    decision = (decision or "").strip().lower()
    if decision not in ("approved", "rejected", "modified"):
        raise ValueError(f"invalid decision: {decision}")

    # 错误/修改时必须给出结构化理由；正确时无需自由文本，但仍须记录支撑证据
    if decision in ("rejected", "modified"):
        if not reason_code:
            raise ValueError("rejected/modified 必须提供 reason_code")
        if not reason_text:
            raise ValueError("rejected/modified 必须提供 reason_text（正确的分析理由）")

    before = {
        "primary_cause": case.primary_cause,
        "intent_code": case.intent_code,
        "label_confidence": float(case.label_confidence or 0.0),
    }

    if decision == "approved":
        case.review_status = "approved"
    elif decision == "rejected":
        case.review_status = "rejected"
        # 驳回意味着原标注不成立：把人给出的正确根因/意图回写，
        # 否则理由库的 correct_primary_cause 会记成被驳回的错误标签，记忆无法纠错。
        if primary_cause:
            case.primary_cause = primary_cause
        if intent_code:
            case.intent_code = intent_code
        if secondary_causes is not None:
            case.secondary_causes = secondary_causes
        if primary_cause or intent_code:
            case.label_source = "human"
            case.label_confidence = 1.0
    else:
        case.review_status = "modified"
        if primary_cause:
            case.primary_cause = primary_cause
        if intent_code:
            case.intent_code = intent_code
        if secondary_causes is not None:
            case.secondary_causes = secondary_causes
        if primary_cause or intent_code:
            case.label_source = "human"
            case.label_confidence = 1.0

    case.reviewed_by = reviewer
    case.reviewed_at = datetime.now()
    if note:
        case.review_note = note

    evidence_payload = {
        "signature": signature(case),
        "correct_primary_cause": case.primary_cause,
        "correct_intent_code": case.intent_code,
        "before": before,
        "decision": decision,
        "case_id": case.id,
        "supporting_metrics": evidence or [],
    }
    session.add(
        LabelReason(
            case_id=case.id,
            reason_code=reason_code or f"cause_{case.primary_cause}",
            evidence=evidence_payload,
            free_text=reason_text or "",
            author_type="human",
            created_by=reviewer,
        )
    )
    session.commit()
    return {
        "case_id": case.id,
        "review_status": case.review_status,
        "primary_cause": case.primary_cause,
        "intent_code": case.intent_code,
        "before": before,
        "reason_code": reason_code,
        "evidence": evidence or [],
    }
