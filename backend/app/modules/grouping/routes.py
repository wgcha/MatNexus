"""묶음 — 여러 시험을 묶어 만든 것.

**만들기와 읽기만 있다.** 고치는 길이 없는 것이 실수가 아니다 — 처리 결과와
같이 불변이다. 방법을 바꿔 다시 묶으면 새 행이 생기고, 앞의 것은 그때의 방법과
구성원을 그대로 들고 남는다. 「왜 이 값이 이래」 에 답하려면 그 스냅샷이 있어야
한다.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import ColumnElement, func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.modules.accounts.models import User
from app.modules.fitting.models import PropertyCard
from app.modules.grouping import services
from app.modules.grouping.models import GroupResult
from app.modules.grouping.schemas import (
    GroupCreateRequest,
    GroupingParamOut,
    GroupingProducedOut,
    GroupingSpecOut,
    GroupNoteRequest,
    GroupResultOut,
    InverseCardOut,
    InverseFixedOut,
    InverseLayerOut,
    InverseRunOut,
    InverseRunPage,
    InverseRunRow,
)
from app.modules.materials.models import Material
from app.shared import audit, permissions, test_type_channels
from app.shared.access import AccessBook, EditAccessOut, access_of
from app.shared.auth import current_user
from app.shared.errors import Conflict, NotFound
from app.shared.pagination import clamp_limit
from matcore import groups, inverse, registry

router = APIRouter(prefix="/groups", tags=["grouping"])

#: **AI(MCP)가 묶음을 만든 일**(2026-11-15) — 묶음 결과는 카드의 근거다. MCP 에 묶음을 만드는
#: 도구(`create_group`)가 생겨, 화면 밖 길로 만든 묶음을 셀 자리가 필요해졌다. 화면에서 만든
#: 것은 전처럼 안 남는다(`audit.record_by_client`).
GROUP_RESULT_CREATED_BY_CLIENT = "group_result.created_by_client"


def _out(row: GroupResult, *, access: EditAccessOut | None = None) -> GroupResultOut:
    return GroupResultOut(
        id=row.id,
        material_id=row.material_id,
        plugin_id=row.plugin_id,
        plugin_version=row.plugin_version,
        options=row.options,
        members=row.members,
        used=row.used,
        values=row.values,
        detail=row.detail,
        warnings=row.warnings,
        note=row.note,
        created_at=row.created_at,
        access=access,
    )


def _produced(item: registry.Produced) -> GroupingProducedOut:
    return GroupingProducedOut(
        key=item.key, label=item.label, si_unit=item.si_unit, is_span=item.is_span
    )


@router.get("/kinds", response_model=list[GroupingSpecOut])
def list_kinds(
    applies_to: str | None = None,
    place: Literal["material", "inverse"] = "material",
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> list[GroupingSpecOut]:
    """고를 수 있는 묶음. **레지스트리가 정한다.**

    화면이 목록을 적어 두면 새 물성을 붙일 때 화면도 고쳐야 한다 — 그게 확장이
    아닌 상태다(D7).

    ## `applies_to` 는 **풀어서** 준다

    선언에 적힌 키(`dma_sweep`)가 아니라 **지금 이 DB 에서 그 방법을 쓸 수 있는
    시험 종류 전부**를 돌려준다. 부서가 만든 DMA 종류는 키가 다르지만 저장·손실
    탄성률을 그대로 재므로 조건을 만족한다 — 화면은 이 목록으로 후보를 거르므로,
    선언 그대로 주면 그 종류의 시험이 후보에서 조용히 사라진다.

    ## 역공학 절차는 `place=inverse` 로 묻는다

    재료 화면의 처리는 손계산 수준까지다(2026-12-31). 계산 모델을 맞춰 추정하는 절차는 복합
    물성 「역공학 실행」 에서만 돌리므로, 안 물으면 목록에 없다.
    """
    known = test_type_channels.channels_by_key(db)
    return [
        GroupingSpecOut(
            id=plugin.id,
            label=plugin.label,
            applies_to=sorted(
                key for key, channels in known.items() if registry.fits(plugin, key, channels)
            ),
            requires_channels=[list(one) for one in plugin.requires_channels],
            needs=services.member_needs(plugin.id),
            needs_by_type=dict(services.needs_by_type(plugin.id)),
            min_members=groups.min_members(plugin),
            makes_card=callable(plugin.meta.get("card")),
            version=plugin.version,
            verification=plugin.meta.get("verification"),
            params=[
                GroupingParamOut(
                    name=item.name,
                    label=item.label,
                    type=item.type,
                    default=item.default,
                    choices=list(item.choices),
                    choice_labels=dict(item.choice_labels),
                    choice_help=dict(item.choice_help),
                    help=item.help,
                    unit=item.unit,
                    required=item.required,
                )
                for item in plugin.params
            ],
            makes_values=[_produced(item) for item in plugin.makes_values],
        )
        for plugin in groups.groupings(
            applies_to, channels=test_type_channels.channels_of(db, applies_to)
        )
        if inverse.is_inverse(plugin) == (place == "inverse")
    ]


@router.post("", response_model=GroupResultOut, status_code=201)
def create_group(
    payload: GroupCreateRequest,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> GroupResultOut:
    """묶어서 행으로 남긴다. AI(MCP)가 만들었으면 감사에 남긴다."""
    row = services.create(
        db,
        user,
        plugin_id=payload.plugin_id,
        run_ids=payload.run_ids,
        options=payload.options,
        note=payload.note,
        results=payload.results,
    )
    audit.record_by_client(
        db,
        action=GROUP_RESULT_CREATED_BY_CLIENT,
        actor=user,
        target_table="group_results",
        target_id=row.id,
        target_label=f"{row.plugin_id} · {len(row.members)}건",
        workspace_id=row.workspace_id,
        changes={
            "plugin_id": row.plugin_id,
            "plugin_version": row.plugin_version,
            "test_run_ids": [str(one["test_run_id"]) for one in row.members],
            "options": dict(row.options or {}),
        },
    )
    db.commit()
    return _out(row, access=access_of(db, user, row))


def _editable(db: Session, user: User, group_id: uuid.UUID) -> GroupResult:
    """만든 사람 · 편집을 받은 부서 · 자료 관리자만 고치고 지운다(ADR 0035).

    전에는 만든 부서의 멤버였다 — 소속이 권한을 정해서, 부서를 옮긴 사람은 자기가
    만든 묶음을 못 고쳤고 옆 부서 사람은 이유를 모른 채 막혔다.
    """
    row = db.get(GroupResult, group_id)
    if row is None:
        raise NotFound("MNX-GROUPING-0011", "그 묶음을 찾을 수 없습니다.")
    permissions.require_edit(db, user, row, code="MNX-GROUPING-0013")
    return row


@router.patch("/{group_id}", response_model=GroupResultOut)
def update_note(
    group_id: uuid.UUID,
    payload: GroupNoteRequest,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> GroupResultOut:
    """메모만 고친다. **값은 안 바뀐다** — 묶음은 그때 계산의 스냅샷이다(2026-09-05)."""
    row = _editable(db, user, group_id)
    row.note = (payload.note or "").strip() or None
    db.commit()
    db.refresh(row)
    return _out(row, access=access_of(db, user, row))


@router.delete("/{group_id}", status_code=204)
def delete_group(
    group_id: uuid.UUID,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> None:
    """묶음을 지운다. **카드가 이 묶음에서 나왔으면 못 지운다** — 카드의 근거가 사라진다.

    카드는 근거를 스냅샷으로 들고 있지만(`source.group_result_id`), 「어느 묶음에서
    나왔나」 를 되짚는 길은 이 행뿐이다. 카드를 먼저 지우면 지울 수 있다.
    """
    row = _editable(db, user, group_id)

    cards = db.scalars(
        select(PropertyCard.label).where(
            PropertyCard.source["group_result_id"].as_string() == str(row.id)
        )
    ).all()
    if cards:
        raise Conflict(
            "MNX-GROUPING-0012",
            f"이 묶음으로 만든 카드가 {len(cards)}장 있어 지울 수 없습니다: "
            f"{', '.join(str(one) for one in cards[:5])}. 카드를 먼저 지우세요.",
        )
    audit.record(
        db,
        action=audit.GROUP_RESULT_DELETED,
        actor=user,
        target_table="group_results",
        target_id=row.id,
        target_label=f"{row.plugin_id} · {len(row.members)}건",
        workspace_id=row.workspace_id,
    )
    db.delete(row)
    db.commit()


def _inverse_row(
    row: GroupResult,
    *,
    material: str,
    author: str | None,
    made: Sequence[InverseCardOut],
) -> dict[str, Any]:
    """목록과 상세가 함께 쓰는 칸."""
    detail = row.detail or {}
    try:
        plugin = registry.get(row.plugin_id)
        label, said = plugin.label, plugin.meta.get("verification")
    except KeyError:  # 등록이 사라진 절차의 옛 실행
        label, said = row.plugin_id, None
    return {
        "id": row.id,
        "material_id": row.material_id,
        "material_name": material,
        "procedure": f"{row.plugin_id}@{row.plugin_version}",
        "label": label,
        "verification": said,
        "test_count": len(row.used),
        # 층에 재료가 따로 적혀 있지 않으면 시험한 재료 그대로다(한 층).
        "layers": [
            InverseLayerOut(material_id=row.material_id, material_name=material, **one)
            for one in detail.get("layers") or []
        ],
        "fixed": [InverseFixedOut(**one) for one in detail.get("fixed") or []],
        "values": row.values,
        "warning_count": len(row.warnings),
        "cards": list(made),
        "note": row.note,
        "created_by_name": author,
        "created_at": row.created_at,
    }


def _cards_of(db: Session, rows: Sequence[GroupResult]) -> dict[str, list[InverseCardOut]]:
    """실행마다 거기서 만든 카드. 한 번에 읽는다."""
    key = PropertyCard.source["group_result_id"].as_string()
    found: dict[str, list[InverseCardOut]] = {}
    for run_id, card_id, label in db.execute(
        select(key, PropertyCard.id, PropertyCard.label)
        .where(key.in_([str(row.id) for row in rows]))
        .order_by(PropertyCard.created_at)
    ):
        found.setdefault(run_id, []).append(InverseCardOut(id=card_id, label=label))
    return found


@router.get("/inverse", response_model=InverseRunPage)
def list_inverse(
    material_id: uuid.UUID | None = None,
    limit: int | None = Query(default=None, ge=1),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> InverseRunPage:
    """역공학 실행 목록 — **재료를 가로질러** 최근 것부터(ADR 0026 의 `InverseRun`)."""
    limit = clamp_limit(limit)
    seen = permissions.visible_materials(db, user).with_only_columns(Material.id)
    where: list[ColumnElement[bool]] = [
        GroupResult.plugin_id.in_(services.inverse_ids()),
        GroupResult.material_id.in_(seen),
    ]
    if material_id is not None:
        where.append(GroupResult.material_id == material_id)
    total = db.scalar(select(func.count()).select_from(GroupResult).where(*where)) or 0
    found = db.execute(
        select(GroupResult, Material.record_name, User.display_name)
        .join(Material, Material.id == GroupResult.material_id)
        .outerjoin(User, User.id == GroupResult.created_by_id)
        .where(*where)
        .order_by(GroupResult.created_at.desc(), GroupResult.id)
        .limit(limit)
        .offset(offset)
    ).all()
    made = _cards_of(db, [one[0] for one in found])
    return InverseRunPage(
        items=[
            InverseRunRow(
                **_inverse_row(
                    row, material=name, author=author, made=made.get(str(row.id), [])
                )
            )
            for row, name, author in found
        ],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/inverse/{group_id}", response_model=InverseRunOut)
def read_inverse(
    group_id: uuid.UUID,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> InverseRunOut:
    """역공학 실행 하나."""
    row = db.get(GroupResult, group_id)
    material = (
        db.scalar(
            permissions.visible_materials(db, user).where(Material.id == row.material_id)
        )
        if row is not None and row.plugin_id in services.inverse_ids()
        else None
    )
    if row is None or material is None:
        raise NotFound("MNX-GROUPING-0018", "그 역공학 실행을 찾을 수 없습니다.")
    author = db.get(User, row.created_by_id) if row.created_by_id else None
    plugin = registry.get(row.plugin_id)
    return InverseRunOut(
        **_inverse_row(
            row,
            material=material.record_name,
            author=author.display_name if author else None,
            made=_cards_of(db, [row]).get(str(row.id), []),
        ),
        plugin_id=row.plugin_id,
        options=row.options,
        members=row.members,
        makes_values=[_produced(one) for one in plugin.makes_values],
        makes_card=callable(plugin.meta.get("card")),
        detail=row.detail,
        warnings=row.warnings,
        access=access_of(db, user, row),
    )


@router.get("/materials/{material_id}", response_model=list[GroupResultOut])
def list_for_material(
    material_id: uuid.UUID,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> list[GroupResultOut]:
    """그 재료의 묶음. 최근 것부터. **역공학 실행은 빠진다** — 추정값이 재료의 물성 표에 잰
    값과 나란히 서면 안 된다(ADR 0026 D3). 그것은 `/groups/inverse` 가 준다."""
    # 재료를 볼 수 있는 사람만 그 묶음을 본다. **판정은 `shared` 하나뿐이다** —
    # 모듈마다 제 버전을 두면 「재료는 보이는데 그 묶음은 안 보인다」 가 난다.
    visible = db.scalar(
        permissions.visible_materials(db, user).where(Material.id == material_id)
    )
    if visible is None:
        raise NotFound("MNX-GROUPING-0003", "재료를 찾을 수 없습니다.")
    rows = [
        row
        for row in services.of_material(db, material_id)
        if row.plugin_id not in services.inverse_ids()
    ]
    book = AccessBook(db, user).prime(rows)
    return [_out(row, access=book.of(row)) for row in rows]
