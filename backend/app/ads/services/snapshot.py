# -*- coding: utf-8 -*-
"""S2：快照加载 + 快照 diff → ods_change_event(source=snapshot_diff)。"""
from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.ads.domain import config as domain_config
from app.ads.models import OdsChangeEvent, SnapshotEntityDaily

from .loaders import bulk_insert, iter_jsonl, parse_date


def load_snapshot_rows(session: Session, source_dir: Path, reset: bool = True) -> int:
    if reset:
        session.execute(delete(SnapshotEntityDaily))
    rows = [
        {
            "stat_date": parse_date(r["stat_date"]),
            "customer_id": r["customer_id"],
            "entity_level": r["entity_level"],
            "entity_id": r["entity_id"],
            "parent_id": r.get("parent_id"),
            "entity_name": r.get("entity_name"),
            "status": r.get("status"),
            "attrs": r.get("attrs") or {},
        }
        for r in iter_jsonl(Path(source_dir) / "entity_state_daily.jsonl")
    ]
    n = bulk_insert(session, SnapshotEntityDaily, rows)
    session.commit()
    return n


def _diff_state(prev: dict[str, Any], cur: dict[str, Any]) -> list[dict[str, Any]]:
    changed: list[dict[str, Any]] = []
    if prev["status"] != cur["status"]:
        changed.append({"field": "status", "old": prev["status"], "new": cur["status"]})
    old_attrs, new_attrs = prev["attrs"] or {}, cur["attrs"] or {}
    for field in sorted(set(old_attrs) | set(new_attrs)):
        if old_attrs.get(field) != new_attrs.get(field):
            changed.append({"field": field, "old": old_attrs.get(field), "new": new_attrs.get(field)})
    return changed


def _primary_code(level: str, changed: list[dict[str, Any]]) -> str | None:
    for ch in changed:
        code = domain_config.op_code_for_change(level, ch["field"], ch["old"], ch["new"])
        if code:
            return code
    return None


def build_snapshot_diff_events(session: Session, reset: bool = True) -> dict[str, Any]:
    """对 snapshot_entity_daily 做逐日 diff，写入 ods_change_event(snapshot_diff)。"""
    if reset:
        session.execute(delete(OdsChangeEvent).where(OdsChangeEvent.source == "snapshot_diff"))
        session.commit()

    stmt = select(
        SnapshotEntityDaily.stat_date,
        SnapshotEntityDaily.customer_id,
        SnapshotEntityDaily.entity_level,
        SnapshotEntityDaily.entity_id,
        SnapshotEntityDaily.parent_id,
        SnapshotEntityDaily.entity_name,
        SnapshotEntityDaily.status,
        SnapshotEntityDaily.attrs,
    ).order_by(
        SnapshotEntityDaily.customer_id,
        SnapshotEntityDaily.entity_level,
        SnapshotEntityDaily.entity_id,
        SnapshotEntityDaily.stat_date,
    )

    events: list[dict[str, Any]] = []
    prev: dict[str, Any] | None = None
    for row in session.execute(stmt):
        cur = {
            "key": (row.customer_id, row.entity_level, row.entity_id),
            "stat_date": row.stat_date,
            "customer_id": row.customer_id,
            "entity_level": row.entity_level,
            "entity_id": row.entity_id,
            "parent_id": row.parent_id,
            "status": row.status,
            "attrs": row.attrs or {},
        }
        if prev is None or prev["key"] != cur["key"]:
            code = domain_config.op_code_for_created(cur["entity_level"])
            changed = [{"field": "created", "old": None, "new": True}]
        else:
            changed = _diff_state(prev, cur)
            code = _primary_code(cur["entity_level"], changed) if changed else None

        if code and changed:
            # 快照是「当天开始」的状态：D 与 D+1 的差异来自 D 当天发生的操作
            event_date = prev["stat_date"] if prev is not None and prev["key"] == cur["key"] else cur["stat_date"]
            events.append(
                {
                    "dedupe_key": f"diff|{cur['customer_id']}|{cur['entity_level']}|{cur['entity_id']}|{event_date}",
                    "source": "snapshot_diff",
                    "customer_id": cur["customer_id"],
                    "entity_level": cur["entity_level"],
                    "entity_id": cur["entity_id"],
                    "parent_id": cur["parent_id"],
                    "stat_date": event_date,
                    "occurred_at": None,
                    "operation_type_code": code,
                    "changed_fields": changed,
                    "has_intraday_changes": False,
                }
            )
        prev = cur

    n = bulk_insert(session, OdsChangeEvent, events) if events else 0
    session.commit()

    by_code: dict[str, int] = {}
    for e in events:
        by_code[e["operation_type_code"]] = by_code.get(e["operation_type_code"], 0) + 1
    return {"diff_events": n, "by_code": dict(sorted(by_code.items()))}
