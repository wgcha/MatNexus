"""시험데이터를 골라 카드를 만드는 창구 — 일반 화면의 3단계(ADR 0103).

GET  /fitting/test-data          재료의 원천 · 묶음 · 기본 선택 · 더 새로운 시험
POST /fitting/test-data/card     고른 시험 + 평균/하위/상위 → 초안 카드(있으면 그 카드)
"""

from __future__ import annotations

import uuid
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.modules.accounts.models import User
from app.modules.fitting import purposes, renderers, test_data
from app.modules.fitting.models import PropertyCard
from app.modules.fitting.purpose_routes import (
    MaterialPurposesOut,
    PurposeReadinessRequest,
    purpose_readiness,
)
from app.modules.fitting.routes import (
    _representative,
    _save_card,
    build_card,
    build_card_from_group,
)
from app.modules.fitting.schemas import (
    CurveBasisIn,
    GroupCardSaveRequest,
    PropertyCardOut,
    PropertyCardSaveRequest,
)
from app.modules.grouping import services as grouping_services
from app.modules.statistics import services as statistics_services
from app.modules.tests.models import TestRun
from app.shared.auth import current_user
from app.shared.errors import AppError, NotFound
from matcore import cards, fitting, registry, statistics
from matcore import groups as groupkit

router = APIRouter(prefix="/fitting", tags=["fitting"])

Stat = Literal["mean", "lower", "upper"]


class TestDataRunOut(BaseModel):
    id: uuid.UUID
    code: str
    name: str


class TestDataBundleOut(BaseModel):
    day: date
    dated: bool
    """시험일이 적혀 있나. 아니면 `day` 는 등록일이다."""
    speed: str | None
    runs: list[TestDataRunOut]


class TestDataBranchOut(BaseModel):
    orientation: str
    temperature_k: float | None
    temperature: str
    bundles: list[TestDataBundleOut]
    """최근 시험일 먼저."""


class TestDataStatOut(BaseModel):
    key: Stat
    label: str


class TestDataSourceOut(BaseModel):
    key: str
    label: str
    reason: str | None
    """비어 있지 않으면 이 원천으로는 카드를 못 만든다 — 그 까닭."""
    stats: list[TestDataStatOut]
    min_runs: int
    branches: list[TestDataBranchOut]
    start: int
    """이 원천을 고르면 먼저 설 갈래(`branches` 의 자리) — 상온이 있으면 상온."""
    left_out: int
    """못 쓰는 시험 수 — 채택한 결과가 없거나 필요한 곡선 · 값이 없다."""


class TestDataDefaultOut(BaseModel):
    source: str
    branch: int
    bundle: int


class TestDataCurrentOut(BaseModel):
    code: str
    label: str
    status: str


class TestDataNewerOut(BaseModel):
    card_code: str
    card_day: date
    """그 카드가 쓴 시험 가운데 가장 늦은 시험일."""
    day: date
    count: int


class TestDataOut(BaseModel):
    recommended: Literal["card", "tests"]
    """기본 선택 — 있는 카드(`card`)냐 최신 시험의 평균(`tests`)이냐. 확정 카드가 먼저다."""
    default: TestDataDefaultOut | None
    current: TestDataCurrentOut | None
    """시험을 따로 고르지 않으면 이 목적에서 나갈 카드."""
    newer: TestDataNewerOut | None
    """있는 카드보다 새로운 시험 묶음."""
    sources: list[TestDataSourceOut]


class TestDataCardIn(BaseModel):
    material_id: uuid.UUID
    test_type_key: str
    orientation: str
    temperature_k: float | None
    """`null` 은 온도 미기재 갈래."""
    test_run_ids: list[uuid.UUID] = Field(min_length=1, max_length=200)
    stat: Stat = "mean"


def _stats(method: test_data.Method | None) -> list[TestDataStatOut]:
    if method is None:
        return []
    keys: tuple[Stat, ...] = (
        ("mean",) if method.route == "group" else ("mean", "lower", "upper")
    )
    return [TestDataStatOut(key=one, label=test_data.stat_label(one)) for one in keys]


def _min_runs(method: test_data.Method | None) -> int:
    if method is None or method.route != "group":
        return 1
    return groupkit.min_members(registry.get(method.plugin))


def _start(source: test_data.Source) -> int:
    found = test_data.default_of(source)
    return source.branches.index(found[0]) if found else 0


def _used_card(
    db: Session, row: MaterialPurposesOut, purpose: str
) -> tuple[PropertyCard | None, bool]:
    """이 목적에서 지금 나가는 카드와, 그것이 목적에 맞는(`full`) 카드인가."""
    state = next(one for one in row.purposes if one.key == purpose)
    ready = [fmt for one in state.solvers for fmt in one.formats if fmt.card_id]
    # 맞는 카드 먼저, 그 안에서는 확정 먼저.
    ready.sort(key=lambda one: (one.level != "full", one.card_status != "published"))
    if not ready:
        return None, False
    return db.get(PropertyCard, ready[0].card_id), ready[0].level == "full"


def _newer(
    db: Session, card: PropertyCard, sources: list[test_data.Source]
) -> TestDataNewerOut | None:
    ids = {uuid.UUID(str(one)) for one in (card.source or {}).get("test_run_ids") or []}
    used = list(db.scalars(select(TestRun).where(TestRun.id.in_(ids)))) if ids else []
    if not used:
        return None
    last = max(test_data.day_of(one) for one in used)
    kinds = {one.test_type_id for one in used}
    for source in sources:
        for branch in source.branches:
            if (
                branch.group.test_type.id not in kinds
                or branch.group.orientation != card.orientation
                or not test_data.is_room(branch.group.temperature_k)
            ):
                continue
            fresh = [one for one in branch.bundles if one.day > last]
            if fresh:
                return TestDataNewerOut(
                    card_code=card.code,
                    card_day=last,
                    day=fresh[0].day,
                    count=sum(len(one.members) for one in fresh),
                )
    return None


@router.get("/test-data", response_model=TestDataOut)
def test_data_of(
    material_id: uuid.UUID,
    purpose: str = Query(description="`GET /fitting/purposes` 의 key"),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> TestDataOut:
    """카드로 만들 수 있는 시험을 원천 · 방향/온도 · 시험일로 나눠 준다."""
    cards.load_builtin()
    fitting.load_builtin()
    wanted = next((one for one in purposes.load() if one.key == purpose), None)
    if wanted is None:
        raise NotFound("MNX-FITTING-0056", "그런 사용목적이 없습니다.")
    material, groups = statistics_services.groups_for_material(db, user, material_id)
    sources = test_data.sources_of(material, groups)

    row = purpose_readiness(PurposeReadinessRequest(material_ids=[material.id]), user, db)[0]
    card, full = _used_card(db, row, purpose)
    chosen = test_data.default_source(sources)
    default: TestDataDefaultOut | None = None
    if chosen is not None:
        found = test_data.default_of(chosen)
        assert found is not None
        default = TestDataDefaultOut(
            source=chosen.key,
            branch=chosen.branches.index(found[0]),
            bundle=found[0].bundles.index(found[1]),
        )
    # 초안은 최신 시험에 자리를 내준다 — 다만 시험 하나로는 못 만드는 카드(속도별 소성 …)를
    # 모자란 카드로 바꾸지는 않는다.
    targets = {one.key: one for one in renderers.all_renderers(db)}
    keep = card is not None and (
        card.status == "published"
        or (
            full
            and chosen is not None
            and chosen.method is not None
            and not test_data.fits_purpose(chosen.method, wanted, targets)
        )
    )
    return TestDataOut(
        recommended="card" if keep or default is None else "tests",
        default=default,
        current=(
            TestDataCurrentOut(code=card.code, label=card.label, status=card.status)
            if card is not None
            else None
        ),
        newer=_newer(db, card, sources) if card is not None else None,
        sources=[
            TestDataSourceOut(
                key=one.key,
                label=one.label,
                reason=one.reason,
                stats=_stats(one.method),
                min_runs=_min_runs(one.method),
                left_out=one.left_out,
                start=_start(one),
                branches=[
                    TestDataBranchOut(
                        orientation=branch.group.orientation,
                        temperature_k=branch.group.temperature_k,
                        temperature=test_data.temperature_text(branch.group.temperature_k),
                        bundles=[
                            TestDataBundleOut(
                                day=bundle.day,
                                dated=bundle.dated,
                                speed=test_data.speed_text(bundle.speed),
                                runs=[
                                    TestDataRunOut(
                                        id=member.run.id,
                                        code=member.run.code,
                                        name=member.run.record_name,
                                    )
                                    for member in bundle.members
                                ],
                            )
                            for bundle in branch.bundles
                        ],
                    )
                    for branch in one.branches
                ],
            )
            for one in sources
        ],
    )


@router.post("/test-data/card", response_model=PropertyCardOut, status_code=201)
def create_test_data_card(
    payload: TestDataCardIn,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> PropertyCardOut:
    """고른 시험으로 초안 카드를 만든다. **같은 선택 · 같은 값의 카드가 있으면 그것을 준다** —
    같은 단추를 누를 때마다 초안이 쌓이지 않게."""
    cards.load_builtin()
    fitting.load_builtin()
    material, groups = statistics_services.groups_for_material(db, user, payload.material_id)
    group = statistics_services.pick_group(
        groups, payload.test_type_key, payload.orientation, payload.temperature_k
    )
    if group is None:
        raise NotFound("MNX-FITTING-0001", "그 묶음을 찾을 수 없습니다.")
    wanted = set(payload.test_run_ids)
    members = [one for one in group.members if one.run.id in wanted]
    # 길은 원천 전체로 정한다 — 고른 시험만 보면 화면이 말한 길과 달라질 수 있다.
    method = test_data.method_of(
        material,
        payload.test_type_key,
        [
            member
            for one in groups
            if one.test_type.key == payload.test_type_key
            for member in one.members
        ],
    )
    if method is None:
        raise AppError(
            "MNX-FITTING-0057",
            "이 시험의 결과로는 아직 카드를 자동으로 만들지 못합니다.",
            status=422,
        )
    if len(members) != len(wanted) or not all(method.takes(one) for one in members):
        raise AppError(
            "MNX-FITTING-0057",
            "고른 시험 중 지금은 쓸 수 없는 것이 있습니다(채택이 바뀌었거나 필요한 결과가 "
            "없음). 시험데이터를 다시 고르세요.",
            status=422,
        )
    if payload.stat not in {one.key for one in _stats(method)}:
        raise AppError(
            "MNX-FITTING-0057",
            f"{group.test_type.label}은 평균으로만 카드를 만듭니다.",
            status=422,
        )

    runs = [one.run for one in members]
    selection = test_data.as_dict(
        group, runs, [str(one.result.id) for one in members], payload.stat
    )
    label = " · ".join(
        [
            f"{group.test_type.label} {selection['days']}",
            f"{group.orientation} {test_data.temperature_text(group.temperature_k)}",
            str(selection["stat_label"]),
            f"{len(runs)}건",
        ]
    )[:120]
    if method.route == "group":
        row = grouping_services.create(
            db, user, plugin_id=method.plugin, run_ids=[one.id for one in runs]
        )
        item = build_card_from_group(
            db, user, GroupCardSaveRequest(group_result_id=row.id, label=label)
        )
        return _save_card(db, user, item, selection)

    basis = (
        CurveBasisIn(kind=payload.stat, method="sd", k=purposes.load_test_data().band_k)
        if payload.stat != "mean"
        else None
    )
    family, note = None, None
    if method.route == "hyperelastic":
        found = _representative(
            db,
            user,
            material.id,
            payload.test_type_key,
            payload.orientation,
            fitting.FAMILIES[method.families[0]],
            payload.test_run_ids,
            statistics.CurveBasis(basis.kind, basis.method, basis.k) if basis else None,
            payload.temperature_k,
        )
        fits = fitting.compare(found.x, found.y, method.families)
        if not fits:
            raise AppError(
                "MNX-FITTING-0057", "이 곡선에 맞는 초탄성 식을 찾지 못했습니다.", status=422
            )
        family = fits[0].family
        note = f"초탄성 식은 오차가 가장 작은 {fits[0].label} 을 자동으로 골랐습니다."
    item = build_card(
        db,
        user,
        PropertyCardSaveRequest(
            material_id=material.id,
            test_type_key=payload.test_type_key,
            orientation=payload.orientation,
            temperature_k=payload.temperature_k,
            test_run_ids=payload.test_run_ids,
            label=label,
            basis=basis,
            family=family,
            note=note,
        ),
    )
    return _save_card(db, user, item, selection)
