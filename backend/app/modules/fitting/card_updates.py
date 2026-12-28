"""모델에 이미 넣은 카드가 지금도 맞나 — CAE 플러그인이 부른다(ADR 0101). **읽기만 한다.**

    POST /fitting/card-updates    카드 번호 · 형식들 → 최신인가, 아니면 무엇이 바뀌었나

카드의 값은 불변이라 「개정」 은 새 카드가 생기는 일이다. 그래서 견주는 상대는 **지금
플러그인에서 그 재료를 다시 찾으면 나올 카드**다 — 차례를 `purpose_routes` 와 같게 둔다(확정
먼저, 최근 먼저). 다르면 「새 카드가 있다」 고 해 놓고 다시 등록하면 같은 카드가 들어간다.

사람에게 보일 글까지 여기서 만든다. 플러그인이 셋이고 해석 PC 에 깔려 있어, 저마다 만들면
말이 갈리고 고칠 때마다 다시 깔아야 한다.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from dataclasses import replace
from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.modules.accounts.models import User
from app.modules.fitting import renderers
from app.modules.fitting.models import PropertyCard
from app.modules.fitting.routes import _deck, _table_problem, _unit_system, auto_pickable
from app.modules.materials.models import Material
from app.shared import permissions, unit_systems
from app.shared.auth import current_user
from app.shared.unit_systems import DEFAULT as DEFAULT_UNITS
from matcore import cards, export
from matcore.export.systems import UnitSystem

router = APIRouter(prefix="/fitting", tags=["fitting"])

#: 한 번에 묻는 재료 수 — `purpose_routes.MATERIALS_MAX` 와 같다.
ITEMS_MAX = 200
#: 바뀐 값을 몇 줄까지 적나. 창 하나에 여러 재료가 함께 뜬다.
CHANGES_MAX = 8

State = Literal["current", "same", "newer", "stopped", "unknown"]


class UsedCardIn(BaseModel):
    card_code: str = Field(max_length=20)
    format: str = Field(max_length=80)


class CardUpdatesIn(BaseModel):
    items: list[UsedCardIn] = Field(min_length=1, max_length=ITEMS_MAX)
    units: str = Field(default=DEFAULT_UNITS, description="바뀐 값을 적을 단위계.")


class CardUpdateOut(BaseModel):
    card_code: str
    format: str
    state: State
    """`current` 최신 · `same` 새 카드가 있으나 이 형식의 내용은 같음 · `newer` 내용이 다른 새
    카드 · `stopped` 사용 중지됨 · `unknown` 견줄 수 없음."""
    alert: bool
    """사람이 볼 일인가 — `newer` · `stopped` · `unknown`."""
    material_name: str | None
    latest_code: str | None
    message: str
    changes: list[str]
    """바뀐 값 — 「탄성계수 205000 → 210000 MPa」."""


def _body(target: export.Renderer, card: PropertyCard, system: UnitSystem) -> list[str] | None:
    """덱에서 주석을 뺀 줄들 — 솔버가 읽는 것. 못 내면 `None`. 이름과 번호는 늘 같게 둔다."""
    try:
        deck = replace(_deck(card, name="CARD"), solver_id=1)
        text = export.render(target, deck, system).text
    except export.ExportError:
        return None
    if target.key.startswith("ansys"):
        text = "\n".join(line.split("!")[0].rstrip() for line in text.splitlines())
    return [
        line
        for line in text.splitlines()
        if line.strip() and not line.startswith(("$", "**", "#", "//"))
    ]


def _differ(left: Any, right: Any) -> bool:
    if not isinstance(left, int | float) or not isinstance(right, int | float):
        return bool(left != right)
    return abs(left - right) > 1e-9 * max(abs(left), abs(right))


def _arrow(
    label: str, before: Any, after: Any, si_unit: str, system: UnitSystem
) -> str | None:
    """「탄성계수 205000 → 210000 MPa」. 숫자가 아니거나 같으면 `None`."""

    def shown(value: Any) -> str:
        if not isinstance(value, int | float) or isinstance(value, bool):
            return "없음"
        return f"{unit_systems.convert(system, float(value), si_unit).value:.6g}"

    left, right = shown(before), shown(after)
    if left == right:
        return None
    unit = unit_systems.convert(system, 0.0, si_unit).unit
    return f"{label} {left} → {right}" + ("" if unit in ("", "1") else f" {unit}")


def _changes(
    target: export.Renderer, old: PropertyCard, new: PropertyCard, system: UnitSystem
) -> list[str]:
    """그 형식이 읽는 블록에서 바뀐 것."""
    before, after = _deck(old, name="CARD"), _deck(new, name="CARD")
    system = export.effective_system(target, system)
    out: list[str] = []
    for key in dict.fromkeys([*(need.block for need in target.needs), *target.reads]):
        try:
            spec = cards.block(key)
        except KeyError:
            continue
        if before.has(key) != after.has(key):
            out.append(f"{spec.label}: {'추가됨' if after.has(key) else '없어짐'}")
            continue
        left, right = before.values(key), after.values(key)
        for slot in spec.produces:
            if _differ(left.get(slot.key), right.get(slot.key)):
                line = _arrow(
                    slot.label, left.get(slot.key), right.get(slot.key), slot.si_unit, system
                )
                if line:
                    out.append(line)
        rows, others = before.rows(key), after.rows(key)
        if len(rows) == len(others) and not any(
            _differ(a.get(name), b.get(name))
            for a, b in zip(rows, others, strict=True)
            for name in {*a, *b}
        ):
            continue
        count = f" ({len(rows)}줄 → {len(others)}줄)" if len(rows) != len(others) else ""
        ends: list[str] = []
        if spec.curve and rows and others:
            # 곡선은 첫 점(항복)과 끝 점을 적는다 — 표 전체를 줄로 적으면 아무도 안 읽는다.
            name = spec.curve[1]
            unit = next((one.si_unit for one in spec.rows if one.key == name), "1")
            for label, at in (("첫 점", 0), ("끝 점", -1)):
                line = _arrow(label, rows[at].get(name), others[at].get(name), unit, system)
                if line:
                    ends.append(line)
        out.append(f"{spec.label} 바뀜{count}" + (f": {', '.join(ends)}" if ends else ""))
    if len(out) > CHANGES_MAX:
        out = [*out[:CHANGES_MAX], f"외 {len(out) - CHANGES_MAX}건"]
    return out or ["솔버에 들어가는 내용이 다릅니다."]


def _exports(card: PropertyCard, target: export.Renderer) -> bool:
    """그 형식으로 나오는 카드인가 — `purpose_routes` 와 같은 판정."""
    deck = _deck(card, name="CARD")
    if export.missing_for(deck, target):
        return False
    needs_table = any(need.block == "table" and not need.optional for need in target.needs)
    return not (needs_table and _table_problem(deck))


def _named(card: PropertyCard) -> str:
    return f"{card.code} {card.label}" + ("" if card.status == "published" else " · 초안")


def _judge(
    card: PropertyCard,
    siblings: list[PropertyCard],
    target: export.Renderer | None,
    system: UnitSystem,
) -> tuple[State, PropertyCard | None, str, list[str]]:
    picked = (card.source or {}).get("selection")
    if picked and card.status == "draft":
        # 사람이 시험과 통계 값을 골랐다 — 확정 카드가 있다고 「바꾸라」 고 하지 않는다.
        told = f"시험데이터를 골라 만든 카드입니다({picked.get('stat_label')}). "
        return "current", card, told + "다른 카드와 견주지 않습니다.", []
    stopped = card.status == "deprecated"
    lead = "사용 중지된 카드입니다. " if stopped else ""
    if target is None:
        state: State = "stopped" if stopped else "unknown"
        why = "이 형식은 지금 내보내지 않아 새 카드와 견주지 못했습니다."
        return state, None, lead + why, []
    # **방향이 같은 카드하고만 견준다.** MD 카드를 넣은 모델에 새 TD 카드는 개정이 아니다.
    latest = next(
        (
            one
            for one in siblings
            if one.orientation == card.orientation
            and (one.id == card.id or _exports(one, target))
        ),
        None,
    )
    if latest is None:
        return "stopped", None, lead + "대신할 카드를 찾지 못했습니다.", []
    if latest.id == card.id:
        draft = card.status != "published"
        note = " 아직 확정되지 않은 초안입니다." if draft else ""
        return "current", latest, "최신 카드입니다." + note, []
    told = f"{lead}새 카드가 있습니다: {_named(latest)}."
    body = _body(target, card, system)
    if body is not None and body == _body(target, latest, system):
        same = " 솔버에 들어가는 값은 같습니다."
        return ("stopped" if stopped else "same"), latest, told + same, []
    return (
        "stopped" if stopped else "newer",
        latest,
        told,
        _changes(target, card, latest, system),
    )


@router.post("/card-updates", response_model=list[CardUpdateOut])
def card_updates(
    payload: CardUpdatesIn,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> list[CardUpdateOut]:
    """모델에 넣은 카드마다 최신인지. 보낸 차례대로 준다.

    POST 인 까닭은 목록을 몸에 싣기 때문이다 — 아무것도 저장하지 않는다. 모르는 번호가 섞여도
    거절하지 않는다: 하나 때문에 나머지 재료의 답을 못 받으면 안 된다.
    """
    cards.load_builtin()
    system = _unit_system(db, payload.units)
    found = {
        card.code: (card, material)
        for card, material in db.execute(
            select(PropertyCard, Material)
            .join(Material, Material.id == PropertyCard.material_id)
            .where(PropertyCard.code.in_({one.card_code for one in payload.items}))
            .where(Material.id.in_(permissions.visible_material_ids(db, user)))
        ).tuples()
    }
    siblings: dict[uuid.UUID, list[PropertyCard]] = defaultdict(list)
    rows = db.scalars(
        select(PropertyCard)
        .where(PropertyCard.material_id.in_({card.material_id for card, _ in found.values()}))
        .where(PropertyCard.status != "deprecated")
        .where(auto_pickable())
        .order_by(PropertyCard.updated_at.desc())
    )
    for card in sorted(rows, key=lambda one: one.status != "published"):
        siblings[card.material_id].append(card)
    targets = {one.key: one for one in renderers.all_renderers(db)}

    out: list[CardUpdateOut] = []
    for asked in payload.items:
        used = found.get(asked.card_code)
        latest: PropertyCard | None = None
        state: State = "unknown"
        message = "MatNexus 에서 이 카드를 찾지 못했습니다. 지워졌을 수 있습니다."
        changes: list[str] = []
        if used is not None:
            card = used[0]
            state, latest, message, changes = _judge(
                card, siblings[card.material_id], targets.get(asked.format), system
            )
        out.append(
            CardUpdateOut(
                card_code=asked.card_code,
                format=asked.format,
                state=state,
                alert=state in ("newer", "stopped", "unknown"),
                material_name=used[1].record_name if used else None,
                latest_code=latest.code if latest else None,
                message=message,
                changes=changes,
            )
        )
    return out
