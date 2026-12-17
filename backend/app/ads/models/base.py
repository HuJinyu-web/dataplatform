# -*- coding: utf-8 -*-
"""ads 域的 SQLAlchemy Base：所有表都落在 PostgreSQL schema `ads`。"""
from sqlalchemy import MetaData
from sqlalchemy.orm import DeclarativeBase

ADS_SCHEMA = "ads"


class AdsBase(DeclarativeBase):
    metadata = MetaData(schema=ADS_SCHEMA)
