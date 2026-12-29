"""사용목적으로 카드를 찾는 창구 — 일반 사용자 화면이 부른다. **읽기만 한다.**

    GET  /fitting/purposes             목적 · 솔버 표(`purposes.json`)
    POST /fitting/purpose-readiness    재료들을 목적마다 대어 본 결과

`routes.py` 가 이미 커서 따로 둔다. 덱을 만드는 규칙과 표 검사는 그쪽 것을 그대로 쓴다.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Iterable

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.modules.accounts.models import User
from app.modules.catalog.models import CatalogLink, CatalogMaterial
from app.modules.fitting import purposes, renderers
from app.modules.fitting.models import PropertyCard
from app.modules.fitting.routes import _deck, _table_problem, auto_pickable
from app.modules.materials.models import Material, Sample, Specimen
from app.modules.tests.models import TestRun, TestType
from app.shared import permissions
from app.shared.auth import current_user
from matcore import cards, export

router = APIRouter(prefix="/fitting", tags=["fitting"])

#: 한 번에 대어 보는 재료 수 — 부품표 덱(`BomDeckIn.rows`)과 같다.
MATERIALS_MAX = 200


class PurposeSolverOut(BaseModel):
    key: str
    label: str


class PurposeOut(BaseModel):
    key: str
    label: str
    hint: str
    models: str
    """어떤 물성 모델을 뜻하나 — 화면은 작은 글씨로만 보인다."""
    basic_note: str
    """`basic` 카드가 무엇이 모자란가. 받는 사람이 모르면 준정적 곡선으로 낙하를 푼다."""
    unsupported: list[str]
    """이 목적에 쓰지만 아직 형식이 없는 솔버(Moldflow …)."""
    solvers: list[PurposeSolverOut]


class PurposeReadinessRequest(BaseModel):
    material_ids: list[uuid.UUID] = Field(min_length=1, max_length=MATERIALS_MAX)
    card_ids: list[uuid.UUID] = Field(default_factory=list, max_length=MATERIALS_MAX)
    """그 재료는 이 카드로만 대어 본다 — 시험데이터를 골라 만든 것. 답의 `chosen` 에 그
    카드가 없으면 못 쓰는 카드(지워짐 · 사용 중지)이고, 기본 카드로 대어 본 것이다."""
    addons: bool = False
    """덧붙이는 카드의 목적(피로 · 내구)도 답하나. **기본은 뺀다** — CAE 플러그인은 받은 카드를
    새 재료로 등록하는데, S-N 카드는 이미 있는 재료에 붙는다. 설치된 플러그인은 안 보낸다."""


class PurposeMissingOut(BaseModel):
    label: str
    tests: list[str]
    """그것을 내는 시험 이름."""
    has_data: bool
    """이 재료에 그 시험이 이미 있나 — 있으면 시험 없이 카드만 만들면 된다."""


class PurposeFormatOut(BaseModel):
    key: str
    label: str
    extension: str
    level: purposes.Level
    ready: bool
    card_id: uuid.UUID | None
    card_code: str | None
    card_status: str | None
    missing: list[PurposeMissingOut]


class PurposeSolverStateOut(BaseModel):
    key: str
    label: str
    state: purposes.State
    formats: list[PurposeFormatOut]
    wanted: str | None
    """목적에 맞는 카드가 없을 때 이 재료에 만들 형식의 key.

    모자란 물성은 그 형식의 `missing` 이다."""


class PurposeStateOut(BaseModel):
    key: str
    state: purposes.State
    solvers: list[PurposeSolverStateOut]


class PurposeChosenCardOut(BaseModel):
    card_id: uuid.UUID
    label: str
    """화면에 적을 이름 — 「인장시험 2026-10-01 · 평균 · 5건」."""
    lacks: list[str]
    """탄성 칸 가운데 빈 것(탄성계수 · 푸아송비 · 밀도) — 시험이 안 주는 값이라 재료에 안
    적혀 있으면 비고, 그러면 어느 솔버로도 안 나온다. S-N 카드는 인장강도다."""


class MaterialPurposesOut(BaseModel):
    material_id: uuid.UUID
    material_code: str
    material_name: str
    catalog_material_id: uuid.UUID | None
    """이어 둔 문헌 재료 — 부품표 덱이 사내 카드가 없는 줄을 이것으로 보충한다."""
    catalog_material_name: str | None
    chosen: PurposeChosenCardOut | None = None
    """`card_ids` 로 고른 카드. 있으면 아래 상태는 이 카드 하나로 본 것이다."""
    purposes: list[PurposeStateOut]


@router.get("/purposes", response_model=list[PurposeOut])
def list_purposes(
    addons: bool = Query(
        default=False, description="구조 재료에 덧붙이는 카드의 목적(피로 · 내구)도 줄지"
    ),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> list[PurposeOut]:
    """사용목적 표. 화면이 목적 이름이나 솔버를 따로 들지 않는다."""
    return [
        PurposeOut(
            key=one.key,
            label=one.label,
            hint=one.hint,
            models=one.models,
            basic_note=one.basic_note,
            unsupported=one.unsupported,
            solvers=[PurposeSolverOut(key=s.key, label=s.label) for s in one.solvers],
        )
        for one in purposes.resolve(
            purposes.load(), {one.key: one for one in renderers.all_renderers(db)}
        )
        if addons or not one.addon
    ]


def _refuses(deck: export.Deck, target: export.Renderer) -> str | None:
    """형식은 맞는데 표가 덱에 못 실리는 카드(네킹 뒤를 안 자른 곡선) — 내려받기가 거절한다."""
    if not any(need.block == "table" and not need.optional for need in target.needs):
        return None
    return _table_problem(deck)


def _lacks(
    card: PropertyCard, addon_tests: set[str], targets: Iterable[export.Renderer]
) -> list[str]:
    """시험이 안 주는 값 가운데 이 카드에 빈 것 — 재료에 적으면 채워진다."""
    selection = (card.source or {}).get("selection") or {}
    if selection.get("test_type") in addon_tests:
        # 덧붙이는 카드다 — 탄성은 구조 재료의 카드가 든다. 형식이 요구하는 곁칸만 본다.
        deck = _deck(card, name="CARD")
        return list(
            dict.fromkeys(
                label
                for target in targets
                for need in target.needs
                if not need.optional and deck.has(need.block)
                for label in purposes.stated_gaps(deck, need, cards.block(need.block))
            )
        )
    have = ((card.blocks or {}).get("elastic") or {}).get("values") or {}
    return [
        slot.label
        for slot in cards.block("elastic").produces
        if slot.key in ("youngs_modulus", "poisson_ratio", "density")
        and have.get(slot.key) is None
    ]


@router.post("/purpose-readiness", response_model=list[MaterialPurposesOut])
def purpose_readiness(
    payload: PurposeReadinessRequest,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> list[MaterialPurposesOut]:
    """재료마다 · 목적마다 어느 솔버 카드가 나오나. 보낸 차례대로 준다.

    POST 인 까닭은 재료 목록을 몸에 싣기 때문이다 — 아무것도 저장하지 않는다. 지워진 재료는
    빠진다(바구니에 담아 둔 뒤 지워질 수 있다).
    """
    cards.load_builtin()
    ids = list(dict.fromkeys(payload.material_ids))
    materials = {
        one.id: one
        for one in db.scalars(
            permissions.visible_materials(db, user).where(Material.id.in_(ids))
        )
    }

    decks: dict[uuid.UUID, list[tuple[PropertyCard, export.Deck]]] = defaultdict(list)
    rows = db.scalars(
        select(PropertyCard)
        .where(PropertyCard.material_id.in_(materials))
        .where(PropertyCard.status != "deprecated")
        .where(or_(auto_pickable(), PropertyCard.id.in_(payload.card_ids)))
        .order_by(PropertyCard.updated_at.desc())
    )
    # 확정된 것 먼저, 같으면 최근 것 먼저(`_cards_for_material` 과 같은 차례).
    for card in sorted(rows, key=lambda one: one.status != "published"):
        decks[card.material_id].append((card, _deck(card, name="CARD")))
    chosen: dict[uuid.UUID, PropertyCard] = {}
    wanted = set(payload.card_ids)
    for material_id, items in decks.items():
        mine = [one for one in items if one[0].id in wanted]
        if mine:
            decks[material_id] = mine[:1]
            chosen[material_id] = mine[0][0]

    tested: dict[uuid.UUID, set[str]] = defaultdict(set)
    for material_id, key in db.execute(
        select(Sample.material_id, TestType.key)
        .join(Specimen, Specimen.sample_id == Sample.id)
        .join(TestRun, TestRun.specimen_id == Specimen.id)
        .join(TestType, TestType.id == TestRun.test_type_id)
        .where(
            Sample.material_id.in_(materials),
            Sample.deleted_at.is_(None),
            Specimen.deleted_at.is_(None),
            TestRun.deleted_at.is_(None),
        )
        .distinct()
    ):
        tested[material_id].add(key)
    test_labels = {
        key: label
        for key, label in db.execute(
            select(TestType.key, TestType.label).where(TestType.deleted_at.is_(None))
        )
    }

    linked = {
        material_id: (catalog_id, name)
        for material_id, catalog_id, name in db.execute(
            select(CatalogLink.material_id, CatalogMaterial.id, CatalogMaterial.name)
            .join(CatalogMaterial, CatalogMaterial.id == CatalogLink.catalog_material_id)
            .where(CatalogLink.material_id.in_(materials))
        )
    }

    first = purposes.load_first_blocks()
    addon_tests = {key for one in purposes.load() if one.addon for key in one.tests}
    targets = {one.key: one for one in renderers.all_renderers(db)}
    table = [
        one
        for one in purposes.resolve(purposes.load(), targets)
        if payload.addons or not one.addon
    ]
    out: list[MaterialPurposesOut] = []
    for material_id in ids:
        material = materials.get(material_id)
        if material is None:
            continue
        have = tested[material_id]
        states = purposes.assess(
            table,
            decks=decks[material_id],
            tested=have,
            renderers=targets,
            refuses=_refuses,
            first=first.get(material.family.casefold()),
        )
        catalog = linked.get(material_id)
        out.append(
            MaterialPurposesOut(
                material_id=material.id,
                material_code=material.code,
                material_name=material.record_name,
                catalog_material_id=catalog[0] if catalog else None,
                catalog_material_name=catalog[1] if catalog else None,
                chosen=(
                    PurposeChosenCardOut(
                        card_id=picked.id,
                        label=picked.label,
                        lacks=_lacks(picked, addon_tests, targets.values()),
                    )
                    if (picked := chosen.get(material_id))
                    else None
                ),
                purposes=[
                    PurposeStateOut(
                        key=one.key,
                        state=one.state,
                        solvers=[_solver_out(s, have, test_labels) for s in one.solvers],
                    )
                    for one in states
                ],
            )
        )
    return out


def _solver_out(
    solver: purposes.SolverState, have: set[str], labels: dict[str, str]
) -> PurposeSolverStateOut:
    return PurposeSolverStateOut(
        key=solver.key,
        label=solver.label,
        state=solver.state,
        wanted=solver.wanted,
        formats=[
            PurposeFormatOut(
                key=one.key,
                label=one.label,
                extension=one.extension,
                level=one.level,
                ready=one.card is not None,
                card_id=one.card.id if one.card else None,
                card_code=one.card.code if one.card else None,
                card_status=one.card.status if one.card else None,
                missing=[
                    PurposeMissingOut(
                        label=gap.label,
                        tests=[labels.get(key, key) for key in gap.tests],
                        has_data=bool(have & set(gap.tests)),
                    )
                    for gap in one.missing
                ],
            )
            for one in solver.formats
        ],
    )
