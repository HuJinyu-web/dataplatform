# -*- coding: utf-8 -*-
"""ads 分析会话 / 消息 / 产品分析审核 / 会议记录 四张表。"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "9f2a1c3d4e5b"
down_revision = "4591e8fd7e02"
branch_labels = None
depends_on = None

JSONB = postgresql.JSONB(astext_type=sa.Text()).with_variant(sa.JSON(), "sqlite")
BIGINT_PK = sa.BigInteger().with_variant(sa.Integer(), "sqlite")


def upgrade() -> None:
    op.create_table(
        "analysis_session",
        sa.Column("id", BIGINT_PK, autoincrement=True, nullable=False),
        sa.Column("session_type", sa.String(length=16), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("sku", sa.String(length=64), nullable=False),
        sa.Column("product_name", sa.String(length=255), nullable=False),
        sa.Column("account_id", sa.String(length=32), nullable=False),
        sa.Column("account_name", sa.String(length=128), nullable=False),
        sa.Column("participants", JSONB, nullable=False),
        sa.Column("analysis_date", sa.Date(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("conclusion", sa.Text(), nullable=False),
        sa.Column("tags", JSONB, nullable=False),
        sa.Column("refs_count", sa.Integer(), nullable=False),
        sa.Column("message_count", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_analysis_session"),
        schema="ads",
    )
    op.create_index("ix_ads_analysis_session_session_type", "analysis_session", ["session_type"], schema="ads")
    op.create_index("ix_ads_analysis_session_sku", "analysis_session", ["sku"], schema="ads")
    op.create_index("ix_ads_analysis_session_account_id", "analysis_session", ["account_id"], schema="ads")
    op.create_index("ix_ads_analysis_session_analysis_date", "analysis_session", ["analysis_date"], schema="ads")

    op.create_table(
        "analysis_message",
        sa.Column("id", BIGINT_PK, autoincrement=True, nullable=False),
        sa.Column("session_id", sa.BigInteger(), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("speaker", sa.String(length=64), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("refs", JSONB, nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_analysis_message"),
        schema="ads",
    )
    op.create_index("ix_ads_analysis_message_session_id", "analysis_message", ["session_id"], schema="ads")

    op.create_table(
        "product_analysis",
        sa.Column("id", BIGINT_PK, autoincrement=True, nullable=False),
        sa.Column("sku", sa.String(length=64), nullable=False),
        sa.Column("product_name", sa.String(length=255), nullable=False),
        sa.Column("category", sa.String(length=64), nullable=False),
        sa.Column("account_id", sa.String(length=32), nullable=False),
        sa.Column("account_name", sa.String(length=128), nullable=False),
        sa.Column("campaign_id", sa.String(length=64), nullable=False),
        sa.Column("campaign_name", sa.String(length=255), nullable=False),
        sa.Column("period_start", sa.Date(), nullable=False),
        sa.Column("period_end", sa.Date(), nullable=False),
        sa.Column("generated_at", sa.DateTime(), server_default=sa.text("now()"), nullable=False),
        sa.Column("generator", sa.String(length=16), nullable=False),
        sa.Column("version", sa.String(length=32), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("diagnosis", JSONB, nullable=False),
        sa.Column("metrics_snapshot", JSONB, nullable=False),
        sa.Column("recommendations", JSONB, nullable=False),
        sa.Column("confidence", sa.Numeric(precision=6, scale=4), nullable=True),
        sa.Column("cited_session_ids", JSONB, nullable=False),
        sa.Column("cited_case_ids", JSONB, nullable=False),
        sa.Column("review_status", sa.String(length=16), nullable=False),
        sa.Column("correctness", sa.String(length=16), nullable=True),
        sa.Column("value_rating", sa.String(length=16), nullable=True),
        sa.Column("reason_code", sa.String(length=64), nullable=True),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column("reviewer", sa.String(length=64), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_product_analysis"),
        schema="ads",
    )
    op.create_index("ix_ads_product_analysis_sku", "product_analysis", ["sku"], schema="ads")
    op.create_index("ix_ads_product_analysis_account_id", "product_analysis", ["account_id"], schema="ads")

    op.create_table(
        "meeting_record",
        sa.Column("id", BIGINT_PK, autoincrement=True, nullable=False),
        sa.Column("file_name", sa.String(length=255), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("sku", sa.String(length=64), nullable=True),
        sa.Column("account_id", sa.String(length=32), nullable=True),
        sa.Column("meeting_date", sa.Date(), nullable=True),
        sa.Column("participants", sa.String(length=255), nullable=True),
        sa.Column("file_size", sa.Integer(), nullable=False),
        sa.Column("content_type", sa.String(length=64), nullable=False),
        sa.Column("text_content", sa.Text(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("uploaded_by", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_meeting_record"),
        schema="ads",
    )
    op.create_index("ix_ads_meeting_record_sku", "meeting_record", ["sku"], schema="ads")


def downgrade() -> None:
    op.drop_index("ix_ads_meeting_record_sku", table_name="meeting_record", schema="ads")
    op.drop_table("meeting_record", schema="ads")
    op.drop_index("ix_ads_product_analysis_account_id", table_name="product_analysis", schema="ads")
    op.drop_index("ix_ads_product_analysis_sku", table_name="product_analysis", schema="ads")
    op.drop_table("product_analysis", schema="ads")
    op.drop_index("ix_ads_analysis_message_session_id", table_name="analysis_message", schema="ads")
    op.drop_table("analysis_message", schema="ads")
    op.drop_index("ix_ads_analysis_session_analysis_date", table_name="analysis_session", schema="ads")
    op.drop_index("ix_ads_analysis_session_account_id", table_name="analysis_session", schema="ads")
    op.drop_index("ix_ads_analysis_session_sku", table_name="analysis_session", schema="ads")
    op.drop_index("ix_ads_analysis_session_session_type", table_name="analysis_session", schema="ads")
    op.drop_table("analysis_session", schema="ads")
