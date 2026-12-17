# -*- coding: utf-8 -*-
"""S5 粗打标：规则 + 理由库记忆 + LLM（统一 core.llm），label_cache 双写。"""
from __future__ import annotations

import json
from collections import Counter, defaultdict
from datetime import date
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ads.domain import config as domain_config
from app.ads.models import (
    DimTargetSetting,
    LabelCache,
    LabelReason,
    OperationCase,
    SnapshotEntityDaily,
)
from app.config import get_settings
from app.core import llm

from . import rules

PROMPT_VERSION = "classify_v1"
LABEL_VERSION = "v1"

SYSTEM_PROMPT = (
    "你是资深 Google Ads 投放分析助手。给定一次账户操作及其前窗口指标，请完成粗打标：\n"
    "1) primary_cause 从给定 cause 列表中选择最可能的根因；\n"
    "2) intent_code 从给定 intent 列表中选择操作意图；\n"
    "3) 不确定时降低 confidence（0~1），并列出 secondary_causes；\n"
    "4) 只输出 JSON，不要解释性的多余文字。"
)


class ClassifyOutput(BaseModel):
    primary_cause: str
    intent_code: str
    secondary_causes: list[str] = Field(default_factory=list)
    confidence: float = Field(ge=0.0, le=1.0)
    rationale: str = ""


def signature(case: OperationCase) -> str:
    syms = ",".join(sorted(case.symptoms or []))
    return f"{case.operation_type_code}|{syms}"


def build_memory(session: Session) -> dict[str, dict[str, Any]]:
    """从 label_reason 构建「签名 → 纠正后的根因/意图」记忆。"""
    counts: dict[str, Counter] = defaultdict(Counter)
    intents: dict[str, Counter] = defaultdict(Counter)
    for (evidence,) in session.execute(select(LabelReason.evidence)):
        if not isinstance(evidence, dict):
            continue
        sig = evidence.get("signature")
        cause = evidence.get("correct_primary_cause")
        if not sig or not cause:
            continue
        counts[sig][cause] += 1
        intent = evidence.get("correct_intent_code")
        if intent:
            intents[sig][intent] += 1
    memory: dict[str, dict[str, Any]] = {}
    for sig, cnt in counts.items():
        cause, n = cnt.most_common(1)[0]
        intent = intents[sig].most_common(1)[0][0] if intents[sig] else rules.INTENT_BY_CAUSE.get(cause, "other")
        memory[sig] = {"cause": cause, "intent": intent, "count": sum(cnt.values())}
    return memory


def _build_campaign_targets(session: Session):
    camp_target: dict[tuple[str, str, date], tuple[float | None, float | None]] = {}
    ag_parent: dict[tuple[str, str], str] = {}
    stmt = select(
        SnapshotEntityDaily.customer_id,
        SnapshotEntityDaily.entity_level,
        SnapshotEntityDaily.entity_id,
        SnapshotEntityDaily.parent_id,
        SnapshotEntityDaily.stat_date,
        SnapshotEntityDaily.attrs,
    ).where(SnapshotEntityDaily.entity_level.in_(("campaign", "ad_group")))
    for r in session.execute(stmt):
        if r.entity_level == "campaign":
            attrs = r.attrs or {}
            tr = attrs.get("target_roas")
            tc = attrs.get("target_cpa_micros")
            camp_target[(r.customer_id, r.entity_id, r.stat_date)] = (
                float(tr) if tr is not None else None,
                (float(tc) / 1_000_000.0) if tc is not None else None,
            )
        else:
            ag_parent[(r.customer_id, r.entity_id)] = r.parent_id
    return camp_target, ag_parent


def _account_defaults(session: Session) -> dict[str, tuple[float, float]]:
    out: dict[str, tuple[float, float]] = {}
    for r in session.execute(
        select(DimTargetSetting).where(DimTargetSetting.scope_level == "account")
    ).scalars():
        out[r.customer_id] = (float(r.target_roas or 4.0), float(r.target_cpa or 25.0))
    return out


def resolve_targets(
    case: OperationCase,
    camp_target: dict[tuple[str, str, date], tuple[float | None, float | None]],
    ag_parent: dict[tuple[str, str], str],
    account_defaults: dict[str, tuple[float, float]],
) -> tuple[float, float]:
    if case.entity_level == "campaign":
        cid = case.entity_id
    elif case.entity_level == "ad_group":
        cid = case.parent_id
    else:
        cid = ag_parent.get((case.customer_id, case.parent_id)) if case.parent_id else None
    tr, tc = (None, None)
    if cid:
        tr, tc = camp_target.get((case.customer_id, cid, case.stat_date), (None, None))
    d_roas, d_cpa = account_defaults.get(case.customer_id, (4.0, 25.0))
    return (tr if tr else d_roas, tc if tc else d_cpa)


def build_user_prompt(case: OperationCase, symptoms: list[str], target_roas: float, target_cpa: float) -> str:
    causes_cfg = domain_config.causes()
    causes_list = [c["code"] for c in causes_cfg.get("causes", [])]
    intents_list = [i["code"] for i in causes_cfg.get("intents", [])]
    b7 = (case.before_metrics or {}).get("7", {})
    b14 = (case.before_metrics or {}).get("14", {})
    payload = {
        "case_id": case.id,
        "stat_date": case.stat_date.isoformat() if case.stat_date else None,
        "customer_id": case.customer_id,
        "entity_level": case.entity_level,
        "entity_id": case.entity_id,
        "entity_name": case.entity_name,
        "operation_type_code": case.operation_type_code,
        "op_family": case.op_family,
        "op_direction": case.op_direction,
        "change_summary": case.change_summary,
        "lifecycle_stage": case.lifecycle_stage,
        "learning_state": case.learning_state,
        "before_7d": b7,
        "before_14d": b14,
        "target_roas": target_roas,
        "target_cpa": target_cpa,
        "symptoms": symptoms,
        "allowed_causes": causes_list,
        "allowed_intents": intents_list,
    }
    return (
        "请分析以下操作并输出 JSON：{primary_cause, intent_code, secondary_causes, confidence, rationale}\n"
        + "输入：\n"
        + json.dumps(payload, ensure_ascii=False)
    )


def _cache_key(case: OperationCase) -> str:
    return f"case:{case.id}:{case.operation_type_code}:{','.join(sorted(case.symptoms or []))}"


def _call_llm(session: Session, case: OperationCase, user_prompt: str) -> ClassifyOutput | None:
    settings = get_settings()
    try:
        out = llm.chat_json(
            settings.ads_llm_profile,
            system=SYSTEM_PROMPT,
            user=user_prompt,
            schema=ClassifyOutput,
            cache_key=_cache_key(case),
            prompt_version=PROMPT_VERSION,
        )
    except llm.LLMError:
        return None
    model = settings.ads_llm_model or llm.PROFILE_DEFAULTS.get(settings.ads_llm_profile, "")
    key = llm.build_cache_key(
        profile=settings.ads_llm_profile,
        model=model,
        prompt_version=PROMPT_VERSION,
        cache_key=_cache_key(case),
    )
    existing = session.execute(select(LabelCache).where(LabelCache.cache_key == key)).scalar_one_or_none()
    payload = out.model_dump()
    if existing is None:
        session.add(LabelCache(cache_key=key, payload=payload))
    else:
        existing.payload = payload
    return out


def classify_case(
    session: Session,
    case: OperationCase,
    *,
    memory: dict[str, dict[str, Any]],
    camp_target,
    ag_parent,
    account_defaults,
    baseline_ctr: dict[tuple[str, str], float],
    use_llm: bool,
) -> dict[str, Any]:
    target_roas, target_cpa = resolve_targets(case, camp_target, ag_parent, account_defaults)
    maturity = case.data_maturity_days if case.data_maturity_days is not None else 0
    syms = rules.detect_symptoms(
        case.before_metrics or {},
        baseline_ctr=baseline_ctr.get((case.customer_id, case.entity_level)),
        context_flags=[],
        maturity_days=maturity,
        target_roas=target_roas,
        target_cpa=target_cpa,
    )
    rule = rules.rule_label(syms, op_family=case.op_family, op_direction=case.op_direction)
    sig = f"{case.operation_type_code}|{','.join(sorted(syms))}"

    source = "rule"
    label = dict(rule)
    confidence = float(rule["confidence"])

    mem = memory.get(sig)
    if mem:
        label = {
            "primary_cause": mem["cause"],
            "intent_code": mem["intent"],
            "secondary_causes": rule.get("secondary_causes", []),
        }
        confidence = 0.90
        source = "memory"
    elif use_llm:
        prompt = build_user_prompt(case, syms, target_roas, target_cpa)
        out = _call_llm(session, case, prompt)
        if out is not None:
            label = {
                "primary_cause": out.primary_cause,
                "intent_code": out.intent_code,
                "secondary_causes": out.secondary_causes,
            }
            confidence = float(out.confidence)
            source = "llm"
            if out.primary_cause != rule["primary_cause"]:
                confidence = round(max(0.30, confidence * 0.85), 4)

    case.symptoms = syms
    case.primary_cause = label["primary_cause"]
    case.intent_code = label["intent_code"]
    case.secondary_causes = label.get("secondary_causes") or []
    case.label_confidence = round(min(1.0, max(0.0, confidence)), 4)
    case.label_source = source
    case.label_version = LABEL_VERSION
    case.prompt_version = PROMPT_VERSION
    return {
        "signature": sig,
        "source": source,
        "primary_cause": case.primary_cause,
        "intent_code": case.intent_code,
        "confidence": case.label_confidence,
        "symptoms": syms,
    }


def is_training_eligible(case: OperationCase) -> bool:
    """训练集准入：数据成熟（>=14 天）且未命中「数据未成熟」假症状。"""
    if not case.is_mature:
        return False
    if case.data_maturity_days is not None and case.data_maturity_days < 14:
        return False
    if "immature_data" in (case.symptoms or []):
        return False
    return True


def is_human_locked(case: OperationCase) -> bool:
    """人工审核已定稿的标签不得被重跑覆盖（学习曲线每轮都会重跑 classify）。"""
    return case.label_source == "human" or case.review_status in ("approved", "modified", "rejected")


def classify_all(session: Session, use_llm: bool | None = None) -> dict[str, Any]:
    settings = get_settings()
    if use_llm is None:
        use_llm = bool(settings.deepseek_api_key if settings.ads_llm_profile == "deepseek" else settings.openai_api_key)

    memory = build_memory(session)
    camp_target, ag_parent = _build_campaign_targets(session)
    account_defaults = _account_defaults(session)

    cases = session.execute(select(OperationCase)).scalars().all()

    # 基线 CTR：按 (customer, level) 取各 case before_14d ctr 的均值
    ctr_buckets: dict[tuple[str, str], list[float]] = defaultdict(list)
    for c in cases:
        ctr = ((c.before_metrics or {}).get("14") or {}).get("ctr")
        if ctr:
            ctr_buckets[(c.customer_id, c.entity_level)].append(float(ctr))
    baseline_ctr = {k: sum(v) / len(v) for k, v in ctr_buckets.items() if v}

    stats: dict[str, Any] = {"cases": len(cases), "by_source": {}, "by_cause": {}, "human_locked": 0}
    for case in cases:
        if is_human_locked(case):
            stats["human_locked"] += 1
            stats["by_source"]["human"] = stats["by_source"].get("human", 0) + 1
            stats["by_cause"][case.primary_cause or ""] = stats["by_cause"].get(case.primary_cause or "", 0) + 1
            continue
        res = classify_case(
            session,
            case,
            memory=memory,
            camp_target=camp_target,
            ag_parent=ag_parent,
            account_defaults=account_defaults,
            baseline_ctr=baseline_ctr,
            use_llm=bool(use_llm),
        )
        stats["by_source"][res["source"]] = stats["by_source"].get(res["source"], 0) + 1
        stats["by_cause"][res["primary_cause"]] = stats["by_cause"].get(res["primary_cause"], 0) + 1
    session.commit()
    stats["use_llm"] = bool(use_llm)
    stats["memory_signatures"] = len(memory)
    return stats
