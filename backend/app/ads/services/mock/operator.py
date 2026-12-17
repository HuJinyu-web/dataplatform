# -*- coding: utf-8 -*-
"""模拟投手：按场景排程 ≈1500 次操作，逐日推进状态并产出 5 类快照/指标/操作事件文件。"""
from __future__ import annotations

import json
import random
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Iterator

from app.ads.domain import config as domain_config

from .lifecycle import lifecycle_stage, product_daily_rows
from .master import ACCOUNTS, MOCK_OUTPUTS
from .timeseries import entity_metrics, season_factor

# action: budget_up / budget_down / budget_over_up / bid_up / bid_down / pause /
#         creative / match_change / targeting / remove
SCENARIOS: list[dict[str, Any]] = [
    dict(code="budget_limited_expand", weight=8, level="campaign", good=True, roas=(1.35, 1.95), hint="budget_limited", action="budget_up", family="budget", cause="budget_limited", intent="growth_expand", pct=(0.25, 0.5)),
    dict(code="growth_scale", weight=8, level="campaign", good=True, roas=(1.30, 1.90), hint=None, action="budget_up", family="budget", cause="growth_opportunity", intent="growth_expand", pct=(0.15, 0.35)),
    dict(code="overspend_loss", weight=6, level="campaign", good=False, roas=(1.02, 1.25), hint=None, action="budget_over_up", family="budget", cause="growth_opportunity", intent="growth_expand", pct=(0.7, 1.0)),
    dict(code="low_roas_cut", weight=8, level="campaign", good=True, roas=(0.45, 0.90), hint="low_roas", action="budget_down", family="budget", cause="roas_below_target", intent="cost_control", pct=(0.2, 0.4)),
    dict(code="low_roas_pause", weight=5, level="campaign", good=True, roas=(0.40, 0.85), hint="low_roas", action="pause", family="status", cause="roas_below_target", intent="stop_loss", pct=None),
    dict(code="zero_conversion_pause", weight=5, level="ad_group", good=True, roas=(0.40, 0.90), hint="zero_conversion", action="pause", family="status", cause="zero_conversion", intent="stop_loss", pct=None),
    dict(code="rank_limited_bid_up", weight=8, level="ad_group", good=True, roas=(1.30, 1.90), hint="rank_limited", action="bid_up", family="bid", cause="rank_limited", intent="growth_expand", pct=(0.2, 0.5)),
    dict(code="keyword_bid_up", weight=7, level="keyword", good=True, roas=(1.30, 1.90), hint="rank_limited", action="bid_up", family="bid", cause="rank_limited", intent="growth_expand", pct=(0.2, 0.5)),
    dict(code="low_roas_bid_down", weight=5, level="keyword", good=True, roas=(0.50, 0.90), hint="low_roas", action="bid_down", family="bid", cause="roas_below_target", intent="cost_control", pct=(0.2, 0.4)),
    dict(code="creative_refresh", weight=6, level="ad", good=True, roas=(1.20, 1.80), hint="low_ctr", action="creative", family="creative", cause="low_ctr", intent="test_creative", pct=None),
    dict(code="panic_budget_cut", weight=4, level="campaign", good=False, roas=(1.40, 1.90), hint=None, action="budget_down", family="budget", cause="roas_below_target", intent="cost_control", pct=(0.2, 0.35)),
    dict(code="premature_pause", weight=3, level="ad_group", good=False, roas=(1.50, 2.00), hint=None, action="pause", family="status", cause="roas_below_target", intent="stop_loss", pct=None),
    dict(code="premature_bid_cut", weight=3, level="keyword", good=False, roas=(1.40, 1.90), hint=None, action="bid_down", family="bid", cause="roas_below_target", intent="cost_control", pct=(0.2, 0.4)),
    dict(code="keyword_match_change", weight=4, level="keyword", good=True, roas=(0.85, 1.30), hint=None, action="match_change", family="keyword", cause="keyword_mismatch", intent="cleanup", pct=None),
    dict(code="targeting_tune", weight=4, level="campaign", good=True, roas=(0.90, 1.50), hint=None, action="targeting", family="targeting", cause="audience_saturation", intent="growth_expand", pct=None),
    dict(code="adgroup_remove", weight=3, level="ad_group", good=True, roas=(0.40, 0.80), hint="low_roas", action="remove", family="structure", cause="roas_below_target", intent="cleanup", pct=None),
    dict(code="keyword_pause", weight=4, level="keyword", good=True, roas=(0.50, 0.90), hint="low_roas", action="pause", family="status", cause="roas_below_target", intent="stop_loss", pct=None),
]

FAMILY_REPAIR: dict[str, dict[str, Any]] = {
    "budget": dict(level="campaign", good=True, hint=None, action="budget_up", pct=(0.15, 0.3), cause="growth_opportunity", intent="growth_expand"),
    "bid": dict(level="ad_group", good=True, hint="rank_limited", action="bid_up", pct=(0.2, 0.4), cause="rank_limited", intent="growth_expand"),
    "status": dict(level="ad_group", good=True, hint="low_roas", action="pause", pct=None, cause="roas_below_target", intent="stop_loss"),
    "targeting": dict(level="campaign", good=True, hint=None, action="targeting", pct=None, cause="audience_saturation", intent="growth_expand"),
    "keyword": dict(level="keyword", good=True, hint=None, action="match_change", pct=None, cause="keyword_mismatch", intent="cleanup"),
    "creative": dict(level="ad", good=True, hint="low_ctr", action="creative", pct=None, cause="low_ctr", intent="test_creative"),
    "structure": dict(level="ad_group", good=True, hint=None, action="remove", pct=None, cause="roas_below_target", intent="cleanup"),
}

PROMO_WINDOWS: list[tuple[int, int]] = [(52, 60), (116, 124)]


def _weighted_scenario(rng: random.Random) -> dict[str, Any]:
    total = sum(s["weight"] for s in SCENARIOS)
    r = rng.uniform(0, total)
    acc = 0.0
    for s in SCENARIOS:
        acc += s["weight"]
        if r <= acc:
            return s
    return SCENARIOS[-1]


def build_schedule(
    entities: list[dict[str, Any]], seed: int, start: date, days: int, target_ops: int = 2000
) -> dict[int, list[dict[str, Any]]]:
    rng = random.Random(seed + 1)
    by_level: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for e in entities:
        by_level[e["entity_level"]].append(e)

    schedule: dict[int, list[dict[str, Any]]] = defaultdict(list)
    used_day: set[tuple[int, str]] = set()
    attempts = 0
    made = 0
    while made < target_ops and attempts < target_ops * 30:
        attempts += 1
        sc = _weighted_scenario(rng)
        acct = ACCOUNTS[rng.randrange(len(ACCOUNTS))]
        day_idx = rng.randint(10, days - 4)
        lo, hi = sc["roas"]
        cands = [
            e
            for e in by_level[sc["level"]]
            if e["customer_id"] == acct["customer_id"]
            and (e["created_date"] - start).days < day_idx
            and e["status"] == "ACTIVE"
            and lo <= e["meta"]["roas_mult"] <= hi
            and (day_idx, e["entity_id"]) not in used_day
        ]
        if not cands:
            continue
        e = cands[rng.randrange(len(cands))]
        pct = None
        if sc["pct"] is not None:
            pct = round(rng.uniform(sc["pct"][0], sc["pct"][1]), 2)
        schedule[day_idx].append({**sc, "entity": e, "day_idx": day_idx, "pct": pct, "repair": False})
        used_day.add((day_idx, e["entity_id"]))
        made += 1

    _repair_coverage(schedule, entities, start, days)
    return schedule


def _find_entity_day(
    entities: list[dict[str, Any]], level: str, stage: str, start: date, days: int
) -> tuple[dict[str, Any], int] | None:
    for e in entities:
        if e["entity_level"] != level:
            continue
        created_idx = (e["created_date"] - start).days
        if stage == "launch":
            lo, hi = created_idx, created_idx + 29
        elif stage == "growth":
            lo, hi = created_idx + 30, created_idx + 89
        elif stage == "mature":
            lo, hi = created_idx + 90, days - 1
        elif stage == "decline":
            dd = e["meta"].get("decline_day")
            if dd is None:
                continue
            lo, hi = max((dd - start).days, created_idx + 30), days - 1
        else:
            continue
        lo, hi = max(lo, 10), min(hi, days - 4)
        if lo <= hi:
            return e, (lo + hi) // 2
    return None


def _repair_coverage(schedule: dict[int, list[dict[str, Any]]], entities, start: date, days: int) -> None:
    """保证 (lifecycle_stage × operation_family) 28 格每格 ≥1 个操作。"""
    covered = set()
    for ops in schedule.values():
        for op in ops:
            stage = lifecycle_stage(op["entity"], start + timedelta(days=op["day_idx"]))
            covered.add((stage, op["family"]))

    families = list(FAMILY_REPAIR.keys())
    for stage in ("launch", "growth", "mature", "decline"):
        for family in families:
            if (stage, family) in covered:
                continue
            spec = FAMILY_REPAIR[family]
            found = _find_entity_day(entities, spec["level"], stage, start, days)
            if not found:
                continue
            e, day_idx = found
            pct = None
            if spec["pct"] is not None:
                pct = round(sum(spec["pct"]) / 2, 2)
            schedule[day_idx].append(
                {
                    "code": f"repair_{family}_{stage}",
                    "level": spec["level"],
                    "good": spec["good"],
                    "hint": spec["hint"],
                    "action": spec["action"],
                    "family": family,
                    "cause": spec["cause"],
                    "intent": spec["intent"],
                    "entity": e,
                    "day_idx": day_idx,
                    "pct": pct,
                    "repair": True,
                }
            )
            covered.add((stage, family))


def _apply_action(op: dict[str, Any], day: date) -> list[dict[str, Any]]:
    """应用操作到实体状态，返回 changed_fields（空列表表示无变化，跳过）。"""
    e = op["entity"]
    attrs = e["attrs"]
    level = e["entity_level"]
    action = op["action"]
    pct = op.get("pct")
    changed: list[dict[str, Any]] = []

    if action in ("budget_up", "budget_over_up", "budget_down"):
        old = attrs["budget_micros"]
        factor = 1 + pct if action in ("budget_up", "budget_over_up") else (1 - pct)
        new = int(old * factor)
        if new == old:
            return []
        attrs["budget_micros"] = new
        changed.append({"field": "budget_micros", "old": old, "new": new})
    elif action in ("bid_up", "bid_down"):
        field = "cpc_bid_micros"
        old = attrs[field]
        new = int(old * ((1 + pct) if action == "bid_up" else (1 - pct)))
        if new == old:
            return []
        attrs[field] = new
        changed.append({"field": field, "old": old, "new": new})
    elif action == "pause":
        if e["status"] != "ACTIVE":
            return []
        e["status"] = "PAUSED"
        changed.append({"field": "status", "old": "ACTIVE", "new": "PAUSED"})
    elif action == "remove":
        if e["status"] == "REMOVED":
            return []
        old = e["status"]
        e["status"] = "REMOVED"
        changed.append({"field": "status", "old": old, "new": "REMOVED"})
    elif action == "creative":
        field = "headline" if len(op.get("code", "")) % 2 == 0 else "description"
        old = attrs[field]
        new = f"{old} (v2)"[:120]
        attrs[field] = new
        e["meta"]["quality"] = min(1.35, e["meta"].get("quality", 1.0) * 1.12)
        changed.append({"field": field, "old": old, "new": new})
    elif action == "match_change":
        cycle = {"EXACT": "PHRASE", "PHRASE": "BROAD", "BROAD": "EXACT"}
        old = attrs["match_type"]
        new = cycle[old]
        attrs["match_type"] = new
        changed.append({"field": "match_type", "old": old, "new": new})
        e["meta"]["quality"] = min(1.30, e["meta"].get("quality", 1.0) * 1.08)
    elif action == "targeting":
        old = attrs.get("geo_targets", [])
        extra = next((c for c in ("CA", "AU", "FR", "NL") if c not in old), None)
        if extra is None:
            extra = "CH"
        new = list(old) + [extra]
        attrs["geo_targets"] = new
        changed.append({"field": "geo_targets", "old": old, "new": new})
    return changed


def _op_code(level: str, changed: list[dict[str, Any]]) -> str | None:
    for ch in changed:
        code = domain_config.op_code_for_change(level, ch["field"], ch["old"], ch["new"])
        if code:
            return code
    return None


def _hint_index(schedule: dict[int, list[dict[str, Any]]]) -> dict[tuple[str, int], str]:
    hints: dict[tuple[str, int], str] = {}
    for day_idx in sorted(schedule.keys()):
        for op in schedule[day_idx]:
            if not op.get("hint"):
                continue
            eid = op["entity"]["entity_id"]
            for d in range(max(0, day_idx - 7), day_idx):
                hints[(eid, d)] = op["hint"]
    return hints


def _ancestor_active(e: dict[str, Any], entity_by_id: dict[str, dict[str, Any]]) -> bool:
    cur: dict[str, Any] | None = e
    while cur is not None:
        if cur["status"] != "ACTIVE":
            return False
        cur = entity_by_id.get(cur["parent_id"])
    return True


def _campaign_of(e: dict[str, Any], entity_by_id: dict[str, dict[str, Any]]) -> dict[str, Any]:
    cur = e
    while cur["entity_level"] != "campaign":
        parent = entity_by_id.get(cur["parent_id"])
        if parent is None:
            break
        cur = parent
    return cur


def _write_jsonl(fh, row: dict[str, Any]) -> None:
    fh.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")


def _date_str(d: date) -> str:
    return d.isoformat()


def context_facts(start: date, days: int) -> list[dict[str, Any]]:
    facts: list[dict[str, Any]] = []
    for acct in ACCOUNTS:
        facts.append({"customer_id": acct["customer_id"], "fact_type": "promo", "entity_level": "account", "entity_id": acct["customer_id"],
                      "start_date": _date_str(start + timedelta(days=52)), "end_date": _date_str(start + timedelta(days=60)),
                      "value_num": 0.35, "description": "夏季大促（全站折扣 + 流量上升）", "source": "mock"})
        facts.append({"customer_id": acct["customer_id"], "fact_type": "promo", "entity_level": "account", "entity_id": acct["customer_id"],
                      "start_date": _date_str(start + timedelta(days=116)), "end_date": _date_str(start + timedelta(days=124)),
                      "value_num": 0.5, "description": "黑五网一大促", "source": "mock"})
    for i in range(8):
        sku = f"SKU-{i * 5 + 1:04d}"
        st = 20 + i * 15
        facts.append({"customer_id": "1000000001", "fact_type": "stockout", "entity_level": "sku", "entity_id": sku,
                      "start_date": _date_str(start + timedelta(days=st)), "end_date": _date_str(start + timedelta(days=st + 6)),
                      "value_num": 1.0, "description": f"{sku} 断货 7 天", "source": "mock"})
    for i in range(3):
        facts.append({"customer_id": ACCOUNTS[i]["customer_id"], "fact_type": "competitor", "entity_level": "account", "entity_id": ACCOUNTS[i]["customer_id"],
                      "start_date": _date_str(start + timedelta(days=70 + i * 10)), "end_date": _date_str(start + timedelta(days=90 + i * 10)),
                      "value_num": -0.08, "description": "竞品降价 8% 并加大投放", "source": "mock"})
    for i in range(2):
        facts.append({"customer_id": ACCOUNTS[i]["customer_id"], "fact_type": "margin_change", "entity_level": "account", "entity_id": ACCOUNTS[i]["customer_id"],
                      "start_date": _date_str(start + timedelta(days=95 + i * 20)), "end_date": _date_str(start + timedelta(days=110 + i * 20)),
                      "value_num": -0.05, "description": "采购成本上升导致毛利下降 5 个点", "source": "mock"})
    return facts


def simulate_to_files(master: dict[str, Any], seed: int, start: date, days: int, out_dir: Path) -> dict[str, Any]:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    entities: list[dict[str, Any]] = master["entities"]
    rng = random.Random(seed + 2)
    schedule = build_schedule(entities, seed, start, days)
    hints = _hint_index(schedule)
    entity_by_id = {e["entity_id"]: e for e in entities}

    # ---- 主数据文件 ----
    with (out_dir / "accounts.jsonl").open("w", encoding="utf-8", newline="\n") as f:
        for a in ACCOUNTS:
            _write_jsonl(f, {**a, "currency_code": "USD", "created_at": _date_str(start - timedelta(days=200))})
    for level in ("campaign", "ad_group", "ad", "keyword"):
        fname = {"campaign": "campaigns.jsonl", "ad_group": "ad_groups.jsonl", "ad": "ads.jsonl", "keyword": "keywords.jsonl"}[level]
        with (out_dir / fname).open("w", encoding="utf-8", newline="\n") as f:
            for e in entities:
                if e["entity_level"] != level:
                    continue
                _write_jsonl(f, {
                    "customer_id": e["customer_id"], "entity_level": e["entity_level"], "entity_id": e["entity_id"],
                    "parent_id": e["parent_id"], "entity_name": e["entity_name"],
                    "created_date": _date_str(e["created_date"]), "status": e["status"], "attrs": e["attrs"],
                })
    with (out_dir / "products.jsonl").open("w", encoding="utf-8", newline="\n") as f:
        for p in master["products"]:
            _write_jsonl(f, {k: (_date_str(v) if isinstance(v, date) else v) for k, v in p.items() if k not in ("base_orders", "decline_offset")})
    with (out_dir / "target_settings.jsonl").open("w", encoding="utf-8", newline="\n") as f:
        for t in master["target_settings"]:
            _write_jsonl(f, {k: (_date_str(v) if isinstance(v, date) else v) for k, v in t.items()})
    with (out_dir / "product_daily.jsonl").open("w", encoding="utf-8", newline="\n") as f:
        for row in product_daily_rows(master["products"], start, days, seed):
            _write_jsonl(f, row)
    with (out_dir / "context_facts.jsonl").open("w", encoding="utf-8", newline="\n") as f:
        for row in context_facts(start, days):
            _write_jsonl(f, row)

    # ---- 逐日模拟 ----
    state_fh = (out_dir / "entity_state_daily.jsonl").open("w", encoding="utf-8", newline="\n")
    perf_fh = (out_dir / "performance_daily.jsonl").open("w", encoding="utf-8", newline="\n")
    change_fh = (out_dir / "change_events.jsonl").open("w", encoding="utf-8", newline="\n")

    state_rows = 0
    perf_rows = 0
    op_rows = 0
    try:
        for day_idx in range(days):
            day = start + timedelta(days=day_idx)
            season = season_factor(day_idx, start, PROMO_WINDOWS)
            # 1) 当日快照 + 指标
            for e in entities:
                if e["created_date"] > day:
                    continue
                eff_active = _ancestor_active(e, entity_by_id)
                campaign = _campaign_of(e, entity_by_id)
                budget_ratio = campaign["attrs"]["budget_micros"] / max(1, campaign["meta"]["initial_budget_micros"])
                m = entity_metrics(
                    e, day_idx=day_idx, day=day, season=season, rng=rng,
                    eff_active=eff_active, budget_ratio=budget_ratio,
                    hint=hints.get((e["entity_id"], day_idx)) if eff_active else None,
                )
                _write_jsonl(state_fh, {
                    "stat_date": _date_str(day), "customer_id": e["customer_id"], "entity_level": e["entity_level"],
                    "entity_id": e["entity_id"], "parent_id": e["parent_id"], "entity_name": e["entity_name"],
                    "status": e["status"], "attrs": e["attrs"],
                })
                _write_jsonl(perf_fh, {
                    "stat_date": _date_str(day), "customer_id": e["customer_id"], "entity_level": e["entity_level"],
                    "entity_id": e["entity_id"], **m,
                })
                state_rows += 1
                perf_rows += 1

            # 2) 当日操作（作用于状态，下一日起生效）
            for op in schedule.get(day_idx, []):
                e = op["entity"]
                if e["status"] != "ACTIVE":
                    continue
                changed = _apply_action(op, day)
                if not changed:
                    continue
                code = _op_code(e["entity_level"], changed)
                if code is None:
                    continue
                hh = 9 + (op_rows % 8)
                _write_jsonl(change_fh, {
                    "stat_date": _date_str(day),
                    "occurred_at": f"{_date_str(day)}T{hh:02d}:{(op_rows * 7) % 60:02d}:00",
                    "customer_id": e["customer_id"],
                    "entity_level": e["entity_level"],
                    "entity_id": e["entity_id"],
                    "parent_id": e["parent_id"],
                    "changed_fields": changed,
                    "operation_type_code": code,
                    "truth_primary_cause": op["cause"],
                    "truth_intent": op["intent"],
                    "truth_is_good_action": bool(op["good"]),
                    "truth_playbook": f"pb_{op['code']}",
                })
                op_rows += 1
    finally:
        state_fh.close()
        perf_fh.close()
        change_fh.close()

    families = defaultdict(int)
    with (out_dir / "change_events.jsonl").open(encoding="utf-8") as f:
        op_index = domain_config.operation_index()
        for line in f:
            row = json.loads(line)
            op = op_index.get(row["operation_type_code"], {})
            families[op.get("family", "unknown")] += 1

    return {
        "entities": len(entities),
        "state_rows": state_rows,
        "perf_rows": perf_rows,
        "ops": op_rows,
        "ops_by_family": dict(sorted(families.items())),
        "scheduled": sum(len(v) for v in schedule.values()),
    }
