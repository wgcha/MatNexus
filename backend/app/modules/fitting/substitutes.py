"""대체 재료 — **쓸 카드가 없는 재료와 물성이 가깝고, 그 카드가 있는 재료.**

## 견주는 규칙

견줄 물성은 목적마다 `purposes.json` 이 정한다(`compare` · `core` · `properties.within`).

- 차이는 비율(`상대 / 이 재료`)로 보고, 위아래를 같게 친다(`|ln|`).
- `within` 안이면 「가깝다」, 그 두 배까지는 「다소 다르다」, **하나라도 그 밖이면 뺀다.**
- `core` 가운데 하나도 못 견주면 비슷하다고 말하지 않는다 — 강은 모두 탄성계수 · 밀도가 같아서,
  그 둘만 맞추면 연강과 초고장력강이 「같은 재료」 로 선다. **Grade 가 같은 재료만** 그때도
  남긴다.
- 분류가 다르면 탄성계수까지 견줘져야 한다 — 강도만 같은 알루미늄과 강이 섞이지 않게.

## 값은 어디서 오나

    measured   채택한 시험(상온 · 온도 미기재)의 평균. 보류한 시험과 사람이 넣은 E 는 뺀다
    declared   시료 · 재료에 적어 둔 값 — 선언 물성, 밀도 칸
    card       카드에 실린 값. 항복강도 칸이 없으면 소성 표의 첫 응력
    literature 이어 둔 문헌 재료의 대표값(추정 등급은 뺀다)

카드가 없는 쪽은 잰 값이 먼저고, 후보는 **카드 값이 먼저다** — 받게 될 파일의 값을 견줘야 한다.
"""

from __future__ import annotations

import math
import uuid
from collections import defaultdict
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.catalog.models import CatalogLink, CatalogValue
from app.modules.fitting.models import PropertyCard
from app.modules.fitting.purposes import PropertyDef
from app.modules.materials.models import Material, Sample, Specimen
from app.modules.processing.models import ProcessingResult
from app.modules.tests.models import TestRun
from app.shared import coverage, declared_catalog, holds, modulus_origin, representative
from matcore import cards, registry

Source = Literal["measured", "declared", "card", "literature"]

YIELD = "mechanical.yield_strength"
MODULUS = "mechanical.youngs_modulus"
DENSITY = "physical.density"

#: 후보에서 빼는 자리 — `within` 의 이 배수를 넘으면 비슷하지 않다.
LIMIT = 2.0

#: 상온으로 보는 폭 — 문헌 대표값(`representative`)과 같은 23 ± 5 °C.
_ROOM_K, _ROOM_BAND_K = 296.15, representative.ROOM_BAND_K


@dataclass(frozen=True)
class Value:
    si: float
    source: Source


@dataclass(frozen=True)
class Compared:
    key: str
    mine: Value
    theirs: Value
    difference: float
    """`상대 / 이 재료 - 1`."""
    close: bool


@dataclass(frozen=True)
class Match:
    basis: Literal["values", "grade"]
    """`grade` 는 핵심 물성을 못 견줬고 Grade 가 같아서 남은 것."""
    compared: tuple[Compared, ...]
    unknown: tuple[str, ...]
    """이 재료에는 있는데 상대에 값이 없어 못 견준 물성."""
    order: tuple[float, ...]


def _number(value: object) -> float | None:
    """견줄 수 있는 숫자 — 비율로 보므로 양수만."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    number = float(value)
    return number if math.isfinite(number) and number > 0 else None


def _at_room(kelvin: object) -> bool:
    """상온이거나 온도를 안 적었나."""
    number = _number(kelvin)
    return number is None or abs(number - _ROOM_K) <= _ROOM_BAND_K


def _measured(
    db: Session, ids: Collection[uuid.UUID], wanted: Collection[str]
) -> dict[uuid.UUID, dict[str, float]]:
    keys: dict[str, str] = {}
    for plugin in registry.list_plugins():
        if plugin.kind == "processing":
            for made in plugin.makes_values:
                if made.property_key in wanted:
                    keys.setdefault(made.key, str(made.property_key))
    found: dict[tuple[uuid.UUID, str], list[float]] = defaultdict(list)
    for material_id, run, result in db.execute(
        select(Sample.material_id, TestRun, ProcessingResult)
        .join(Specimen, Specimen.sample_id == Sample.id)
        .join(TestRun, TestRun.specimen_id == Specimen.id)
        .join(ProcessingResult, ProcessingResult.id == TestRun.adopted_result_id)
        .where(
            Sample.material_id.in_(ids),
            Sample.deleted_at.is_(None),
            Specimen.deleted_at.is_(None),
            TestRun.deleted_at.is_(None),
        )
    ):
        if holds.held(run) or not _at_room((run.conditions or {}).get("temperature")):
            continue
        typed_in = modulus_origin.of(result) != "measured"
        for scalar in result.scalars or []:
            key = str(scalar.get("key", ""))
            number = _number(scalar.get("value"))
            if key not in keys or number is None:
                continue
            if typed_in and key == modulus_origin.SCALAR:
                continue
            found[(material_id, keys[key])].append(number)
    out: dict[uuid.UUID, dict[str, float]] = defaultdict(dict)
    for (material_id, name), numbers in found.items():
        out[material_id][name] = sum(numbers) / len(numbers)
    return out


def _stated(
    row: Material | Sample, links: coverage.ItemLinks, wanted: Collection[str]
) -> dict[str, float]:
    """재료 · 시료 한 줄에 적어 둔 값 — 선언 물성과 밀도 칸."""
    out: dict[str, float] = {}
    for entry in row.declared_properties or []:
        key = links.key_of(str(entry.get("item") or ""), entry.get("scale"))
        if key is None or key not in wanted or key in out:
            continue
        for point in entry.get("points") or []:
            number = _number(point.get("value_si"))
            if number is not None and _at_room(point.get("temperature_k")):
                out[key] = number
                break
    density = _number(row.density_si)
    if density is not None and DENSITY in wanted:
        out.setdefault(DENSITY, density)
    return out


def _declared(
    db: Session, materials: Sequence[Material], wanted: Collection[str]
) -> dict[uuid.UUID, dict[str, float]]:
    """적어 둔 값. **시료가 먼저다** — 항복강도 · 인장강도는 밀시트 값이라 시료에 적는다.
    시료가 여럿이면 평균이다."""
    links = coverage.item_links(db)
    lots: dict[tuple[uuid.UUID, str], list[float]] = defaultdict(list)
    for sample in db.scalars(
        select(Sample).where(
            Sample.material_id.in_([one.id for one in materials]), Sample.deleted_at.is_(None)
        )
    ):
        for key, number in _stated(sample, links, wanted).items():
            lots[(sample.material_id, key)].append(number)
    out = {one.id: _stated(one, links, wanted) for one in materials}
    for (material_id, key), numbers in lots.items():
        out[material_id][key] = sum(numbers) / len(numbers)
    return out


def _on_cards(items: Sequence[PropertyCard], wanted: Collection[str]) -> dict[str, float]:
    """카드에 실린 값 — 앞 카드가 이긴다."""
    out: dict[str, float] = {}
    for card in items:
        for block_key, payload in (card.blocks or {}).items():
            try:
                spec = cards.block(block_key)
            except KeyError:
                continue
            values: dict[str, Any] = payload.get("values") or {}
            for slot in spec.produces:
                number = _number(values.get(slot.key))
                if slot.property_key not in wanted or number is None:
                    continue
                if _at_room(values.get(f"{slot.key}_temperature_k")):
                    out.setdefault(str(slot.property_key), number)
    if YIELD in wanted and YIELD not in out:
        for card in items:
            rows = ((card.blocks or {}).get("table") or {}).get("rows") or []
            first = _number(rows[0].get("true_stress")) if rows else None
            if first is not None:
                out[YIELD] = first
                break
    return out


def _literature(
    db: Session, ids: Collection[uuid.UUID], wanted: Collection[str]
) -> dict[uuid.UUID, dict[str, float]]:
    linked: dict[uuid.UUID, list[uuid.UUID]] = defaultdict(list)
    for material_id, catalog_id in db.execute(
        select(CatalogLink.material_id, CatalogLink.catalog_material_id).where(
            CatalogLink.material_id.in_(ids)
        )
    ):
        linked[catalog_id].append(material_id)
    values: dict[uuid.UUID, list[CatalogValue]] = defaultdict(list)
    for value in db.scalars(
        select(CatalogValue).where(
            CatalogValue.material_id.in_(linked),
            CatalogValue.property_key.in_(wanted),
            CatalogValue.value_num.is_not(None),
            CatalogValue.scatter_point.is_(False),
            CatalogValue.quality_tier < 4,
        )
    ):
        values[value.material_id].append(value)
    out: dict[uuid.UUID, dict[str, float]] = {}
    for catalog_id, members in values.items():
        marks = representative.annotate(members)
        mine: dict[str, float] = {}
        for value in members:
            mark = marks[value.id]
            # 하한 · 상한뿐인 물성은 견주지 않는다 — 그 재료의 값이 아니라 규격의 끝이다.
            if not mark.representative or mark.bound or representative.is_term(value):
                continue
            number = _number(declared_catalog.value_si(value))
            if number is not None and representative.off_room(value.conditions) is None:
                mine[value.property_key] = number
        for material_id in linked[catalog_id]:
            out[material_id] = mine
    return out


def values_of(
    db: Session,
    materials: Sequence[Material],
    on_cards: dict[uuid.UUID, list[PropertyCard]],
    wanted: Collection[str],
    *,
    card_first: Collection[uuid.UUID] = (),
) -> dict[uuid.UUID, dict[str, Value]]:
    """재료마다 견줄 값(SI)과 그 출처. `card_first` 인 재료는 카드 값이 앞선다."""
    ids = [one.id for one in materials]
    measured = _measured(db, ids, wanted)
    literature = _literature(db, ids, wanted)
    declared = _declared(db, materials, wanted)
    out: dict[uuid.UUID, dict[str, Value]] = {}
    for material in materials:
        found: list[tuple[Source, dict[str, float]]] = [
            ("measured", measured.get(material.id, {})),
            ("declared", declared[material.id]),
            ("literature", literature.get(material.id, {})),
        ]
        card = _on_cards(on_cards.get(material.id, []), wanted)
        found.insert(0 if material.id in card_first else 2, ("card", card))
        mine: dict[str, Value] = {}
        for source, numbers in found:
            for key, number in numbers.items():
                mine.setdefault(key, Value(number, source))
        out[material.id] = mine
    return out


def match(
    mine: dict[str, Value],
    theirs: dict[str, Value],
    *,
    compare: Sequence[str],
    core: Collection[str],
    properties: dict[str, PropertyDef],
    same_grade: bool,
    same_category: bool,
) -> Match | None:
    """후보 하나를 견준다. 비슷하다고 말할 수 없으면 `None`."""
    compared: list[Compared] = []
    unknown: list[str] = []
    distances: list[float] = []
    for key in compare:
        if key not in mine:
            continue
        if key not in theirs:
            unknown.append(key)
            continue
        ratio = theirs[key].si / mine[key].si
        distance = abs(math.log(ratio)) / math.log1p(properties[key].within)
        if distance > LIMIT:
            return None
        distances.append(distance)
        compared.append(Compared(key, mine[key], theirs[key], ratio - 1, distance <= 1))
    keys = {one.key for one in compared}
    by_value = bool(keys & set(core)) and (same_category or MODULUS in keys)
    if not by_value and not same_grade:
        return None
    far = sum(1 for one in compared if not one.close)
    # 못 견준 물성은 「가깝다」 의 끝에 걸린 것으로 친다 — 값이 적은 재료가 앞서지 않게.
    score = (sum(distances) + len(unknown)) / max(len(distances) + len(unknown), 1)
    return Match(
        basis="values" if by_value else "grade",
        compared=tuple(compared),
        unknown=tuple(unknown),
        order=(not by_value, far > 0 or not same_grade, far, score),
    )
