"""역공학 실행의 기록.

처리 결과(`ProcessingResult`)와 따로 두는 까닭: 결과는 불변이고 끝난 것만 있다. 여기는 몇 시간
도는 동안의 진행 · 멈춤 · 실패와, **무엇을 넣고 어느 식으로 왜 돌렸는가**가 산다. 맞춘 것이
합격 기준에 들면 그 시험의 처리 결과 한 벌이 생기고 `result_id` 가 그것을 가리킨다.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PgUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base

#: 아직 끝나지 않은 상태. 부분 인덱스(마이그레이션)와 같은 목록이어야 한다.
ACTIVE = ("queued", "running")
#: `failed` 는 못 돌린 것, `blocked` 는 끝까지 돌았지만 합격 기준 밖인 것.
STATUSES = (*ACTIVE, "done", "blocked", "failed", "cancelled")

#: 형상이 어디서 왔는가. 지금은 표준 시편의 치수뿐이고, 저장해 둔 적층(`saved`)과 외부 플랫폼
#: (`external`)은 자리만 있다 — 복합재 · 오픈셀을 넣을 때 실행 기록의 모양이 안 바뀌게.
GEOMETRY_SOURCES = ("specimen", "saved", "external")


class InverseRun(Base):
    """역공학 한 건 — 시험 하나를 해석으로 되풀이해 맞춘 일."""

    __tablename__ = "inverse_runs"
    __table_args__ = (
        Index(
            "uq_inverse_runs_active_test",
            "test_run_id",
            unique=True,
            # 단추를 두 번 누르거나 둘이 함께 눌러도 한 건만 돈다 — 한 건이 몇 시간이다.
            postgresql_where=text("status IN ('queued', 'running')"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    material_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("materials.id", ondelete="CASCADE"), index=True
    )
    test_run_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("test_runs.id", ondelete="CASCADE"), index=True
    )
    curve_key: Mapped[str] = mapped_column(String(50))
    geometry_source: Mapped[str] = mapped_column(
        String(20), default="specimen", server_default="specimen"
    )
    procedure: Mapped[str] = mapped_column(String(80))
    """matfit 의 절차 이름(`bending.3point@1`)."""

    status: Mapped[str] = mapped_column(
        String(20), default="queued", server_default="queued", index=True
    )
    laws: Mapped[list[str]] = mapped_column(JSONB, default=list, server_default="[]")
    """돌릴 경화식 — 차례대로. 판정이 확실하면 하나, 애매하면 둘."""
    law_source: Mapped[str] = mapped_column(String(20))
    """누가 골랐나 — `person` 또는 `expert`(재료 전문가)."""
    law_reasons: Mapped[list[str]] = mapped_column(JSONB, default=list, server_default="[]")
    law_verdict: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    """재료 전문가의 판정 그대로. 사람이 골랐어도 그때의 판정이 있으면 남긴다."""

    inputs: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, default=list, server_default="[]"
    )
    """`[{key, label, value, si_unit, dimension, source}]` — 넣은 값과 그 출처."""
    solver: Mapped[str] = mapped_column(String(20))
    """`lsdyna` · `mock`. 가상 솔버로 돈 것은 끝까지 그렇게 보인다."""
    engine: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    """matfit 의 판(버전 · 커밋)."""

    jobs_done: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    jobs_total: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    """많아야 몇 번 해석하는가. 일찍 맞으면 다 쓰지 않는다."""
    cancel_requested: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false"
    )
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    worker_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    heartbeat_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    message: Mapped[str | None] = mapped_column(Text, nullable=True)
    """실패했거나 기준에 못 든 까닭."""

    trials: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, default=list, server_default="[]"
    )
    """식마다의 결과 — 계수 · 오차 · 하중-처짐 비교 곡선(`services.trial_of`)."""
    result_id: Mapped[uuid.UUID | None] = mapped_column(
        PgUUID(as_uuid=True),
        ForeignKey("processing_results.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    created_by_id: Mapped[uuid.UUID | None] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("users.id"), index=True, nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
