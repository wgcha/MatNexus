"""역공학 API — 시험의 「역공학 처리」 단추와 복합 물성의 진행 상태 화면이 쓴다(ADR 0110)."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import Select, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.modules.accounts.models import User
from app.modules.composite import services
from app.modules.composite.models import ACTIVE, STATUSES, InverseRun
from app.modules.composite.schemas import (
    InverseInputOut,
    InverseLawOut,
    InverseReadinessOut,
    InverseRunDetailOut,
    InverseRunOut,
    InverseRunRequest,
    InverseTrialOut,
)
from app.modules.materials.models import Material
from app.modules.tests.models import TestRun
from app.shared import permissions
from app.shared.auth import current_user
from app.shared.errors import AppError, Conflict, NotFound
from app.shared.pagination import Page, clamp_limit
from app.shared.permissions import get_run, visible_runs
from matcore.inverse import three_point

router = APIRouter(prefix="/composite/inverse-runs", tags=["composite"])


def _visible(db: Session, user: User) -> Select[tuple[InverseRun]]:
    """시험을 볼 수 있으면 그 실행도 본다. 지운 시험의 것은 함께 안 보인다."""
    runs = visible_runs(db, user).with_only_columns(TestRun.id).order_by(None)
    return select(InverseRun).where(
        InverseRun.test_run_id.in_(runs),
        InverseRun.material_id.in_(permissions.visible_material_ids(db, user)),
    )


def _get(db: Session, user: User, run_id: uuid.UUID) -> InverseRun:
    item = db.scalar(_visible(db, user).where(InverseRun.id == run_id))
    if item is None:
        raise NotFound("MNX-COMPOSITE-0001", "역공학 실행을 찾을 수 없습니다.")
    return item


def _fields(db: Session, items: Sequence[InverseRun]) -> dict[uuid.UUID, dict[str, Any]]:
    """목록이 함께 보일 이름들 — 한 번에 읽는다."""
    if not items:
        return {}
    rows = db.execute(
        select(InverseRun.id, TestRun.record_name, TestRun.code, Material.record_name, User)
        .join(TestRun, TestRun.id == InverseRun.test_run_id)
        .join(Material, Material.id == InverseRun.material_id)
        .outerjoin(User, User.id == InverseRun.created_by_id)
        .where(InverseRun.id.in_([one.id for one in items]))
    ).all()
    named = {row[0]: row for row in rows}
    return {
        one.id: {
            "id": one.id,
            "status": one.status,
            "test_run_id": one.test_run_id,
            "test_name": named[one.id][1],
            "test_code": named[one.id][2],
            "material_id": one.material_id,
            "material_name": named[one.id][3],
            "geometry_source": one.geometry_source,
            "procedure": one.procedure,
            "laws": one.laws,
            "law_source": one.law_source,
            "law_reasons": one.law_reasons,
            "solver": one.solver,
            "jobs_done": one.jobs_done,
            "jobs_total": one.jobs_total,
            "cancel_requested": one.cancel_requested,
            "message": one.message,
            "result_id": one.result_id,
            "created_by": named[one.id][4].display_name if named[one.id][4] else None,
            "created_at": one.created_at,
            "started_at": one.started_at,
            "finished_at": one.finished_at,
        }
        for one in items
    }


def _detail(db: Session, user: User, item: InverseRun) -> InverseRunDetailOut:
    run = db.get(TestRun, item.test_run_id)
    return InverseRunDetailOut(
        **_fields(db, [item])[item.id],
        inputs=[InverseInputOut(**one) for one in item.inputs],
        engine_version=item.engine.get("version"),
        engine_commit=item.engine.get("commit"),
        trials=[InverseTrialOut(**one) for one in item.trials],
        can_cancel=(
            item.status in ACTIVE
            and not item.cancel_requested
            and run is not None
            and (item.created_by_id == user.id or permissions.editor(db, user).allows(run))
        ),
    )


@router.get("/readiness", response_model=InverseReadinessOut)
def readiness(
    test_run_id: uuid.UUID = Query(),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> InverseReadinessOut:
    """이 시험에서 단추를 누를 수 있나 — 넣을 값과 출처, 모자란 값, 고를 식."""
    run = get_run(db, user, test_run_id)
    applies = services.is_flexural(db, run)
    ready = services.readiness(db, run) if applies else services.Readiness([], None, None)
    last = db.scalar(
        select(InverseRun)
        .where(InverseRun.test_run_id == run.id)
        .order_by(InverseRun.created_at.desc())
        .limit(1)
    )
    active = services.active_run(db, run.id)
    return InverseReadinessOut(
        applies=applies,
        problem=ready.problem,
        inputs=[InverseInputOut(**one.as_dict()) for one in ready.inputs],
        laws=[
            InverseLawOut(key=key, label=label, evaluations=three_point.evaluations(key))
            for key, label in three_point.LAWS.items()
        ],
        suggested_laws=list(ready.verdict.laws) if ready.verdict else [],
        law_reasons=list(ready.verdict.reasons) if ready.verdict else [],
        simulated_solver=get_settings().inverse_solver == "mock",
        active_run_id=active.id if active else None,
        last_run_id=last.id if last else None,
    )


@router.post("", response_model=InverseRunDetailOut, status_code=201)
def start(
    payload: InverseRunRequest,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> InverseRunDetailOut:
    """역공학을 줄에 세운다. 등록된 값은 서버가 모으고, 빠진 값만 받는다."""
    run = get_run(db, user, payload.test_run_id)
    permissions.require_edit(db, user, run, code="MNX-COMPOSITE-0009")
    if services.active_run(db, run.id):
        raise Conflict("MNX-COMPOSITE-0010", "이 시험은 이미 역공학이 돌고 있습니다.")
    try:
        item = services.create(db, run, law=payload.law, given=payload.inputs, user_id=user.id)
        db.commit()
    except IntegrityError as exc:
        # 둘이 동시에 눌렀다 — 부분 유니크 인덱스가 하나만 통과시킨다.
        db.rollback()
        raise Conflict("MNX-COMPOSITE-0010", "이 시험은 이미 역공학이 돌고 있습니다.") from exc
    return _detail(db, user, item)


@router.get("", response_model=Page[InverseRunOut])
def list_runs(
    status: str | None = Query(default=None, description="`active` 면 도는 것 · 대기만"),
    test_run_id: uuid.UUID | None = Query(default=None),
    material_id: uuid.UUID | None = Query(default=None),
    limit: int | None = Query(default=None, le=1000),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> Page[InverseRunOut]:
    """역공학 실행 목록. 최신이 위다."""
    query = _visible(db, user)
    if status == "active":
        query = query.where(InverseRun.status.in_(ACTIVE))
    elif status:
        if status not in STATUSES:
            raise AppError("MNX-COMPOSITE-0011", "허용되지 않는 상태입니다.", status=422)
        query = query.where(InverseRun.status == status)
    if test_run_id:
        query = query.where(InverseRun.test_run_id == test_run_id)
    if material_id:
        query = query.where(InverseRun.material_id == material_id)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    size = clamp_limit(limit)
    items = list(
        db.scalars(query.order_by(InverseRun.created_at.desc()).limit(size).offset(offset))
    )
    fields = _fields(db, items)
    return Page(
        items=[InverseRunOut(**fields[one.id]) for one in items],
        total=int(total),
        limit=size,
        offset=offset,
    )


@router.get("/{run_id}", response_model=InverseRunDetailOut)
def get_one(
    run_id: uuid.UUID,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> InverseRunDetailOut:
    return _detail(db, user, _get(db, user, run_id))


@router.post("/{run_id}/cancel", response_model=InverseRunDetailOut)
def cancel(
    run_id: uuid.UUID,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> InverseRunDetailOut:
    """멈춘다. 도는 중이면 지금 풀고 있는 해석을 끊고 멈춘다."""
    item = _get(db, user, run_id)
    if item.created_by_id != user.id:
        run = get_run(db, user, item.test_run_id)
        permissions.require_edit(db, user, run, code="MNX-COMPOSITE-0009")
    db.refresh(item, with_for_update=True)
    if item.status not in ACTIVE:
        raise Conflict("MNX-COMPOSITE-0012", "이미 끝난 실행입니다.")
    item.cancel_requested = True
    if item.status == "queued":
        item.status = "cancelled"
        item.finished_at = datetime.now(UTC)
    db.commit()
    return _detail(db, user, item)
