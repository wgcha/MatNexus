"""시험데이터 고르기 — **재료의 채택된 시험을 원천 · 묶음으로 나눠 본다.**

    원천    시험 종류(인장 · 압축 · 굽힘 …). 원천마다 카드를 만드는 길이 다르다
    갈래    방향 + 시험 온도. 이것이 다른 시험은 한 카드에 섞지 않는다(통계 묶음과 같다)
    묶음    갈래 안에서 시험일 + 시험 속도가 같은 것. 기본으로 고르는 단위다

## 길 셋

    table          진응력 - 소성변형률 곡선 → 소성 표
    hyperelastic   고무 계열의 공칭 곡선 → 초탄성 식(오차가 가장 작은 것)
    group          묶음 플러그인이 카드 블록을 낸다(폼 압축 · 굽힘 등가 E) — 평균만

길은 시험 종류의 이름이 아니라 **채택 결과에 있는 열**로 정한다. 부서가 만든 전단 시험도 처리가
상당 진응력 · 소성변형률을 내면 table 로 간다.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any, Literal

from app.modules.fitting import purposes
from app.modules.materials.models import ORIENTATIONS, Material
from app.modules.statistics import services as statistics_services
from app.modules.tests.models import TestRun
from matcore import export, fitting, registry, units
from matcore.processing.tensile import PLASTIC_STRAIN, TRUE_STRESS

Group = statistics_services.Group
Member = statistics_services.Member
Route = Literal["table", "hyperelastic", "group"]

#: 묶음을 가르는 속도 조건 — 앞의 것부터 있는 것 하나. 느린 시험과 빠른 시험을 안 섞는다.
SPEEDS = ("strain_rate", "speed_plastic", "test_speed", "crosshead_speed")

#: 길마다 카드에 담기는 블록. 묶음은 플러그인이 정하므로 여기 없다.
_BLOCKS = {"table": {"elastic", "table"}, "hyperelastic": {"elastic", "hyperelastic"}}


@dataclass(frozen=True)
class Method:
    route: Route
    columns: tuple[str, ...] = ()
    """구성원의 채택 결과에 있어야 하는 열."""
    scalars: tuple[str, ...] = ()
    families: tuple[str, ...] = ()
    """`hyperelastic` 이면 견줄 식."""
    plugin: str = ""

    def takes(self, member: Member) -> bool:
        have = {str(one.get("key")) for one in member.result.scalars or []}
        return set(self.columns) <= set(member.result.columns or []) and (
            set(self.scalars) <= have
        )


@dataclass(frozen=True)
class Bundle:
    """기본으로 고르는 단위 — 시험일 · 속도가 같은 시험들."""

    day: date
    dated: bool
    """시험일이 적혀 있나. 아니면 등록일이다."""
    speed: tuple[str, float] | None
    members: list[Member]


@dataclass(frozen=True)
class Branch:
    group: Group
    bundles: list[Bundle]
    """최근 것 먼저."""


@dataclass(frozen=True)
class Source:
    key: str
    label: str
    method: Method | None
    reason: str | None
    """`method` 가 없는 까닭."""
    branches: list[Branch]
    left_out: int
    """채택된 결과가 없거나 필요한 열이 없어 못 쓰는 시험 수."""


def day_of(run: TestRun) -> date:
    return (run.tested_at or run.created_at).astimezone().date()


def speed_of(run: TestRun) -> tuple[str, float] | None:
    for key in SPEEDS:
        value = (run.conditions or {}).get(key)
        if isinstance(value, int | float) and not isinstance(value, bool):
            return key, float(f"{value:.2g}")
    return None


def speed_text(speed: tuple[str, float] | None) -> str | None:
    if speed is None:
        return None
    key, value = speed
    if key == "strain_rate":
        return f"{value:g} 1/s"
    return f"{units.from_si(value, 'mm/min'):.3g} mm/min"


def _first(material: Material) -> list[str]:
    return purposes.load_first_blocks().get((material.family or "").casefold(), [])


def method_of(
    material: Material, test_type_key: str, members: Sequence[Member]
) -> Method | None:
    """이 재료의 이 시험으로 카드를 만드는 길. 없으면 `None`."""
    first = _first(material)
    rule = purposes.load_test_data().groups.get(test_type_key)
    if rule and rule.families and material.family not in rule.families:
        rule = None
    grouped: Method | None = None
    if rule is not None:
        needs = registry.get(rule.plugin).meta.get("members") or {}
        grouped = Method(
            "group",
            columns=tuple(str(one) for one in needs.get("columns") or ()),
            scalars=tuple(str(one) for one in needs.get("values") or ()),
            plugin=rule.plugin,
        )
    found: list[Method] = []
    if grouped is not None and "foam_curve" in first:
        found.append(grouped)
    if "hyperelastic" in first:
        # 같은 축을 읽는 식끼리 견준다 — 인장 곡선과 압축 곡선은 축이 다르다.
        axes: dict[tuple[str, str], list[str]] = defaultdict(list)
        for one in fitting.families_for(None):
            if one.block == "hyperelastic":
                axes[(one.x_column, one.y_column)].append(one.key)
        found += [
            Method("hyperelastic", columns=axis, families=tuple(keys))
            for axis, keys in axes.items()
        ]
    else:
        found.append(Method("table", columns=(PLASTIC_STRAIN, TRUE_STRESS)))
        if grouped is not None:
            found.append(grouped)
    return next((one for one in found if any(one.takes(m) for m in members)), None)


def bundles_of(members: Sequence[Member]) -> list[Bundle]:
    made: dict[tuple[date, tuple[str, float] | None], list[Member]] = defaultdict(list)
    for one in members:
        made[(day_of(one.run), speed_of(one.run))].append(one)
    found = [
        Bundle(day, all(one.run.tested_at for one in items), speed, items)
        for (day, speed), items in made.items()
    ]
    # 같은 날이면 느린 것 먼저 — 기본 카드는 준정적 곡선이다.
    found.sort(key=lambda one: one.speed[1] if one.speed else 0.0)
    found.sort(key=lambda one: one.day, reverse=True)
    return found


def sources_of(material: Material, groups: Sequence[Group]) -> list[Source]:
    """시험이 있는 원천 전부 — 못 만드는 것도 까닭과 함께. 시험 종류의 정렬 차례."""
    by_type: dict[uuid.UUID, list[Group]] = defaultdict(list)
    for one in groups:
        by_type[one.test_type.id].append(one)
    out: list[Source] = []
    for items in by_type.values():
        kind = items[0].test_type
        members = [member for one in items for member in one.members]
        method = method_of(material, kind.key, members) if members else None
        skipped = sum(one.skipped_unadopted for one in items)
        branches: list[Branch] = []
        for one in items if method else []:
            assert method is not None
            usable = [member for member in one.members if method.takes(member)]
            skipped += len(one.members) - len(usable)
            if usable:
                branches.append(Branch(one, bundles_of(usable)))
        reason = None
        if method is None:
            reason = (
                "채택한 처리 결과에 카드로 만들 곡선(진응력 - 소성변형률 등)이 없습니다."
                if members
                else "처리해서 채택한 결과가 없습니다."
            )
        out.append(Source(kind.key, kind.label, method, reason, branches, skipped))
    order = {
        one.test_type.key: (one.test_type.sort_order, one.test_type.key) for one in groups
    }
    out.sort(key=lambda one: order[one.key])
    return out


def is_room(temperature_k: float | None) -> bool:
    """상온인가. 미기재는 상온으로 친다 — 온도를 안 적은 시험이 대부분 그것이다."""
    if temperature_k is None:
        return True
    low, high = purposes.load_test_data().room_c
    return low <= units.from_si(temperature_k, "degC") <= high


def default_of(source: Source) -> tuple[Branch, Bundle] | None:
    """그 원천에서 기본으로 고를 묶음 — **상온에서 가장 최근 시험일**, 같은 날이면 MD 먼저.

    상온이 없으면 기본이 없다. 80 °C 시험이 가장 새것이라고 그것을 기본 카드로 내면 받는
    사람은 고온 물성인 줄 모른다.
    """
    found = [
        (one, one.bundles[0]) for one in source.branches if is_room(one.group.temperature_k)
    ]
    if not found:
        return None
    rank = {key: at for at, key in enumerate(ORIENTATIONS)}
    return min(
        found,
        key=lambda one: (
            -one[1].day.toordinal(),
            rank.get(one[0].group.orientation, len(rank)),
            -len(one[1].members),
        ),
    )


def default_source(sources: Sequence[Source]) -> Source | None:
    """기본 원천 — 인장이 있으면 인장, 없으면 만들 수 있는 첫 원천."""
    able = [one for one in sources if one.method and default_of(one)]
    return next((one for one in able if one.key == "tensile"), able[0] if able else None)


def fits_purpose(
    method: Method, purpose: purposes.PurposeDef, renderers: dict[str, export.Renderer]
) -> bool:
    """이 길로 만든 카드가 그 목적의 **맞는**(`full`) 형식을 채우나."""
    gives = _BLOCKS.get(method.route, set())
    return any(
        {need.block for need in renderers[key].needs if not need.optional} <= gives
        for solver in purpose.solvers
        for key in solver.full
        if key in renderers
    )


def stat_label(stat: str) -> str:
    k = purposes.load_test_data().band_k
    return {
        "mean": "평균",
        "lower": f"하위(평균 - {k:g}σ)",
        "upper": f"상위(평균 + {k:g}σ)",
    }[stat]


def days_text(runs: Sequence[TestRun]) -> str:
    days = sorted({day_of(one) for one in runs})
    return str(days[0]) if len(days) == 1 else f"{days[0]} ~ {days[-1]}"


def temperature_text(kelvin: float | None) -> str:
    return statistics_services.temperature_text(kelvin)


def as_dict(
    group: Group, runs: Sequence[TestRun], result_ids: Sequence[str], stat: str
) -> dict[str, Any]:
    """카드 근거에 남는 선택(`source.selection`). 같은 선택인지도 이것으로 가른다."""
    return {
        "test_type": group.test_type.key,
        "orientation": group.orientation,
        "temperature_k": group.temperature_k,
        "stat": stat,
        "stat_label": stat_label(stat),
        "days": days_text(runs),
        "result_ids": sorted(result_ids),
    }
