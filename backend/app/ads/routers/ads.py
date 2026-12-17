# -*- coding: utf-8 -*-
"""ads 域 API：overview / cases / review / playbooks / agent / eval 曲线。"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.ads.models import (
    AgentProposal,
    AnalysisMessage,
    AnalysisSession,
    EvalSet,
    LabelReason,
    MeetingRecord,
    OperationCase,
    Playbook,
    ProductAnalysis,
)
from app.ads.domain import config as domain_config
from app.ads.services import evalkit, playbooks as playbook_service, review as review_service
from app.ads.services import imports as imports_service
from app.models.database import get_db

router = APIRouter(prefix="/api/ads", tags=["ads"])


def _f(v: Any) -> float | None:
    if v is None:
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _case_summary(c: OperationCase) -> dict[str, Any]:
    b7 = (c.before_metrics or {}).get("7") or {}
    return {
        "id": c.id,
        "stat_date": c.stat_date.isoformat() if c.stat_date else None,
        "customer_id": c.customer_id,
        "entity_level": c.entity_level,
        "entity_id": c.entity_id,
        "entity_name": c.entity_name,
        "operation_type_code": c.operation_type_code,
        "op_family": c.op_family,
        "op_direction": c.op_direction,
        "change_summary": c.change_summary,
        "lifecycle_stage": c.lifecycle_stage,
        "learning_state": c.learning_state,
        "primary_cause": c.primary_cause,
        "intent_code": c.intent_code,
        "label_confidence": _f(c.label_confidence),
        "label_source": c.label_source,
        "symptoms": c.symptoms or [],
        "verdict": c.verdict,
        "reward_14d": _f(c.reward_14d),
        "reward_28d": _f(c.reward_28d),
        "is_mature": c.is_mature,
        "data_maturity_days": c.data_maturity_days,
        "review_status": c.review_status,
        "review_priority": _f(c.review_priority),
        "before_7d_cost": b7.get("cost"),
    }


@router.get("/health")
def ads_health():
    return {"status": "ok", "domain": "ads"}


@router.get("/meta")
def ads_meta():
    """配置驱动的分类词表：原因/意图/症状/支撑证据指标，供前端下拉与复选渲染。"""
    cfg = domain_config.causes()
    causes = cfg.get("causes", [])
    intents = cfg.get("intents", [])
    symptoms = cfg.get("symptoms", [])
    evidence_metrics = cfg.get("evidence_metrics", [])
    return {
        "causes": [{"code": c["code"], "label": c.get("label", c["code"])} for c in causes],
        "intents": [{"code": i["code"], "label": i.get("label", i["code"])} for i in intents],
        "symptoms": [{"code": s["code"], "label": s.get("label", s["code"])} for s in symptoms],
        "evidence_metrics": [{"code": m["code"], "label": m.get("label", m["code"])} for m in evidence_metrics],
    }


def _norm_action(action_type: str | None) -> tuple[str, str]:
    """把 Agent 动作码 / 账户操作码统一成 (family, direction) 用于一致率比对。"""
    code = (action_type or "").strip()
    if not code:
        return ("", "")
    parts = code.split(".")
    family = parts[0]
    direction = parts[1] if len(parts) > 1 else ""
    if family == "status" and direction in ("pause", "enable"):
        return (family, direction)
    if family == "keyword":
        return (family, direction if direction in ("add", "remove", "change") else "change")
    return (family, direction)


def _shadow_summary(db: Session, sample_limit: int = 8) -> dict[str, Any]:
    """影子模式：Agent 建议 vs 投手真实操作的一致率 + 闸门逐条通过率。"""
    rows = db.execute(
        select(AgentProposal, OperationCase).join(OperationCase, OperationCase.id == AgentProposal.case_id)
    ).all()
    total = len(rows)
    consistent = 0
    strict_consistent = 0
    shadow_cnt = 0
    vindicated = 0
    gate_stat: dict[str, dict[str, Any]] = {}
    exec_modes: dict[str, int] = {}
    statuses: dict[str, int] = {}
    all_passed = 0
    disagreements: list[dict[str, Any]] = []
    by_family: dict[str, dict[str, int]] = {}

    for p, c in rows:
        gr = p.gate_result or {}
        statuses[p.status] = statuses.get(p.status, 0) + 1
        if gr.get("all_passed"):
            all_passed += 1
        mode = gr.get("exec_mode") or "shadow"
        exec_modes[mode] = exec_modes.get(mode, 0) + 1
        for g in gr.get("gates") or []:
            st = gate_stat.setdefault(g["name"], {"name": g["name"], "label": g.get("label", g["name"]), "passed": 0, "total": 0})
            st["total"] += 1
            if g.get("passed"):
                st["passed"] += 1

        agent = _norm_action((p.action or {}).get("action_type"))
        human = _norm_action(c.operation_type_code)
        agree_family = agent[0] == human[0] and bool(agent[0])
        agree_strict = agent == human
        fam = human[0] or agent[0]
        bucket = by_family.setdefault(fam, {"total": 0, "consistent": 0, "strict": 0})
        bucket["total"] += 1
        if agree_strict:
            strict_consistent += 1
            bucket["strict"] += 1
        if agree_family:
            consistent += 1
            bucket["consistent"] += 1
            if p.status == "shadow":
                shadow_cnt += 1
            continue
        # 分歧：Agent 建议 vs 投手决策，若投手操作事后 verdict=negative，则 Agent 说对了
        human_wrong = c.verdict == "negative"
        if human_wrong:
            vindicated += 1
        if len(disagreements) < sample_limit or human_wrong:
            disagreements.append(
                {
                    "case_id": c.id,
                    "entity_level": c.entity_level,
                    "entity_name": c.entity_name or c.entity_id,
                    "stat_date": c.stat_date.isoformat() if c.stat_date else None,
                    "human_action": c.operation_type_code,
                    "agent_action": (p.action or {}).get("action_type"),
                    "human_cause": c.primary_cause,
                    "agent_cause": (p.diagnosis or {}).get("primary_cause"),
                    "agent_confidence": _f(p.confidence),
                    "verdict": c.verdict,
                    "reward_14d": _f(c.reward_14d),
                    "agent_vindicated": human_wrong,
                }
            )
    disagreements.sort(key=lambda d: (not d["agent_vindicated"], d["agent_confidence"] or 0), reverse=False)
    gates = []
    for st in sorted(gate_stat.values(), key=lambda s: s["name"]):
        gates.append({**st, "pass_rate": round(st["passed"] / st["total"], 4) if st["total"] else None})
    return {
        "total": total,
        "consistent": consistent,
        "strict_consistent": strict_consistent,
        "consistency_rate": round(consistent / total, 4) if total else None,
        "strict_rate": round(strict_consistent / total, 4) if total else None,
        "disagreements": total - consistent,
        "agent_vindicated": vindicated,
        "vindicated_rate": round(vindicated / (total - consistent), 4) if total > consistent else None,
        "shadow_status_count": shadow_cnt,
        "gates_all_passed": all_passed,
        "gates": gates,
        "exec_modes": exec_modes,
        "proposal_status": statuses,
        "by_family": [
            {
                "family": f,
                **v,
                "rate": round(v["consistent"] / v["total"], 4) if v["total"] else None,
                "strict_rate": round(v["strict"] / v["total"], 4) if v["total"] else None,
            }
            for f, v in sorted(by_family.items(), key=lambda kv: kv[1]["total"], reverse=True)
        ],
        "samples": disagreements,
    }


@router.get("/overview")
def overview(db: Session = Depends(get_db)):
    total = db.scalar(select(func.count()).select_from(OperationCase)) or 0
    verdicts = dict(db.execute(select(OperationCase.verdict, func.count()).group_by(OperationCase.verdict)).all())
    review = dict(db.execute(select(OperationCase.review_status, func.count()).group_by(OperationCase.review_status)).all())
    sources = dict(db.execute(select(OperationCase.label_source, func.count()).group_by(OperationCase.label_source)).all())
    causes = db.execute(
        select(OperationCase.primary_cause, func.count())
        .where(OperationCase.primary_cause.is_not(None))
        .group_by(OperationCase.primary_cause)
        .order_by(func.count().desc())
    ).all()
    proposals = dict(db.execute(select(AgentProposal.status, func.count()).group_by(AgentProposal.status)).all())
    pending = review.get("pending", 0)
    high_priority = db.scalar(
        select(func.count()).select_from(OperationCase).where(
            OperationCase.review_status == "pending", OperationCase.review_priority >= 60
        )
    ) or 0
    golden = db.execute(select(EvalSet).where(EvalSet.kind == "golden")).scalars().first()
    curves = evalkit.get_curves(db)["rounds"]
    shadow = _shadow_summary(db)
    return {
        "total_cases": total,
        "verdicts": verdicts,
        "review_status": review,
        "label_sources": sources,
        "top_causes": [{"cause": c, "count": n} for c, n in causes[:12]],
        "proposals": proposals,
        "pending_review": pending,
        "high_priority_pending": high_priority,
        "golden_set": {"id": golden.id, "name": golden.name, "sample_size": golden.sample_size} if golden else None,
        "latest_eval": curves[-1] if curves else None,
        "rounds": len(curves),
        "shadow": {
            "consistency_rate": shadow["consistency_rate"],
            "strict_rate": shadow["strict_rate"],
            "consistent": shadow["consistent"],
            "total": shadow["total"],
            "disagreements": shadow["disagreements"],
            "agent_vindicated": shadow["agent_vindicated"],
            "vindicated_rate": shadow["vindicated_rate"],
            "gates_all_passed": shadow["gates_all_passed"],
            "gates": shadow["gates"],
            "exec_modes": shadow["exec_modes"],
            "proposal_status": shadow["proposal_status"],
        },
    }


@router.get("/shadow/summary")
def shadow_summary(sample_limit: int = Query(20, ge=1, le=100), db: Session = Depends(get_db)):
    """影子模式报告：一致率 + 分歧案例（含谁对）+ 7 条闸门逐条通过率。"""
    data = _shadow_summary(db, sample_limit=sample_limit)
    return data


@router.get("/cases")
def list_cases(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    review_status: str | None = None,
    verdict: str | None = None,
    cause: str | None = None,
    customer_id: str | None = None,
    entity_level: str | None = None,
    q: str | None = None,
    db: Session = Depends(get_db),
):
    stmt = select(OperationCase)
    conds = []
    if review_status:
        conds.append(OperationCase.review_status == review_status)
    if verdict:
        conds.append(OperationCase.verdict == verdict)
    if cause:
        conds.append(OperationCase.primary_cause == cause)
    if customer_id:
        conds.append(OperationCase.customer_id == customer_id)
    if entity_level:
        conds.append(OperationCase.entity_level == entity_level)
    if q:
        conds.append(
            or_(
                OperationCase.entity_name.ilike(f"%{q}%"),
                OperationCase.entity_id.ilike(f"%{q}%"),
                OperationCase.operation_type_code.ilike(f"%{q}%"),
            )
        )
    if conds:
        stmt = stmt.where(*conds)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.execute(
        stmt.order_by(OperationCase.stat_date.desc(), OperationCase.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).scalars().all()
    return {"total": total, "page": page, "page_size": page_size, "items": [_case_summary(c) for c in rows]}


@router.get("/review/queue")
def review_queue(limit: int = Query(30, ge=1, le=200), db: Session = Depends(get_db)):
    rows = db.execute(
        select(OperationCase)
        .where(OperationCase.review_status == "pending")
        .order_by(OperationCase.review_priority.desc(), OperationCase.stat_date.desc())
        .limit(limit)
    ).scalars().all()
    return {"items": [_case_summary(c) for c in rows], "count": len(rows)}


@router.get("/cases/{case_id}")
def case_detail(case_id: int, db: Session = Depends(get_db)):
    c = db.get(OperationCase, case_id)
    if c is None:
        raise HTTPException(status_code=404, detail="case not found")
    reasons = db.execute(
        select(LabelReason).where(LabelReason.case_id == case_id).order_by(LabelReason.id.desc())
    ).scalars().all()
    proposals = db.execute(
        select(AgentProposal).where(AgentProposal.case_id == case_id).order_by(AgentProposal.id.desc())
    ).scalars().all()
    return {
        **_case_summary(c),
        "changed_fields": c.changed_fields or [],
        "secondary_causes": c.secondary_causes or [],
        "prompt_version": c.prompt_version,
        "label_version": c.label_version,
        "before_metrics": c.before_metrics,
        "after_metrics": c.after_metrics,
        "control_group": c.control_group,
        "reward_7d": _f(c.reward_7d),
        "delta_conversions_14d": _f(c.delta_conversions_14d),
        "delta_cost_14d": _f(c.delta_cost_14d),
        "reviewed_by": c.reviewed_by,
        "reviewed_at": c.reviewed_at.isoformat() if c.reviewed_at else None,
        "review_note": c.review_note,
        "truth": {
            "primary_cause": c.truth_primary_cause,
            "intent": c.truth_intent,
            "is_good_action": c.truth_is_good_action,
            "playbook": c.truth_playbook,
        },
        "reasons": [
            {
                "id": r.id,
                "reason_code": r.reason_code,
                "evidence": r.evidence,
                "free_text": r.free_text,
                "author_type": r.author_type,
                "created_by": r.created_by,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in reasons
        ],
        "proposals": [
            {
                "id": p.id,
                "agent_version": p.agent_version,
                "status": p.status,
                "confidence": _f(p.confidence),
                "action": p.action,
                "diagnosis": p.diagnosis,
                "evidence": p.evidence,
                "missing_info": p.missing_info,
                "gate_result": p.gate_result,
                "feedback_decision": p.feedback_decision,
                "human_reason_code": p.human_reason_code,
                "human_reason_text": p.human_reason_text,
                "created_at": p.created_at.isoformat() if p.created_at else None,
            }
            for p in proposals
        ],
    }


class ReviewIn(BaseModel):
    decision: str  # approved | rejected | modified
    primary_cause: str | None = None
    intent_code: str | None = None
    secondary_causes: list[str] | None = None
    reason_code: str | None = None
    reason_text: str | None = None
    evidence: list[str] | None = None  # 支撑该判断的指标字段，如 ["cost_7d","roas_14d"]
    note: str | None = None
    reviewer: str = "reviewer"


@router.post("/cases/{case_id}/review")
def submit_case_review(case_id: int, body: ReviewIn, db: Session = Depends(get_db)):
    try:
        return review_service.submit_review(
            db,
            case_id,
            decision=body.decision,
            primary_cause=body.primary_cause,
            intent_code=body.intent_code,
            secondary_causes=body.secondary_causes,
            reason_code=body.reason_code,
            reason_text=body.reason_text,
            evidence=body.evidence,
            reviewer=body.reviewer,
            note=body.note,
        )
    except KeyError:
        raise HTTPException(status_code=404, detail="case not found")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/playbooks")
def list_playbooks(db: Session = Depends(get_db)):
    rows = db.execute(select(Playbook).order_by(Playbook.support_cnt.desc())).scalars().all()
    return {
        "items": [
            {
                "id": p.id,
                "code": p.code,
                "family": p.family,
                "direction": p.direction,
                "condition_text": p.condition_text,
                "action_text": p.action_text,
                "support_cnt": p.support_cnt,
                "win_cnt": p.win_cnt,
                "status": p.status,
                "source": p.source,
            }
            for p in rows
        ]
    }


@router.post("/playbooks/refresh")
def refresh_playbooks(db: Session = Depends(get_db)):
    n = playbook_service.ensure_playbooks(db)
    return {"playbooks": n}


@router.get("/agent/proposals")
def list_proposals(
    status: str | None = None,
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
):
    stmt = select(AgentProposal, OperationCase).join(OperationCase, OperationCase.id == AgentProposal.case_id)
    if status:
        stmt = stmt.where(AgentProposal.status == status)
    rows = db.execute(stmt.order_by(AgentProposal.id.desc()).limit(limit)).all()
    items = []
    for p, c in rows:
        items.append(
            {
                "id": p.id,
                "case_id": p.case_id,
                "case": _case_summary(c),
                "agent_version": p.agent_version,
                "status": p.status,
                "confidence": _f(p.confidence),
                "action": p.action,
                "diagnosis": p.diagnosis,
                "evidence": p.evidence,
                "missing_info": p.missing_info,
                "gate_result": p.gate_result,
                "feedback_decision": p.feedback_decision,
                "human_reason_code": p.human_reason_code,
                "human_reason_text": p.human_reason_text,
            }
        )
    return {"items": items, "count": len(items)}


class ProposalFeedbackIn(BaseModel):
    decision: str  # accepted | rejected
    reason_code: str | None = None
    reason_text: str | None = None
    reviewer: str = "reviewer"


@router.post("/agent/proposals/{proposal_id}/feedback")
def proposal_feedback(proposal_id: int, body: ProposalFeedbackIn, db: Session = Depends(get_db)):
    p = db.get(AgentProposal, proposal_id)
    if p is None:
        raise HTTPException(status_code=404, detail="proposal not found")
    decision = (body.decision or "").strip().lower()
    if decision not in ("accepted", "rejected"):
        raise HTTPException(status_code=400, detail="decision must be accepted|rejected")
    from datetime import datetime

    p.feedback_decision = decision
    p.human_reason_code = body.reason_code
    p.human_reason_text = body.reason_text
    p.feedback_at = datetime.now()
    p.status = "approved" if decision == "accepted" else "rejected"
    db.commit()
    return {"id": p.id, "status": p.status, "feedback_decision": p.feedback_decision}


@router.get("/eval/curves")
def eval_curves(db: Session = Depends(get_db)):
    golden = db.execute(select(EvalSet).where(EvalSet.kind == "golden")).scalars().first()
    data = evalkit.get_curves(db)
    data["golden_set"] = {"id": golden.id, "name": golden.name, "sample_size": golden.sample_size} if golden else None
    return data


# ============================================================================
# AI 广告投放助手：分析会话 / 产品广告分析审核 / 资料库会议记录
# ============================================================================


def _session_summary(s: AnalysisSession) -> dict[str, Any]:
    return {
        "id": s.id,
        "session_type": s.session_type,
        "title": s.title,
        "sku": s.sku,
        "product_name": s.product_name,
        "account_id": s.account_id,
        "account_name": s.account_name,
        "participants": s.participants or [],
        "analysis_date": s.analysis_date.isoformat() if s.analysis_date else None,
        "status": s.status,
        "conclusion": s.conclusion,
        "tags": s.tags or [],
        "refs_count": s.refs_count,
        "message_count": s.message_count,
    }


@router.get("/analysis/sessions")
def list_analysis_sessions(
    session_type: str | None = None,
    sku: str | None = None,
    q: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
):
    stmt = select(AnalysisSession)
    conds = []
    if session_type:
        stmt = stmt.where(AnalysisSession.session_type == session_type)
    if sku:
        stmt = stmt.where(AnalysisSession.sku == sku)
    if q:
        conds.append(
            or_(
                AnalysisSession.title.ilike(f"%{q}%"),
                AnalysisSession.product_name.ilike(f"%{q}%"),
                AnalysisSession.conclusion.ilike(f"%{q}%"),
            )
        )
    if conds:
        stmt = stmt.where(*conds)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = (
        db.execute(
            stmt.order_by(AnalysisSession.analysis_date.desc(), AnalysisSession.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        .scalars()
        .all()
    )
    by_type = dict(db.execute(select(AnalysisSession.session_type, func.count()).group_by(AnalysisSession.session_type)).all())
    return {"total": total, "page": page, "page_size": page_size, "by_type": by_type, "items": [_session_summary(s) for s in rows]}


@router.get("/analysis/sessions/{session_id}")
def analysis_session_detail(session_id: int, db: Session = Depends(get_db)):
    s = db.get(AnalysisSession, session_id)
    if s is None:
        raise HTTPException(status_code=404, detail="session not found")
    msgs = (
        db.execute(select(AnalysisMessage).where(AnalysisMessage.session_id == session_id).order_by(AnalysisMessage.seq.asc()))
        .scalars()
        .all()
    )
    pa = db.execute(select(ProductAnalysis).where(ProductAnalysis.sku == s.sku).order_by(ProductAnalysis.id.desc())).scalars().first()
    return {
        **_session_summary(s),
        "messages": [
            {"id": m.id, "seq": m.seq, "role": m.role, "speaker": m.speaker, "content": m.content, "refs": m.refs or {}}
            for m in msgs
        ],
        "product_analysis": (
            {
                "id": pa.id,
                "summary": pa.summary,
                "review_status": pa.review_status,
                "correctness": pa.correctness,
                "value_rating": pa.value_rating,
                "confidence": _f(pa.confidence),
            }
            if pa
            else None
        ),
    }


def _pa_summary(p: ProductAnalysis) -> dict[str, Any]:
    return {
        "id": p.id,
        "sku": p.sku,
        "product_name": p.product_name,
        "category": p.category,
        "account_id": p.account_id,
        "account_name": p.account_name,
        "campaign_id": p.campaign_id,
        "campaign_name": p.campaign_name,
        "period_start": p.period_start.isoformat() if p.period_start else None,
        "period_end": p.period_end.isoformat() if p.period_end else None,
        "generated_at": p.generated_at.isoformat() if p.generated_at else None,
        "generator": p.generator,
        "version": p.version,
        "summary": p.summary,
        "diagnosis": p.diagnosis or [],
        "metrics_snapshot": p.metrics_snapshot or {},
        "recommendations": p.recommendations or [],
        "confidence": _f(p.confidence),
        "cited_session_ids": p.cited_session_ids or [],
        "cited_case_ids": p.cited_case_ids or [],
        "review_status": p.review_status,
        "correctness": p.correctness,
        "value_rating": p.value_rating,
        "reason_code": p.reason_code,
        "comment": p.comment,
        "reviewer": p.reviewer,
        "reviewed_at": p.reviewed_at.isoformat() if p.reviewed_at else None,
    }


@router.get("/product-analyses/summary")
def product_analysis_summary(db: Session = Depends(get_db)):
    rows = db.execute(
        select(ProductAnalysis.review_status, ProductAnalysis.correctness, ProductAnalysis.value_rating)
    ).all()
    total = len(rows)
    by_status: dict[str, int] = {}
    for st, _c, _v in rows:
        by_status[st] = by_status.get(st, 0) + 1
    reviewed = [(c, v) for st, c, v in rows if st != "pending"]
    n_rev = len(reviewed)
    corr_score = sum(1.0 if c == "correct" else 0.5 if c == "partial" else 0.0 for c, _v in reviewed)
    val_score = sum(1.0 if v in ("high", "medium") else 0.0 for _c, v in reviewed)
    avg_conf = db.scalar(select(func.avg(ProductAnalysis.confidence)))
    return {
        "total": total,
        "by_status": by_status,
        "pending": by_status.get("pending", 0),
        "reviewed": n_rev,
        "accuracy_rate": round(corr_score / n_rev, 4) if n_rev else None,
        "value_rate": round(val_score / n_rev, 4) if n_rev else None,
        "avg_confidence": round(float(avg_conf), 4) if avg_conf is not None else None,
    }


@router.get("/product-analyses")
def list_product_analyses(
    review_status: str | None = None,
    correctness: str | None = None,
    value_rating: str | None = None,
    q: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    db: Session = Depends(get_db),
):
    stmt = select(ProductAnalysis)
    if review_status:
        stmt = stmt.where(ProductAnalysis.review_status == review_status)
    if correctness:
        stmt = stmt.where(ProductAnalysis.correctness == correctness)
    if value_rating:
        stmt = stmt.where(ProductAnalysis.value_rating == value_rating)
    if q:
        stmt = stmt.where(
            or_(
                ProductAnalysis.product_name.ilike(f"%{q}%"),
                ProductAnalysis.sku.ilike(f"%{q}%"),
                ProductAnalysis.summary.ilike(f"%{q}%"),
            )
        )
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = (
        db.execute(
            stmt.order_by(
                func.coalesce(ProductAnalysis.reviewed_at, ProductAnalysis.generated_at).desc(),
                ProductAnalysis.id.desc(),
            )
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        .scalars()
        .all()
    )
    return {"total": total, "page": page, "page_size": page_size, "items": [_pa_summary(p) for p in rows]}


@router.get("/product-analyses/{analysis_id}")
def product_analysis_detail(analysis_id: int, db: Session = Depends(get_db)):
    p = db.get(ProductAnalysis, analysis_id)
    if p is None:
        raise HTTPException(status_code=404, detail="analysis not found")
    return _pa_summary(p)


class ProductAnalysisReviewIn(BaseModel):
    review_status: str  # approved | rejected | partial
    correctness: str  # correct | partial | wrong
    value_rating: str  # high | medium | low | none
    reason_code: str | None = None
    comment: str | None = None
    reviewer: str = "reviewer"


@router.post("/product-analyses/{analysis_id}/review")
def review_product_analysis(analysis_id: int, body: ProductAnalysisReviewIn, db: Session = Depends(get_db)):
    p = db.get(ProductAnalysis, analysis_id)
    if p is None:
        raise HTTPException(status_code=404, detail="analysis not found")
    if body.review_status not in ("approved", "rejected", "partial", "pending"):
        raise HTTPException(status_code=400, detail="review_status must be approved|rejected|partial|pending")
    if body.correctness not in ("correct", "partial", "wrong"):
        raise HTTPException(status_code=400, detail="correctness must be correct|partial|wrong")
    if body.value_rating not in ("high", "medium", "low", "none"):
        raise HTTPException(status_code=400, detail="value_rating must be high|medium|low|none")
    p.review_status = body.review_status
    p.correctness = body.correctness
    p.value_rating = body.value_rating
    p.reason_code = body.reason_code
    p.comment = body.comment
    p.reviewer = body.reviewer or "reviewer"
    p.reviewed_at = datetime.now()
    db.commit()
    db.refresh(p)
    return _pa_summary(p)


# ---------------- 资料库 · 会议记录 ----------------


def _meeting_summary(m: MeetingRecord) -> dict[str, Any]:
    return {
        "id": m.id,
        "file_name": m.file_name,
        "title": m.title,
        "sku": m.sku,
        "meeting_date": m.meeting_date.isoformat() if m.meeting_date else None,
        "participants": m.participants,
        "file_size": m.file_size,
        "content_type": m.content_type,
        "summary": m.summary,
        "uploaded_by": m.uploaded_by,
        "created_at": m.created_at.isoformat() if m.created_at else None,
    }


@router.get("/meeting-records")
def list_meeting_records(limit: int = Query(50, ge=1, le=200), db: Session = Depends(get_db)):
    rows = db.execute(select(MeetingRecord).order_by(MeetingRecord.id.desc()).limit(limit)).scalars().all()
    return {"items": [_meeting_summary(m) for m in rows], "count": len(rows)}


@router.get("/meeting-records/{record_id}")
def meeting_record_detail(record_id: int, db: Session = Depends(get_db)):
    m = db.get(MeetingRecord, record_id)
    if m is None:
        raise HTTPException(status_code=404, detail="meeting record not found")
    return {**_meeting_summary(m), "text_content": m.text_content or ""}


@router.post("/meeting-records")
async def upload_meeting_record(
    file: UploadFile = File(...),
    title: str = Form(""),
    sku: str = Form(""),
    meeting_date: str = Form(""),
    participants: str = Form(""),
    uploaded_by: str = Form(""),
    db: Session = Depends(get_db),
):
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="文件为空")
    if len(raw) > 2 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="文件不能超过 2MB（会议记录请上传文本/纪要）")
    text = ""
    for enc in ("utf-8-sig", "utf-8", "gbk"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    plain = " ".join(text.split())
    summary = (plain[:160] + "…") if len(plain) > 160 else plain
    md: date | None = None
    if meeting_date.strip():
        try:
            md = date.fromisoformat(meeting_date.strip())
        except ValueError:
            md = None
    rec = MeetingRecord(
        file_name=file.filename or "meeting.txt",
        title=(title or "").strip() or (file.filename or "会议记录"),
        sku=(sku or "").strip() or None,
        meeting_date=md,
        participants=(participants or "").strip() or None,
        file_size=len(raw),
        content_type=file.content_type or "text/plain",
        text_content=text,
        summary=summary,
        uploaded_by=(uploaded_by or "").strip() or None,
    )
    db.add(rec)
    db.commit()
    db.refresh(rec)
    return _meeting_summary(rec)


@router.delete("/meeting-records/{record_id}")
def delete_meeting_record(record_id: int, db: Session = Depends(get_db)):
    m = db.get(MeetingRecord, record_id)
    if m is None:
        raise HTTPException(status_code=404, detail="meeting record not found")
    db.delete(m)
    db.commit()
    return {"deleted": record_id}


# ============================================================
# P8 接口导入：商家后台授权 → 拉取操作记录 → 图表
# ============================================================
class ImportConnectionCreate(BaseModel):
    platform: str  # amazon_ads | google_ads
    label: str
    account_id: str | None = None
    region: str | None = None
    credentials: dict[str, Any] | None = None
    customer_id: str | None = None  # 演示模式下绑定的本地账户


class SyncRequest(BaseModel):
    mode: str = "demo"  # demo | live
    days: int = 30


@router.get("/import/connections")
def list_import_connections(db: Session = Depends(get_db)):
    rows = imports_service.list_connections(db)
    return [
        {
            "id": r.id,
            "platform": r.platform,
            "label": r.label,
            "account_id": r.account_id,
            "region": r.region,
            "customer_id": r.customer_id,
            "credentials_masked": r.credentials_masked,
            "status": r.status,
            "error_message": r.error_message,
            "last_sync_at": r.last_sync_at.isoformat() if r.last_sync_at else None,
            "sync_count": r.sync_count,
            "stats": r.stats,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]


@router.post("/import/connections")
def create_import_connection(payload: ImportConnectionCreate, db: Session = Depends(get_db)):
    try:
        conn = imports_service.create_connection(
            db,
            platform=payload.platform,
            label=payload.label,
            account_id=payload.account_id,
            region=payload.region,
            credentials=payload.credentials,
            customer_id=payload.customer_id,
        )
        db.commit()
        return {
            "id": conn.id,
            "platform": conn.platform,
            "label": conn.label,
            "account_id": conn.account_id,
            "region": conn.region,
            "customer_id": conn.customer_id,
            "credentials_masked": conn.credentials_masked,
            "status": conn.status,
            "created_at": conn.created_at.isoformat() if conn.created_at else None,
        }
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc))


@router.delete("/import/connections/{connection_id}")
def delete_import_connection(connection_id: int, db: Session = Depends(get_db)):
    try:
        imports_service.delete_connection(db, connection_id)
        db.commit()
        return {"deleted": connection_id}
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/import/accounts")
def list_import_demo_accounts(db: Session = Depends(get_db)):
    return imports_service.list_demo_accounts(db)


@router.post("/import/connections/{connection_id}/sync")
def sync_import_connection(connection_id: int, payload: SyncRequest | None = None, db: Session = Depends(get_db)):
    payload = payload or SyncRequest()
    try:
        result = imports_service.sync_connection(db, connection_id, mode=payload.mode, days=payload.days)
        db.commit()
        return result
    except NotImplementedError as exc:
        db.rollback()
        raise HTTPException(status_code=501, detail=str(exc))
    except (KeyError, ValueError) as exc:
        db.rollback()
        conn = imports_service.get_connection(db, connection_id)
        if conn is not None:
            conn.status = "error"
            conn.error_message = str(exc)
            db.commit()
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        conn = imports_service.get_connection(db, connection_id)
        if conn is not None:
            conn.status = "error"
            conn.error_message = str(exc)
            db.commit()
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/import/overview")
def get_import_overview(connection_id: int | None = Query(default=None), db: Session = Depends(get_db)):
    return imports_service.get_overview(db, connection_id=connection_id)


@router.get("/import/records")
def get_import_records(
    connection_id: int | None = Query(default=None),
    family: str | None = Query(default=None),
    direction: str | None = Query(default=None),
    verdict: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=500),
    db: Session = Depends(get_db),
):
    return imports_service.list_records(
        db,
        connection_id,
        family=family,
        direction=direction,
        verdict=verdict,
        page=page,
        page_size=page_size,
    )

