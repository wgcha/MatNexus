"""역공학 실행 — 시험을 해석으로 되풀이해 맞춘 기록(ADR 0110)

Revision ID: a4e1b7c93d52
Revises: d2f6a9c41b80
Create Date: 2026-12-31 05:00:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "a4e1b7c93d52"
down_revision: Union[str, Sequence[str], None] = "d2f6a9c41b80"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

JSONB = postgresql.JSONB(astext_type=sa.Text())


def upgrade() -> None:
    op.create_table(
        "inverse_runs",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("material_id", sa.UUID(), nullable=False),
        sa.Column("test_run_id", sa.UUID(), nullable=False),
        sa.Column("curve_key", sa.String(length=50), nullable=False),
        sa.Column(
            "geometry_source", sa.String(length=20), server_default="specimen", nullable=False
        ),
        sa.Column("procedure", sa.String(length=80), nullable=False),
        sa.Column("status", sa.String(length=20), server_default="queued", nullable=False),
        sa.Column("laws", JSONB, server_default="[]", nullable=False),
        sa.Column("law_source", sa.String(length=20), nullable=False),
        sa.Column("law_reasons", JSONB, server_default="[]", nullable=False),
        sa.Column("law_verdict", JSONB, nullable=True),
        sa.Column("inputs", JSONB, server_default="[]", nullable=False),
        sa.Column("solver", sa.String(length=20), nullable=False),
        sa.Column("engine", JSONB, server_default="{}", nullable=False),
        sa.Column("jobs_done", sa.Integer(), server_default="0", nullable=False),
        sa.Column("jobs_total", sa.Integer(), server_default="0", nullable=False),
        sa.Column("cancel_requested", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("worker_id", sa.String(length=120), nullable=True),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("message", sa.Text(), nullable=True),
        sa.Column("trials", JSONB, server_default="[]", nullable=False),
        sa.Column("result_id", sa.UUID(), nullable=True),
        sa.Column("created_by_id", sa.UUID(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["material_id"],
            ["materials.id"],
            name=op.f("fk_inverse_runs_material_id_materials"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["test_run_id"],
            ["test_runs.id"],
            name=op.f("fk_inverse_runs_test_run_id_test_runs"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["result_id"],
            ["processing_results.id"],
            name=op.f("fk_inverse_runs_result_id_processing_results"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_id"],
            ["users.id"],
            name=op.f("fk_inverse_runs_created_by_id_users"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_inverse_runs")),
    )
    for column in (
        "material_id",
        "test_run_id",
        "status",
        "result_id",
        "created_by_id",
        "created_at",
    ):
        op.create_index(op.f(f"ix_inverse_runs_{column}"), "inverse_runs", [column])
    op.create_index(
        "uq_inverse_runs_active_test",
        "inverse_runs",
        ["test_run_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('queued', 'running')"),
    )


def downgrade() -> None:
    op.drop_table("inverse_runs")
