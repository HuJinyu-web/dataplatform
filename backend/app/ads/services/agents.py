# -*- coding: utf-8 -*-
"""P5 三 Agent：诊断 Agent / 动作 Agent / 证据与风控 Agent → agent_proposal。"""
from __future__ import annotations

from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.ads.domain import config as domain_config
from app.ads.models import AgentProposal, OperationCase

AGENT_VERSION = "v1"

# cause → 建议动作类型
ACTION_BY_CAUSE: dict[str, str] = {
    "budget_limited": "budget.increase.campaign",
    "growth_opportunity": "budget.increase.campaign",
    "roas_below_target": "budget.decrease.campaign",
    "zero_conversion": "status.pause",
    "rank_limited": "bid.increase",
    "low_ctr": "creative.change.ad",
    "value_drop": "status.pause",
    "tracking_broken": "observe",
    "stockout": "status.pause",
    "keyword_mismatch": "keyword.change.match_type",
    "audience_saturation": "targeting.change",
    "insufficient_data": "observe",
    "normal_fluctuation": "observe",
}

DEFAULT_PARAMS: dict[str, dict[str, Any]] = {
    "budget.increase.campaign": {"change_pct": 0.25},
    "budget.decrease.campaign": {"change_pct": 0.25},
    "bid.increase": {"change_pct": 0.20},
    "bid.decrease": {"change_pct": 0.20},
    "status.pause": {},
    "creative.change.ad": {"variant": "refresh"},
    "keyword.change.match_type": {"target": "EXACT"},
    "targeting.change": {"add_geo": True},
    "observe": {},
}

ALLOWED_ACTIONS = set(DEFAULT_PARAMS)
MAX_CHANGE_PCT = 0.50


def _evidence(case: OperationCase) -> list[dict[str, Any]]:
    ev: list[dict[str, Any]] = []
    before = case.before_metrics or {}
    after = case.after_metrics or {}
    for w in ("7", "14", "28"):
        b = before.get(w)
        if b:
            ev.append({"window": f"before_{w}d", "cost": b.get("cost"), "conversions": b.get("conversions"), "roas": b.get("roas")})
        a = after.get(w)
        if a:
            ev.append({"window": f"after_{w}d", "cost": a.get("cost"), "conversions": a.get("conversions"), "roas": a.get("roas")})
    ev.append({"verdict": case.verdict, "reward_14d": float(case.reward_14d) if case.reward_14d is not None else None})
    return ev


def _missing_info(case: OperationCase) -> list[str]:
    missing: list[str] = []
    if not case.is_mature:
        missing.append("效果观察窗口未成熟（<14 天）")
    if case.verdict == "unknown":
        missing.append("结果 verdict 未知")
    if not case.before_metrics:
        missing.append("缺少前窗口指标")
    if case.label_confidence is not None and float(case.label_confidence) < 0.5:
        missing.append("标注置信度偏低")
    return missing


def diagnosis_agent(case: OperationCase) -> dict[str, Any]:
    return {
        "primary_cause": case.primary_cause,
        "intent_code": case.intent_code,
        "secondary_causes": case.secondary_causes or [],
        "symptoms": case.symptoms or [],
        "lifecycle_stage": case.lifecycle_stage,
        "label_source": case.label_source,
        "label_confidence": float(case.label_confidence) if case.label_confidence is not None else None,
    }


def action_agent(case: OperationCase, diagnosis: dict[str, Any]) -> dict[str, Any]:
    cause = diagnosis.get("primary_cause") or "normal_fluctuation"
    action_type = ACTION_BY_CAUSE.get(cause, "observe")
    params = dict(DEFAULT_PARAMS.get(action_type, {}))
    return {
        "action_type": action_type,
        "entity_level": case.entity_level,
        "entity_id": case.entity_id,
        "params": params,
        "rationale": f"根因 {cause} → 建议动作 {action_type}",
    }


def evidence_agent(case: OperationCase, action: dict[str, Any]) -> dict[str, Any]:
    missing = _missing_info(case)
    conf = float(case.label_confidence or 0.0)
    if case.verdict == "positive":
        conf = min(1.0, conf + 0.05)
    elif case.verdict == "negative":
        conf = max(0.0, conf - 0.10)
    return {
        "evidence": _evidence(case),
        "missing_info": missing,
        "confidence": round(conf, 4),
    }


def propose_for_case(session: Session, case: OperationCase) -> AgentProposal:
    diag = diagnosis_agent(case)
    action = action_agent(case, diag)
    ev = evidence_agent(case, action)
    proposal = AgentProposal(
        case_id=case.id,
        agent_version=AGENT_VERSION,
        action=action,
        diagnosis=diag,
        evidence=ev["evidence"],
        confidence=ev["confidence"],
        missing_info=ev["missing_info"],
        status="proposed",
    )
    session.add(proposal)
    return proposal


def run_agents(session: Session, case_ids: list[int] | None = None, rebuild: bool = False) -> dict[str, Any]:
    from .gates import evaluate_gates  # 延迟导入避免环

    stmt = select(OperationCase)
    if case_ids:
        stmt = stmt.where(OperationCase.id.in_(case_ids))
    cases = session.execute(stmt).scalars().all()

    if rebuild:
        if case_ids:
            session.execute(delete(AgentProposal).where(AgentProposal.case_id.in_(case_ids)))
        else:
            session.execute(delete(AgentProposal))
        session.commit()
    existing = {
        p.case_id: p for p in session.execute(select(AgentProposal)).scalars().all()
    }
    created = 0
    blocked = 0
    shadow = 0
    countable = 0
    for case in cases:
        if case.primary_cause is None:
            continue  # 还没打标
        countable += 1
        proposal = existing.get(case.id) if not rebuild else None
        if proposal is None:
            proposal = propose_for_case(session, case)
            created += 1
        else:
            proposal.action = action_agent(case, diagnosis_agent(case))
            proposal.diagnosis = diagnosis_agent(case)
        session.flush()
        gate_result = evaluate_gates(case, proposal, session)
        proposal.gate_result = gate_result
        # final_mode 由 gates.yml（闸门）+ taxonomy.yml（风险/执行边界）共同决定
        mode = gate_result.get("final_mode", "blocked")
        if mode == "auto":
            proposal.status = "auto_executed"
        elif mode == "blocked":
            proposal.status = "blocked"
            blocked += 1
        else:
            proposal.status = "shadow"
            shadow += 1
    session.commit()
    return {
        "cases": len(cases),
        "labeled": countable,
        "created": created,
        "shadow": shadow,
        "blocked": blocked,
        "gates": len(domain_config.gates().get("gates") or []),
        "auto_execute_enabled": bool((domain_config.gates().get("auto_execute") or {}).get("enabled", False)),
    }
