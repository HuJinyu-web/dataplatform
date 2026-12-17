# -*- coding: utf-8 -*-
"""从标注分布沉淀 playbook 库（cause → 推荐动作），并回填 support/win 计数。"""
from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ads.domain import config as domain_config
from app.ads.models import OperationCase, Playbook

from .agents import ACTION_BY_CAUSE, DEFAULT_PARAMS


def _family_of(action_type: str | None) -> str:
    if not action_type:
        return "unknown"
    return action_type.split(".")[0]


def ensure_playbooks(session: Session) -> int:
    causes_cfg = domain_config.causes().get("causes", [])
    label_by_code = {c["code"]: c.get("label", c["code"]) for c in causes_cfg}
    existing = {p.code: p for p in session.execute(select(Playbook)).scalars().all()}
    n = 0
    for cause, label in label_by_code.items():
        action = ACTION_BY_CAUSE.get(cause, "observe")
        code = f"pb_{cause}"
        support = session.scalar(select(func.count()).select_from(OperationCase).where(OperationCase.primary_cause == cause)) or 0
        win = session.scalar(
            select(func.count()).select_from(OperationCase).where(
                OperationCase.primary_cause == cause, OperationCase.verdict == "positive"
            )
        ) or 0
        pb = existing.get(code)
        if pb is None:
            pb = Playbook(code=code)
            session.add(pb)
        pb.family = _family_of(action)
        pb.direction = action.split(".")[1] if action.count(".") >= 1 else "none"
        pb.condition_text = f"粗打标根因 = {cause}（{label}）"
        pb.action_text = f"{action} {DEFAULT_PARAMS.get(action, {})}"
        pb.support_cnt = support
        pb.win_cnt = win
        pb.status = "active" if support >= 3 else "draft"
        pb.source = "derived"
        n += 1
    session.commit()
    return n
