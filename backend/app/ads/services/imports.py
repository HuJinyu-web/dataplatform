# -*- coding: utf-8 -*-
"""P8 接口导入：商家后台授权 → 拉取操作记录 → 图表。

演示模式：绑定本地演示账户后，从 `operation_case`（mock 全链路产出）复制一份为「已导入记录」，
用于展示接口导入后数据的页面形态；真实接入时把同步源换成对应平台连接器即可。
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any
from hashlib import sha256
import json

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.ads.domain import config as domain_config
from app.ads.models import (
    DimAccount,
    ImportConnection,
    ImportRecord,
    OperationCase,
)


def _canonical_cred_hash(credentials: dict[str, Any] | None) -> str:
    payload = json.dumps(credentials or {}, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return sha256(payload).hexdigest()[:64]


def list_connections(session: Session) -> list[ImportConnection]:
    return session.execute(select(ImportConnection).order_by(ImportConnection.created_at.desc())).scalars().all()


def get_connection(session: Session, connection_id: int) -> ImportConnection | None:
    return session.get(ImportConnection, connection_id)


def create_connection(
    session: Session,
    *,
    platform: str,
    label: str,
    account_id: str | None,
    region: str | None,
    credentials: dict[str, Any] | None,
    customer_id: str | None,
) -> ImportConnection:
    masked = ImportConnection.mask_credentials(platform, credentials or {})
    conn = ImportConnection(
        platform=platform,
        label=label,
        account_id=account_id,
        region=region,
        customer_id=customer_id,
        credentials_masked=masked,
        credential_hash=_canonical_cred_hash(credentials),
        status="pending",
    )
    session.add(conn)
    session.flush()
    return conn


def delete_connection(session: Session, connection_id: int) -> None:
    conn = session.get(ImportConnection, connection_id)
    if conn:
        session.execute(delete(ImportRecord).where(ImportRecord.connection_id == connection_id))
        session.delete(conn)
        session.flush()


def _bound_account(session: Session, connection: ImportConnection) -> DimAccount | None:
    if not connection.customer_id:
        return None
    return session.get(DimAccount, connection.customer_id)


def list_demo_accounts(session: Session) -> list[dict[str, Any]]:
    rows = session.execute(select(DimAccount).order_by(DimAccount.customer_id)).scalars().all()
    return [
        {
            "customer_id": r.customer_id,
            "name": r.name,
            "currency_code": r.currency_code,
            "timezone": r.timezone,
        }
        for r in rows
    ]


def sync_connection(
    session: Session,
    connection_id: int,
    *,
    mode: str = "demo",
    days: int = 30,
) -> dict[str, Any]:
    """拉取/复制操作记录，幂等 upsert。

    demo：从本地 `operation_case`（绑定的演示账户）复制近 N 天的记录；
    live：需实现对应平台连接器（Amazon Ads / Google Ads），当前返回 501。
    """
    conn = get_connection(session, connection_id)
    if conn is None:
        raise KeyError(f"connection not found: {connection_id}")

    account = _bound_account(session, conn)

    if mode == "demo":
        if account is None:
            raise ValueError("演示模式需先绑定一个演示账户（customer_id）")
        end_date = date.today()
        start_date = end_date - timedelta(days=days - 1)
        cases = session.execute(
            select(OperationCase).where(
                OperationCase.customer_id == account.customer_id,
                OperationCase.stat_date >= start_date,
                OperationCase.stat_date <= end_date,
            )
        ).scalars().all()

        op_index = domain_config.operation_index()
        upserted = 0
        seen_keys: set[str] = set()
        now = datetime.now()
        for c in cases:
            source_key = f"{conn.id}:{c.change_event_id or c.id}"
            if source_key in seen_keys:
                continue
            seen_keys.add(source_key)
            existing = session.execute(
                select(ImportRecord).where(
                    ImportRecord.connection_id == conn.id,
                    ImportRecord.source_op_key == source_key,
                )
            ).scalar_one_or_none()
            family = op_index.get(c.operation_type_code or {}, {}).get("family", "")
            direction = op_index.get(c.operation_type_code or {}, {}).get("direction", "")
            payload = {
                "case_id": c.id,
                "verdict": c.verdict,
                "primary_cause": c.primary_cause,
                "intent_code": c.intent_code,
                "reward_14d": float(c.reward_14d) if c.reward_14d is not None else None,
                "label_source": c.label_source,
            }
            if existing is None:
                session.add(
                    ImportRecord(
                        connection_id=conn.id,
                        source_op_key=source_key,
                        source_table="operation_case",
                        stat_date=c.stat_date,
                        account_id=account.customer_id,
                        account_name=account.name,
                        entity_level=c.entity_level,
                        entity_id=c.entity_id,
                        entity_name=c.entity_name,
                        parent_id=c.parent_id,
                        operation_type_code=c.operation_type_code,
                        op_family=family,
                        op_direction=direction,
                        change_summary=c.change_summary,
                        reward_14d=float(c.reward_14d) if c.reward_14d is not None else None,
                        verdict=c.verdict or "unknown",
                        raw_payload=payload,
                        created_at=now,
                    )
                )
                upserted += 1
            else:
                existing.stat_date = c.stat_date
                existing.change_summary = c.change_summary
                existing.reward_14d = float(c.reward_14d) if c.reward_14d is not None else None
                existing.verdict = c.verdict or "unknown"
                existing.raw_payload = payload
                existing.created_at = now

        conn.status = "connected"
        conn.last_sync_at = now
        conn.sync_count = (conn.sync_count or 0) + 1
        conn.stats = {
            "records": upserted,
            "days": days,
            "start": start_date.isoformat(),
            "end": end_date.isoformat(),
        }
        session.commit()
        return {
            "connection_id": conn.id,
            "mode": "demo",
            "account": account.customer_id,
            "records": upserted,
            "days": days,
            "status": conn.status,
        }

    raise NotImplementedError(
        f"{conn.platform} 实时连接器尚未接入（AmazonAdsConnector / GoogleAdsConnector），请先实现连接器；"
        "当前可使用 demo 模式拉取内置演示数据集。"
    )


def _all_records(session: Session, connection_id: int | None) -> list[ImportRecord]:
    stmt = select(ImportRecord)
    if connection_id is not None:
        stmt = stmt.where(ImportRecord.connection_id == connection_id)
    return list(session.execute(stmt).scalars().all())


def get_overview(session: Session, connection_id: int | None = None) -> dict[str, Any]:
    rows = _all_records(session, connection_id)
    n = len(rows)
    by_day: dict[str, int] = {}
    by_family: dict[str, int] = {}
    by_direction: dict[str, int] = {}
    by_verdict: dict[str, int] = {}
    by_account: dict[str, int] = {}
    cost_delta = 0.0

    for r in rows:
        d = r.stat_date.isoformat() if r.stat_date else "unknown"
        by_day[d] = by_day.get(d, 0) + 1
        by_family[r.op_family] = by_family.get(r.op_family, 0) + 1
        by_direction[r.op_direction] = by_direction.get(r.op_direction, 0) + 1
        by_verdict[r.verdict] = by_verdict.get(r.verdict, 0) + 1
        key = f"{r.account_id} {r.account_name or ''}".strip()
        by_account[key] = by_account.get(key, 0) + 1
        if r.cost_micros is not None:
            cost_delta += r.cost_micros / 1_000_000.0

    return {
        "connection_id": connection_id,
        "records": n,
        "by_day": [{"date": d, "count": c} for d, c in sorted(by_day.items())],
        "by_family": [{"family": f, "count": c} for f, c in sorted(by_family.items(), key=lambda kv: kv[1], reverse=True)],
        "by_direction": [{"direction": d, "count": c} for d, c in sorted(by_direction.items())],
        "by_verdict": [{"verdict": v, "count": c} for v, c in sorted(by_verdict.items())],
        "by_account": [{"account": a, "count": c} for a, c in sorted(by_account.items(), key=lambda kv: kv[1], reverse=True)],
        "cost_delta_usd": round(cost_delta, 2),
    }


def list_records(
    session: Session,
    connection_id: int | None,
    *,
    family: str | None = None,
    direction: str | None = None,
    verdict: str | None = None,
    page: int = 1,
    page_size: int = 50,
) -> dict[str, Any]:
    stmt = select(ImportRecord)
    if connection_id is not None:
        stmt = stmt.where(ImportRecord.connection_id == connection_id)
    if family:
        stmt = stmt.where(ImportRecord.op_family == family)
    if direction:
        stmt = stmt.where(ImportRecord.op_direction == direction)
    if verdict:
        stmt = stmt.where(ImportRecord.verdict == verdict)

    total = session.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    stmt = (
        stmt.order_by(ImportRecord.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    rows = session.execute(stmt).scalars().all()
    return {
        "items": [
            {
                "id": r.id,
                "source_op_key": r.source_op_key,
                "source_table": r.source_table,
                "stat_date": r.stat_date.isoformat() if r.stat_date else None,
                "account_id": r.account_id,
                "account_name": r.account_name,
                "entity_level": r.entity_level,
                "entity_id": r.entity_id,
                "entity_name": r.entity_name,
                "parent_id": r.parent_id,
                "operation_type_code": r.operation_type_code,
                "op_family": r.op_family,
                "op_direction": r.op_direction,
                "change_summary": r.change_summary,
                "reward_14d": float(r.reward_14d) if r.reward_14d is not None else None,
                "verdict": r.verdict,
                "raw_payload": r.raw_payload,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ],
        "total": total,
        "page": page,
        "page_size": page_size,
    }
