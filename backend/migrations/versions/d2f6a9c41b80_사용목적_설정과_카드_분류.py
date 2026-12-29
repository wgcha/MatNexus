"""사용목적 설정과 카드 분류 (ADR 0108)

관리 화면에서 고친 사용목적과 형식의 분류를 배포본의 표(`purposes.json`) 위에 얹는다. 둘 다 빈
채로 생긴다 — 아무것도 안 고치면 지금과 같다.

    purpose_settings   목적의 이름 · 설명 · 차례 · 숨김. 화면에서 더한 목적도 여기 산다
    purpose_formats    형식 하나가 어느 솔버의, 어느 목적의 카드인가

Revision ID: d2f6a9c41b80
Revises: a5d81c3e9f27
Create Date: 2026-12-29 23:30:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "d2f6a9c41b80"
down_revision: str | Sequence[str] | None = "a5d81c3e9f27"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _updated_at() -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(
        "updated_at",
        sa.DateTime(timezone=True),
        server_default=sa.text("now()"),
        nullable=False,
    )


def upgrade() -> None:
    op.create_table(
        "purpose_settings",
        sa.Column("key", sa.String(length=50), nullable=False),
        sa.Column("label", sa.String(length=60), nullable=True),
        sa.Column("hint", sa.String(length=200), nullable=True),
        sa.Column("models", sa.String(length=200), nullable=True),
        sa.Column("basic_note", sa.String(length=200), nullable=True),
        sa.Column("plastic", sa.Boolean(), nullable=True),
        sa.Column("addon", sa.Boolean(), nullable=True),
        sa.Column("hidden", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=True),
        _updated_at(),
        sa.PrimaryKeyConstraint("key", name=op.f("pk_purpose_settings")),
    )
    op.create_table(
        "purpose_formats",
        sa.Column("format_key", sa.String(length=80), nullable=False),
        sa.Column("solver_key", sa.String(length=50), nullable=False),
        sa.Column("solver_label", sa.String(length=60), nullable=False),
        sa.Column(
            "levels",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="{}",
            nullable=False,
        ),
        _updated_at(),
        sa.PrimaryKeyConstraint("format_key", name=op.f("pk_purpose_formats")),
    )


def downgrade() -> None:
    op.drop_table("purpose_formats")
    op.drop_table("purpose_settings")
