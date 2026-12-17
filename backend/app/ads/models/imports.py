# -*- coding: utf-8 -*-
"""接口导入：连接商家后台授权（亚马逊广告 API / Google Ads API 等）并拉取操作记录。"""
from datetime import date, datetime
from hashlib import sha256
from typing import Any

from sqlalchemy import BigInteger, Date, DateTime, Numeric, String, Text, func, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .base import AdsBase
from .types import BigIntPK, JsonB


def mask_credential(value: str, keep: int = 4) -> str:
    """脱敏：只保留末尾 keep 位，其余替换为 *。"""
    if not value:
        return ""
    if len(value) <= keep:
        return "*" * len(value)
    return "*" * (len(value) - keep) + value[-keep:]


class ImportConnection(AdsBase):
    """接口连接：存放授权信息（脱敏）与本地账户绑定，不存明文密钥。"""

    __tablename__ = "import_connection"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    platform: Mapped[str] = mapped_column(String(32), index=True)  # amazon_ads | google_ads
    label: Mapped[str] = mapped_column(String(255))                # 商家后台账户昵称/备注
    account_id: Mapped[str | None] = mapped_column(String(64), index=True, default=None)  # 亚马逊 Profile ID / Google 客户 ID
    region: Mapped[str | None] = mapped_column(String(16), default=None)  # NA / EU / FE ...
    customer_id: Mapped[str | None] = mapped_column(String(32), index=True, default=None)  # 绑定本地演示账户（ads schema）
    credentials_masked: Mapped[dict | None] = mapped_column(JsonB, default=dict)  # 脱敏后展示给 UI
    credential_hash: Mapped[str | None] = mapped_column(String(128), default=None)  # 校验指纹，不原文还原
    status: Mapped[str] = mapped_column(String(16), default="pending")  # pending | connected | error
    error_message: Mapped[str | None] = mapped_column(Text, default=None)

    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    sync_count: Mapped[int] = mapped_column(BigInteger, default=0)
    stats: Mapped[dict | None] = mapped_column(JsonB, default=dict)  # {records, days, families: {...}}

    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())

    @classmethod
    def mask_credentials(cls, platform: str, credentials: dict[str, Any]) -> dict[str, Any]:
        """按平台脱敏展示字段。"""
        mask_fields: dict[str, tuple[str, ...]] = {
            "amazon_ads": ("client_id", "client_secret", "refresh_token"),
            "google_ads": ("developer_token", "client_id", "client_secret", "refresh_token", "login_customer_id"),
        }
        out: dict[str, Any] = {}
        for k, v in (credentials or {}).items():
            out[k] = mask_credential(str(v)) if k in mask_fields.get(platform, ()) else v
        return out


class ImportRecord(AdsBase):
    """一次接口拉取落到的一条操作记录（幂等：按 connection_id + source_op_key 去重）。"""

    __tablename__ = "import_record"
    __table_args__ = (
        UniqueConstraint("connection_id", "source_op_key", name="uq_import_connection_op"),
    )

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    connection_id: Mapped[int] = mapped_column(BigInteger, index=True)

    # 商家后台原始标识（去重键 + 可追溯）
    source_op_key: Mapped[str] = mapped_column(String(128), index=True)
    source_table: Mapped[str] = mapped_column(String(32), default="")  # 来源：change_event | recommendation | ...

    stat_date: Mapped[date] = mapped_column(Date, index=True)
    account_id: Mapped[str] = mapped_column(String(64), index=True)
    account_name: Mapped[str | None] = mapped_column(String(255), default=None)
    entity_level: Mapped[str] = mapped_column(String(16))
    entity_id: Mapped[str] = mapped_column(String(64))
    entity_name: Mapped[str | None] = mapped_column(String(255), default=None)
    parent_id: Mapped[str | None] = mapped_column(String(64), default=None)
    operation_type_code: Mapped[str | None] = mapped_column(String(64), default=None)
    op_family: Mapped[str] = mapped_column(String(32), default="")
    op_direction: Mapped[str] = mapped_column(String(16), default="")
    change_summary: Mapped[str | None] = mapped_column(Text, default=None)

    cost_micros: Mapped[int | None] = mapped_column(BigInteger, default=None)
    reward_14d: Mapped[float | None] = mapped_column(Numeric(12, 4), default=None)
    verdict: Mapped[str] = mapped_column(String(16), default="unknown")
    raw_payload: Mapped[dict | None] = mapped_column(JsonB, default=dict)

    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
