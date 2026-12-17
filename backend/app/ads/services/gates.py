# -*- coding: utf-8 -*-
"""P5 七条闸门：定义与阈值全部读 domain/gates.yml，代码只负责判定。

闸门全过 + exec_mode=auto 才允许自动执行；exec_mode=block 的高风险动作（加/降预算、
定向调整、删除类结构操作）即使闸门全过也只能进人工审批；其余进影子模式。
"""
from __future__ import annotations

from typing import Any, Callable

from app.ads.domain import config as domain_config
from app.ads.models import OperationCase, AgentProposal

from .agents import ACTION_BY_CAUSE, ALLOWED_ACTIONS


def _check_data_maturity(case: OperationCase, proposal: AgentProposal, p: dict[str, Any]) -> tuple[bool, str]:
    need = int(p.get("maturity_days", 14))
    days = int(case.data_maturity_days or 0)
    return bool(case.is_mature) and days >= need, f"maturity={days} days，需 ≥{need}"


def _check_evidence_complete(case: OperationCase, proposal: AgentProposal, p: dict[str, Any]) -> tuple[bool, str]:
    ok = bool(case.before_metrics) and bool(case.after_metrics) and case.verdict != "unknown"
    return ok, f"before={bool(case.before_metrics)} after={bool(case.after_metrics)} verdict={case.verdict}"


def _check_label_ready(case: OperationCase, proposal: AgentProposal, p: dict[str, Any]) -> tuple[bool, str]:
    cause = (proposal.diagnosis or {}).get("primary_cause")
    exclude = tuple(p.get("exclude_causes") or ())
    return cause not in (None, *exclude), f"primary_cause={cause}"


def _check_action_allowed(case: OperationCase, proposal: AgentProposal, p: dict[str, Any]) -> tuple[bool, str]:
    action = proposal.action or {}
    at = action.get("action_type")
    cause = (proposal.diagnosis or {}).get("primary_cause") or ""
    expected = ACTION_BY_CAUSE.get(cause)
    return at in ALLOWED_ACTIONS and at == expected, f"action={at}, expected={expected}"


def _check_bounds_guard(case: OperationCase, proposal: AgentProposal, p: dict[str, Any]) -> tuple[bool, str]:
    limit = float(p.get("max_change_pct", 0.50))
    pct = (proposal.action or {}).get("params", {}).get("change_pct", 0) or 0
    return abs(float(pct)) <= limit, f"change_pct={pct} ≤ {limit}"


def _check_risk_guard(case: OperationCase, proposal: AgentProposal, p: dict[str, Any]) -> tuple[bool, str]:
    min_conf = float(p.get("min_confidence", 0.50))
    conf = float(proposal.confidence or 0.0)
    ok = case.verdict != "negative" and conf >= min_conf
    return ok, f"verdict={case.verdict}, confidence={conf} ≥ {min_conf}"


def _check_review_cleared(case: OperationCase, proposal: AgentProposal, p: dict[str, Any]) -> tuple[bool, str]:
    allow = set(p.get("allow_status") or ("approved", "modified", "auto_approved"))
    return case.review_status in allow, f"review_status={case.review_status}"


CHECKS: dict[str, Callable[[OperationCase, AgentProposal, dict[str, Any]], tuple[bool, str]]] = {
    "data_maturity": _check_data_maturity,
    "evidence_complete": _check_evidence_complete,
    "label_ready": _check_label_ready,
    "action_allowed": _check_action_allowed,
    "bounds_guard": _check_bounds_guard,
    "risk_guard": _check_risk_guard,
    "review_cleared": _check_review_cleared,
}


def exec_policy(proposal: AgentProposal) -> dict[str, Any]:
    """Agent 动作的执行边界：block / shadow / auto。"""
    action_type = (proposal.action or {}).get("action_type") or ""
    meta = domain_config.agent_action_meta(action_type)
    auto_cfg = domain_config.gates().get("auto_execute") or {}
    forbidden = set(auto_cfg.get("forbidden_actions") or ())
    mode = meta.get("exec_mode") or ("block" if action_type in forbidden else "shadow")
    if not auto_cfg.get("enabled", False) and mode == "auto":
        mode = "shadow"
    return {
        "action_type": action_type,
        "risk": meta.get("risk", "medium"),
        "exec_mode": mode,
    }


def evaluate_gates(case: OperationCase, proposal: AgentProposal, session=None) -> dict[str, Any]:
    specs = domain_config.gates().get("gates") or []
    gates: list[dict[str, Any]] = []
    for spec in specs:
        if not spec.get("enabled", True):
            continue
        gid = spec["id"]
        check = CHECKS.get(gid)
        if check is None:
            gates.append({"name": gid, "label": spec.get("label", gid), "passed": False, "reason": "未知闸门（检查函数缺失）"})
            continue
        try:
            passed, reason = check(case, proposal, spec.get("params") or {})
        except Exception as exc:  # noqa: BLE001 - 单条闸门异常不应中断整批
            passed, reason = False, f"判定异常: {type(exc).__name__}: {exc}"
        gates.append({"name": gid, "label": spec.get("label", gid), "passed": bool(passed), "reason": reason})

    policy = exec_policy(proposal)
    gates_all_passed = all(g["passed"] for g in gates)
    if not gates_all_passed:
        final_mode = "blocked"
    elif policy["exec_mode"] == "auto":
        final_mode = "auto"
    elif policy["exec_mode"] == "block":
        final_mode = "blocked"
    else:
        final_mode = "shadow"

    return {
        "all_passed": gates_all_passed,
        "gates": gates,
        "failed": [g["name"] for g in gates if not g["passed"]],
        "passed_count": sum(1 for g in gates if g["passed"]),
        "total": len(gates),
        "risk": policy["risk"],
        "exec_mode": policy["exec_mode"],
        "final_mode": final_mode,
    }
