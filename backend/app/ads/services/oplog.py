# -*- coding: utf-8 -*-
"""S3：操作识别（合并 snapshot_diff 与 api change_event）→ operation_case。"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.ads.domain import config as domain_config
from app.ads.models import LabelReason, OdsChangeEvent, OperationCase
from app.ads.services.mock.lifecycle import lifecycle_stage

from .loaders import bulk_insert, iter_jsonl, parse_date, read_entity_names, read_master_created_dates


def _fmt(v: Any) -> str:
    if isinstance(v, float):
        return f"{v:.4f}".rstrip("0").rstrip(".")
    return str(v)


def _summary(changed: list[dict[str, Any]]) -> str:
    if not changed:
        return ""
    parts = []
    for ch in changed:
        if ch["field"] == "created":
            parts.append("创建实体")
        else:
            parts.append(f"{ch['field']}: {_fmt(ch['old'])} → {_fmt(ch['new'])}")
    return "; ".join(parts)


def load_api_events(source_dir: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    path = Path(source_dir) / "change_events.jsonl"
    if not path.exists():
        return rows
    for r in iter_jsonl(path):
        stat_date = parse_date(r["stat_date"])
        occurred = None
        if r.get("occurred_at"):
            occurred = datetime.fromisoformat(r["occurred_at"])
        rows.append(
            {
                "key": (r["customer_id"], r["entity_level"], r["entity_id"], stat_date),
                "stat_date": stat_date,
                "occurred_at": occurred,
                "customer_id": r["customer_id"],
                "entity_level": r["entity_level"],
                "entity_id": r["entity_id"],
                "parent_id": r.get("parent_id"),
                "operation_type_code": r["operation_type_code"],
                "changed_fields": r.get("changed_fields") or [],
                "has_intraday_changes": bool(r.get("has_intraday_changes", False)),
                "truth_primary_cause": r.get("truth_primary_cause"),
                "truth_intent": r.get("truth_intent"),
                "truth_is_good_action": r.get("truth_is_good_action"),
                "truth_playbook": r.get("truth_playbook"),
                "source": "api_change_event",
                "dedupe_key": f"api|{r['customer_id']}|{r['entity_level']}|{r['entity_id']}|{r['stat_date']}|{r['operation_type_code']}",
            }
        )
    return rows


def rebuild_change_events_and_cases(session: Session, source_dir: Path) -> dict[str, Any]:
    diff_rows = list(session.execute(select(OdsChangeEvent).where(OdsChangeEvent.source == "snapshot_diff")).scalars())
    api_rows = load_api_events(source_dir)
    api_by_key = {a["key"]: a for a in api_rows}

    merged: list[dict[str, Any]] = []
    used_api: set[tuple] = set()
    for ev in diff_rows:
        key = (ev.customer_id, ev.entity_level, ev.entity_id, ev.stat_date)
        if key in api_by_key:
            a = api_by_key[key]
            merged.append({**a, "parent_id": a.get("parent_id") or ev.parent_id})
            used_api.add(key)
        else:
            merged.append(
                {
                    "key": key,
                    "stat_date": ev.stat_date,
                    "occurred_at": ev.occurred_at,
                    "customer_id": ev.customer_id,
                    "entity_level": ev.entity_level,
                    "entity_id": ev.entity_id,
                    "parent_id": ev.parent_id,
                    "operation_type_code": ev.operation_type_code,
                    "changed_fields": ev.changed_fields or [],
                    "has_intraday_changes": ev.has_intraday_changes,
                    "truth_primary_cause": None,
                    "truth_intent": None,
                    "truth_is_good_action": None,
                    "truth_playbook": None,
                    "source": "snapshot_diff",
                    "dedupe_key": ev.dedupe_key,
                }
            )
    for a in api_rows:
        if a["key"] in used_api:
            continue
        merged.append(a)

    merged.sort(key=lambda r: (r["stat_date"], r["customer_id"], r["entity_level"], r["entity_id"]))

    session.execute(delete(OperationCase))
    session.execute(delete(OdsChangeEvent))
    session.execute(delete(LabelReason))  # case 重建后旧理由失效，避免污染记忆
    session.flush()

    if merged:
        bulk_insert(
            session,
            OdsChangeEvent,
            [
                {
                    "dedupe_key": m["dedupe_key"],
                    "source": m["source"],
                    "customer_id": m["customer_id"],
                    "entity_level": m["entity_level"],
                    "entity_id": m["entity_id"],
                    "parent_id": m.get("parent_id"),
                    "stat_date": m["stat_date"],
                    "occurred_at": m.get("occurred_at"),
                    "operation_type_code": m["operation_type_code"],
                    "changed_fields": m["changed_fields"],
                    "has_intraday_changes": m.get("has_intraday_changes", False),
                }
                for m in merged
            ],
        )
    session.commit()

    id_map = {
        row.dedupe_key: row.id
        for row in session.execute(select(OdsChangeEvent.id, OdsChangeEvent.dedupe_key))
    }
    created_dates = read_master_created_dates(source_dir)
    names = read_entity_names(source_dir)
    op_index = domain_config.operation_index()

    cases: list[dict[str, Any]] = []
    for m in merged:
        op = op_index.get(m["operation_type_code"], {})
        created = created_dates.get(m["entity_id"])
        stage = lifecycle_stage(created, m["stat_date"]) if created else None
        learning = "learning" if created and (m["stat_date"] - created).days < 14 else "stable"
        cases.append(
            {
                "change_event_id": id_map[m["dedupe_key"]],
                "customer_id": m["customer_id"],
                "entity_level": m["entity_level"],
                "entity_id": m["entity_id"],
                "entity_name": names.get(m["entity_id"]),
                "parent_id": m.get("parent_id"),
                "stat_date": m["stat_date"],
                "operation_type_code": m["operation_type_code"],
                "op_family": op.get("family", ""),
                "op_direction": op.get("direction", ""),
                "change_summary": _summary(m["changed_fields"]),
                "changed_fields": m["changed_fields"],
                "has_intraday_changes": bool(m.get("has_intraday_changes", False)),
                "lifecycle_stage": stage,
                "learning_state": learning,
                "verdict": "unknown",
                "review_status": "pending",
                "truth_primary_cause": m.get("truth_primary_cause"),
                "truth_intent": m.get("truth_intent"),
                "truth_is_good_action": m.get("truth_is_good_action"),
                "truth_playbook": m.get("truth_playbook"),
            }
        )
    if cases:
        bulk_insert(session, OperationCase, cases)
    session.commit()

    truth_cases = sum(1 for c in cases if c["truth_primary_cause"])
    by_source: dict[str, int] = {}
    for m in merged:
        by_source[m["source"]] = by_source.get(m["source"], 0) + 1
    return {"events": len(merged), "cases": len(cases), "with_truth": truth_cases, "by_source": by_source}
