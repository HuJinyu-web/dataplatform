# -*- coding: utf-8 -*-
"""跨库兼容的列类型（主库 PostgreSQL；SQLite 仅供轻量测试）。"""
from sqlalchemy import BigInteger, Integer, JSON
from sqlalchemy.dialects.postgresql import JSONB

JsonB = JSONB().with_variant(JSON(), "sqlite")
BigIntPK = BigInteger().with_variant(Integer(), "sqlite")
