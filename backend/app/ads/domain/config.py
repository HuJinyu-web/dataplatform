# -*- coding: utf-8 -*-
"""ads 域配置加载器（YAML）+ 变更字段 → 操作类型 的映射。"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

DOMAIN_DIR = Path(__file__).resolve().parent


@lru_cache(maxsize=None)
def _load(filename: str) -> dict:
    return yaml.safe_load((DOMAIN_DIR / filename).read_text(encoding="utf-8")) or {}


def taxonomy() -> dict:
    return _load("taxonomy.yml")


def families() -> dict[str, str]:
    return dict(taxonomy().get("families") or {})


@lru_cache(maxsize=None)
def operation_index() -> dict[str, dict]:
    return {op["code"]: dict(op) for op in taxonomy().get("operations", [])}


def lifecycle() -> dict:
    return _load("lifecycle.yml")


def causes() -> dict:
    return _load("causes.yml")


def formulas() -> dict:
    return _load("formulas.yml")


def evaluation() -> dict:
    return _load("evaluation.yml")


def gates() -> dict:
    return _load("gates.yml")


def agent_action_meta(action_type: str) -> dict:
    """Agent 建议动作的 risk / exec_mode（taxonomy.yml.agent_actions）。"""
    return dict((taxonomy().get("agent_actions") or {}).get(action_type) or {})


def op_risk(code: str) -> dict:
    """账户真实操作码的 risk / exec_mode / reversible。"""
    op = operation_index().get(code) or {}
    return {
        "risk": op.get("risk", "medium"),
        "exec_mode": op.get("exec_mode", "shadow"),
        "reversible": bool(op.get("reversible", True)),
    }


# 各层「状态」字段统一叫 status。全部 state 字段：
STATUS_FIELDS = ("status",)
BUDGET_FIELDS = ("budget_micros",)
BID_FIELDS = ("cpc_bid_micros", "target_cpa_micros", "target_roas")
TARGETING_FIELDS = ("geo_targets", "languages", "audience", "ad_schedule", "device_bid_modifiers")
CREATIVE_FIELDS = ("headline", "description", "final_url", "path")
KEYWORD_FIELDS = ("match_type",)

# 这些字段是系统记账，不算用户操作
IGNORED_FIELDS = ("updated_at", "etag", "id", "resource_name")


def op_code_for_created(level: str) -> str:
    if level == "ad":
        return "creative.add.ad"
    if level == "keyword":
        return "keyword.add.keyword"
    return f"structure.create.{level}"


def op_code_for_removed(level: str) -> str:
    return f"structure.remove.{level}"


def op_code_for_change(level: str, field: str, old: Any, new: Any) -> str | None:
    """把单字段变化映射到 taxonomy code；未知/忽略字段返回 None。"""
    if field in IGNORED_FIELDS or old == new:
        return None
    if field in STATUS_FIELDS:
        if new == "REMOVED":
            return op_code_for_removed(level)
        if new == "PAUSED":
            return f"status.pause.{level}"
        if new == "ACTIVE":
            return f"status.enable.{level}"
        return None
    if field in BUDGET_FIELDS and level == "campaign":
        return "budget.increase.campaign" if _num(new) > _num(old) else "budget.decrease.campaign"
    if field in BID_FIELDS:
        direction = "increase" if _num(new) > _num(old) else "decrease"
        return f"bid.{direction}.{level}"
    if field in TARGETING_FIELDS:
        return f"targeting.change.{level}"
    if field in CREATIVE_FIELDS and level == "ad":
        return "creative.change.ad"
    if field in KEYWORD_FIELDS and level == "keyword":
        return "keyword.change.keyword"
    return None


def _num(v: Any) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0
