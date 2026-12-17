# -*- coding: utf-8 -*-
"""P6 学习闭环：模拟审核员纠错 → 写入 label_reason（签名记忆）→ 下一轮分类受益。"""
from __future__ import annotations

import random
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ads.models import LabelReason, OperationCase
from .classifier import signature


def apply_corrections(session: Session, *, round_no: int, limit: int = 40, seed: int = 20261217) -> int:
    """把「与真值不一致」的 case 抽样纠错，写成 label_reason 并更新 case 标签。"""
    cases = session.execute(
        select(OperationCase).where(OperationCase.truth_primary_cause.is_not(None))
    ).scalars().all()
    already = {
        cid for (cid,) in session.execute(
            select(LabelReason.case_id).where(LabelReason.author_type == "auditor")
        )
    }
    # 只纠正「同一签名 → 真值唯一」的样本；签名多义的样本保持不动，避免记忆污染
    sig_truths: dict[str, set[str]] = {}
    for c in cases:
        sig_truths.setdefault(signature(c), set()).add(c.truth_primary_cause or "")
    wrong = [
        c for c in cases
        if c.id not in already
        and len(sig_truths.get(signature(c), set())) == 1
        and (
            c.primary_cause != c.truth_primary_cause
            or c.intent_code != c.truth_intent
        )
    ]
    if not wrong:
        return 0
    rng = random.Random(seed + round_no * 7919)
    rng.shuffle(wrong)
    chosen: list[OperationCase] = []
    seen_sig: set[str] = set()
    for c in wrong:
        sig = signature(c)
        if sig in seen_sig:
            continue
        seen_sig.add(sig)
        chosen.append(c)
        if len(chosen) >= limit:
            break

    for c in chosen:
        before = {"primary_cause": c.primary_cause, "intent_code": c.intent_code}
        c.primary_cause = c.truth_primary_cause
        c.intent_code = c.truth_intent or c.intent_code
        c.label_source = "auditor"
        c.label_confidence = 1.0
        session.add(
            LabelReason(
                case_id=c.id,
                reason_code=f"cause_{c.truth_primary_cause}",
                evidence={
                    "signature": signature(c),
                    "correct_primary_cause": c.truth_primary_cause,
                    "correct_intent_code": c.truth_intent,
                    "before": before,
                    "round": round_no,
                },
                free_text="模拟审核员纠错",
                author_type="auditor",
                created_by="auditor_sim",
            )
        )
    session.commit()
    return len(chosen)


def correction_count(session: Session) -> int:
    rows = session.execute(select(LabelReason.id).where(LabelReason.author_type == "auditor")).all()
    return len(rows)
