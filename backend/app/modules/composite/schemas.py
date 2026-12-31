"""역공학 API 의 요청 · 응답 모양."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class InverseInputOut(BaseModel):
    """해석에 넣을 값 하나와 그 출처."""

    key: str
    label: str
    value: float | None
    """비어 있으면 등록된 곳이 없다 — 화면이 이 칸만 묻는다."""
    si_unit: str
    dimension: str | None
    source: str | None
    """「시편 실측」 「규격 공칭」 「시험 조건」 「재료에 적은 밀도」 처럼 사람이 읽는 말."""
    kept_in: str
    """물어서 받은 값을 어디에 적는가 — `test`(이 시험에 저장) · `run`(이 실행에만)."""


class InverseLawOut(BaseModel):
    key: str
    label: str
    evaluations: int
    """많아야 몇 번 해석하는가."""


class InverseReadinessOut(BaseModel):
    """「역공학 처리」 단추가 물어보는 것 — 누를 수 있나, 무엇이 모자라나."""

    applies: bool
    """이 시험이 3점 굽힘인가. 아니면 단추를 안 그린다."""
    problem: str | None
    """지금 못 돌리는 까닭. 있으면 단추가 꺼지고 이 말이 보인다."""
    inputs: list[InverseInputOut]
    laws: list[InverseLawOut]
    suggested_laws: list[str]
    """재료 전문가가 고른 식. 비어 있으면 사람이 고른다."""
    law_reasons: list[str]
    simulated_solver: bool
    """가상 솔버로 돈다 — 값이 재료의 것이 아니다."""
    active_run_id: uuid.UUID | None
    last_run_id: uuid.UUID | None


class InverseRunRequest(BaseModel):
    test_run_id: uuid.UUID
    law: Literal["swift", "hs"] | None = None
    """비우면 재료 전문가의 판정을 따른다. 판정이 없으면 골라야 한다."""
    inputs: dict[str, float] = Field(default_factory=dict)
    """등록된 곳이 없어 사람이 넣은 값(SI). 이미 있는 값은 덮지 않는다."""


class InverseRunOut(BaseModel):
    id: uuid.UUID
    status: str
    test_run_id: uuid.UUID
    test_name: str
    test_code: str
    material_id: uuid.UUID
    material_name: str
    geometry_source: str
    procedure: str
    laws: list[str]
    law_source: str
    law_reasons: list[str]
    solver: str
    jobs_done: int
    jobs_total: int
    cancel_requested: bool
    message: str | None
    result_id: uuid.UUID | None
    created_by: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class InverseMetricOut(BaseModel):
    name: str
    observed: float
    simulated: float | None
    si_unit: str
    error_pct: float | None


class InverseCoefficientOut(BaseModel):
    key: str
    label: str
    value: float
    si_unit: str
    dimension: str | None


class InverseCurveOut(BaseModel):
    x: list[float]
    y: list[float]


class InverseTrialOut(BaseModel):
    """식 하나로 맞춘 결과."""

    law: str
    status: str
    message: str
    jobs_done: int
    coefficients: list[InverseCoefficientOut]
    metrics: list[InverseMetricOut]
    r2: float | None
    tested_strain: float | None
    measured: InverseCurveOut
    simulated: InverseCurveOut
    hardening: InverseCurveOut
    """소성변형률-진응력 표."""


class InverseRunDetailOut(InverseRunOut):
    inputs: list[InverseInputOut]
    engine_version: str | None
    engine_commit: str | None
    trials: list[InverseTrialOut]
    can_cancel: bool
