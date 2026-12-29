"""대체 재료를 묻는 창구 — **읽기만 한다.** 고르는 규칙은 `substitutes.py`.

GET  /fitting/substitutes    목적 · 솔버에 맞는 카드가 있고 물성이 가까운 재료
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from typing import Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.modules.accounts.models import User
from app.modules.fitting import purposes, renderers, substitutes
from app.modules.fitting.models import PropertyCard
from app.modules.fitting.purpose_routes import _refuses
from app.modules.fitting.routes import _deck, auto_pickable
from app.modules.materials.models import Material
from app.shared import permissions
from app.shared.auth import current_user
from app.shared.errors import NotFound
from matcore import cards

router = APIRouter(prefix="/fitting", tags=["fitting"])

#: 한 번에 권하는 수. 더 있으면 `found` 가 말한다.
SHOWN = 5


class SubstituteValueOut(BaseModel):
    key: str
    label: str
    si_unit: str
    mine: float
    theirs: float
    mine_source: substitutes.Source
    theirs_source: substitutes.Source
    difference: float
    """`상대 / 이 재료 - 1`."""
    close: bool
    """「가깝다」 로 보는 차이 안인가."""


class SubstituteOut(BaseModel):
    material_id: uuid.UUID
    material_code: str
    material_name: str
    category: str
    grade: str
    same_category: bool
    same_grade: bool
    basis: Literal["values", "grade"]
    """`grade` 는 핵심 물성을 못 견줬고 Grade 가 같아서 권하는 것."""
    card_code: str
    card_status: str
    format_label: str
    values: list[SubstituteValueOut]
    unknown: list[str]
    """상대에 값이 없어 못 견준 물성 이름."""


class SubstitutesOut(BaseModel):
    checked: int
    """같은 재료군에서 이 목적 · 솔버에 맞는 카드가 있는 재료 수."""
    found: int
    """그 가운데 물성이 가까운 재료 수. `items` 는 앞의 몇 개다."""
    unknown: int
    """견주지 못한 재료 수 — 핵심 물성 값이 상대에 없다. 「멀다」 와 다르다."""
    lacking: list[str]
    """비어 있지 않으면 **이 재료에** 핵심 물성 값이 하나도 없다 — 그 물성들의 이름."""
    items: list[SubstituteOut]


def _same_grade(one: Material, other: Material) -> bool:
    return one.category == other.category and one.grade == other.grade


@router.get("/substitutes", response_model=SubstitutesOut)
def find_substitutes(
    material_id: uuid.UUID,
    purpose: str = Query(description="`GET /fitting/purposes` 의 key"),
    solver: str = Query(description="그 목적의 솔버 key"),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> SubstitutesOut:
    """목적에 **맞는**(`full`) 카드가 있는 재료만 권한다 — 모자란 카드를 남의 재료로 받으면
    두 번 어긋난다."""
    cards.load_builtin()
    visible = permissions.visible_materials(db, user)
    origin = db.scalar(visible.where(Material.id == material_id))
    if origin is None:
        raise NotFound("MNX-MATERIALS-0001", "재료를 찾을 수 없습니다.")
    formats = {one.key: one for one in renderers.all_renderers(db)}
    table = purposes.resolve(purposes.load(), formats)
    wanted = next((one for one in table if one.key == purpose), None)
    target = (
        next((one for one in wanted.solvers if one.key == solver), None) if wanted else None
    )
    if wanted is None or target is None:
        raise NotFound("MNX-FITTING-0056", "그런 사용목적 · 솔버가 없습니다.")
    only = [wanted.model_copy(update={"solvers": [target.model_copy(update={"basic": []})]})]

    held: dict[uuid.UUID, list[PropertyCard]] = defaultdict(list)
    rows = db.scalars(
        select(PropertyCard)
        .where(
            PropertyCard.material_id.in_(
                visible.where(Material.family == origin.family).with_only_columns(Material.id)
            )
        )
        .where(PropertyCard.status != "deprecated")
        .where(auto_pickable())
        .order_by(PropertyCard.updated_at.desc())
    )
    for card in sorted(rows, key=lambda one: one.status != "published"):
        held[card.material_id].append(card)

    ready: dict[uuid.UUID, tuple[PropertyCard, str]] = {}
    for candidate_id, items in held.items():
        if candidate_id == origin.id:
            continue
        state = purposes.assess(
            only,
            decks=[(card, _deck(card, name="CARD")) for card in items],
            tested=set(),
            renderers=formats,
            refuses=_refuses,
        )[0]
        for one in (fmt for each in state.solvers for fmt in each.formats):
            if one.card is not None:
                ready[candidate_id] = (one.card, one.label)
                break

    pool = list(db.scalars(select(Material).where(Material.id.in_(ready))))
    properties = purposes.load_properties()
    values = substitutes.values_of(
        db,
        [origin, *pool],
        {origin.id: held[origin.id], **{key: [card] for key, (card, _) in ready.items()}},
        wanted.compare,
        card_first=ready,
    )
    mine = values[origin.id]
    matched = []
    for material in pool:
        got = substitutes.match(
            mine,
            values[material.id],
            compare=wanted.compare,
            core=wanted.core,
            properties=properties,
            same_grade=_same_grade(material, origin),
            same_category=material.category == origin.category,
        )
        if got is not None:
            matched.append((got, material))
    matched.sort(key=lambda one: (one[0].order, one[1].record_name))

    return SubstitutesOut(
        checked=len(pool),
        found=len(matched),
        unknown=sum(
            1 for one in pool if not set(wanted.core) & mine.keys() & values[one.id].keys()
        ),
        lacking=(
            []
            if any(key in mine for key in wanted.core)
            else [properties[key].label for key in wanted.core]
        ),
        items=[
            SubstituteOut(
                material_id=material.id,
                material_code=material.code,
                material_name=material.record_name,
                category=material.category,
                grade=material.grade,
                same_category=material.category == origin.category,
                same_grade=_same_grade(material, origin),
                basis=got.basis,
                card_code=ready[material.id][0].code,
                card_status=ready[material.id][0].status,
                format_label=ready[material.id][1],
                values=[
                    SubstituteValueOut(
                        key=one.key,
                        label=properties[one.key].label,
                        si_unit=properties[one.key].si_unit,
                        mine=one.mine.si,
                        theirs=one.theirs.si,
                        mine_source=one.mine.source,
                        theirs_source=one.theirs.source,
                        difference=one.difference,
                        close=one.close,
                    )
                    for one in got.compared
                ],
                unknown=[properties[key].label for key in got.unknown],
            )
            for got, material in matched[:SHOWN]
        ],
    )
