"""시험데이터 고르기 — **재료의 시험을 원천 · 묶음으로 나눠 본다.**

    원천    시험 종류(인장 · 압축 · 굽힘 …). 원천마다 카드를 만드는 길이 다르다
    갈래    방향 + 시험 온도. 이것이 다른 시험은 한 카드에 섞지 않는다(통계 묶음과 같다)
    묶음    갈래 안에서 시험일 + 시험 속도가 같은 것. 기본으로 고르는 단위다. 피로는 응력비만
            본다 — S-N 한 벌은 여러 날에 걸쳐 시험하고, 응력비가 다르면 다른 곡선이다

## 길 셋

    table          진응력 - 소성변형률 곡선 → 소성 표
    hyperelastic   고무 계열의 공칭 곡선 → 초탄성 식(오차가 가장 작은 것)
    group          묶음 플러그인이 카드 블록을 낸다(폼 압축 · 굽힘 등가 E) — 평균만
                   표로 적은 시험(피로)은 처리 · 채택 없이 적은 값이 그대로 구성원이다

길은 시험 종류의 이름이 아니라 **채택 결과에 있는 열**로 정한다. 부서가 만든 전단 시험도 처리가
상당 진응력 · 소성변형률을 내면 table 로 간다.

**채택한 결과가 없는 시험**은 기본 처리가 낼 열로 대어 보고 같은 목록에 세운다(ADR 0105).
비선형 카드는 인장만 그렇게 하고, 굽힘은 선형으로 충분한 목적에서만 한다. 기본 선택은 채택한
시험이 먼저다.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.fitting import purposes
from app.modules.materials.models import ORIENTATIONS, Material
from app.modules.processing import default_run
from app.modules.processing.models import ProcessingResult
from app.modules.statistics import services as statistics_services
from app.modules.tests.models import Curve, TestRun, TestSummary
from matcore import export, fitting, registry, units
from matcore.processing.tensile import PLASTIC_STRAIN, TRUE_STRESS

Group = statistics_services.Group
Route = Literal["table", "hyperelastic", "group"]

#: 묶음을 가르는 속도 조건 — 앞의 것부터 있는 것 하나. 느린 시험과 빠른 시험을 안 섞는다.
SPEEDS = ("strain_rate", "speed_plastic", "test_speed", "crosshead_speed")

#: 표로 적은 피로 시험을 가르는 조건 — S-N 곡선은 응력비 하나의 것이다.
STRESS_RATIO = "stress_ratio"

#: 길마다 카드에 담기는 블록. 묶음은 플러그인이 정하므로 여기 없다.
_BLOCKS = {"table": {"elastic", "table"}, "hyperelastic": {"elastic", "hyperelastic"}}


@dataclass(frozen=True)
class Candidate:
    """카드의 재료가 될 시험 하나와, 그 결과가 가진 열 · 값."""

    run: TestRun
    columns: frozenset[str]
    scalars: frozenset[str]
    adopted: ProcessingResult | None
    """채택한 결과. `None` 은 채택 전 — 열 · 값은 기본 처리가 낼 것이다."""
    tabled: bool = False
    """표로 적은 값으로 쓴다 — 처리할 곡선이 없어 채택도 없다. 값은 조건 · 요약값이다."""

    @property
    def settled(self) -> bool:
        """담당자의 채택을 기다릴 것이 없나."""
        return self.adopted is not None or self.tabled


def candidate(run: TestRun, result: ProcessingResult) -> Candidate:
    return Candidate(
        run,
        frozenset(result.columns or []),
        frozenset(str(one.get("key")) for one in result.scalars or []),
        result,
    )


def computed(one: default_run.Attempt) -> Candidate:
    """기본 처리가 **실제로 낸** 열 · 값 — 돌리기 전에 대어 본 것(`planned`)과 다를 수 있다."""
    assert one.done is not None
    result = one.done[0]
    return Candidate(
        one.run,
        frozenset(result.frame.columns),
        frozenset(scalar.key for scalar in result.scalars),
        None,
    )


@dataclass(frozen=True)
class Method:
    route: Route
    columns: tuple[str, ...] = ()
    """구성원의 결과에 있어야 하는 열."""
    scalars: tuple[str, ...] = ()
    families: tuple[str, ...] = ()
    """`hyperelastic` 이면 견줄 식."""
    plugin: str = ""
    linear_only: bool = False
    """탄성계수만 나온다 — 소성이 없다."""

    def takes(self, one: Candidate) -> bool:
        return one.columns.issuperset(self.columns) and one.scalars.issuperset(self.scalars)


@dataclass(frozen=True)
class Bundle:
    """기본으로 고르는 단위 — 시험일 · 속도가 같은 시험들."""

    day: date
    dated: bool
    """시험일이 적혀 있나. 아니면 등록일이다."""
    speed: tuple[str, float] | None
    members: list[Candidate]

    @property
    def adopted(self) -> list[Candidate]:
        return [one for one in self.members if one.settled]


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
    """필요한 열이 없거나(기본 처리로도 안 나오거나) 보류 중이라 못 쓰는 시험 수."""


def day_of(run: TestRun) -> date:
    return (run.tested_at or run.created_at).astimezone().date()


def speed_of(run: TestRun, keys: Sequence[str] = SPEEDS) -> tuple[str, float] | None:
    for key in keys:
        value = (run.conditions or {}).get(key)
        if isinstance(value, int | float) and not isinstance(value, bool):
            return key, float(f"{value:.2g}")
    return None


def speed_text(speed: tuple[str, float] | None) -> str | None:
    if speed is None:
        return None
    key, value = speed
    if key == STRESS_RATIO:
        return f"R = {value:g}"
    if key == "strain_rate":
        return f"{value:g} 1/s"
    return f"{units.from_si(value, 'mm/min'):.3g} mm/min"


def _first(material: Material) -> list[str]:
    return purposes.load_first_blocks().get((material.family or "").casefold(), [])


def method_of(
    material: Material, test_type_key: str, members: Sequence[Candidate]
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
            linear_only=rule.linear_only,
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


def bundles_of(members: Sequence[Candidate]) -> list[Bundle]:
    made: dict[tuple[date, tuple[str, float] | None], list[Candidate]] = defaultdict(list)
    tabled = [one for one in members if one.tabled]
    last = max((day_of(one.run) for one in tabled), default=None)
    for one in members:
        if one.tabled:
            assert last is not None
            made[(last, speed_of(one.run, (STRESS_RATIO,)))].append(one)
        else:
            made[(day_of(one.run), speed_of(one.run))].append(one)
    found = [
        Bundle(day, all(one.run.tested_at for one in items), speed, items)
        for (day, speed), items in made.items()
    ]
    # 같은 날이면 느린 것 먼저 — 기본 카드는 준정적 곡선이다.
    found.sort(key=lambda one: one.speed[1] if one.speed else 0.0)
    found.sort(key=lambda one: one.day, reverse=True)
    return found


def _pending(db: Session, groups: Sequence[Group]) -> dict[uuid.UUID, Candidate]:
    """채택 전 시험 가운데 기본 처리를 돌려 볼 수 있는 것 — 곡선과 기본 순서가 있어야 한다."""
    runs = {run.id: (run, one.test_type.key) for one in groups for run in one.pending}
    if not runs:
        return {}
    curved = db.scalars(
        select(Curve.test_run_id).where(Curve.test_run_id.in_(runs)).distinct()
    )
    out: dict[uuid.UUID, Candidate] = {}
    for run_id in curved:
        run, kind = runs[run_id]
        plan = default_run.planned(kind)
        if plan is not None:
            out[run_id] = Candidate(run, plan[0], plan[1], None)
    return out


def _tabled(db: Session, groups: Sequence[Group], needs: Sequence[str]) -> list[Candidate]:
    """표로 적은 시험들 — 처리할 곡선이 없으므로 적은 숫자(요약값 · 조건)가 곧 재료다."""
    runs = [run for one in groups for run in [*(m.run for m in one.members), *one.pending]]
    written: dict[uuid.UUID, set[str]] = defaultdict(set)
    for run_id, key in db.execute(
        select(TestSummary.test_run_id, TestSummary.key)
        .where(TestSummary.test_run_id.in_([run.id for run in runs]))
        .where(TestSummary.key.in_(needs))
        .where(TestSummary.value_num.is_not(None))
    ):
        written[run_id].add(key)
    for run in runs:
        written[run.id].update(
            key for key in needs if isinstance((run.conditions or {}).get(key), int | float)
        )
    return [
        Candidate(run, frozenset(), frozenset(written[run.id]), None, tabled=True)
        for run in runs
    ]


def _other_family(material: Material, kind: str) -> str | None:
    """이 시험을 카드로 만드는 재료 계열이 정해져 있고 이 재료가 그것이 아니면 그 까닭.

    폼을 Polymer 로 등록한 압축 시험이 「진응력 곡선이 없습니다」 로만 보여, 재료 계열이
    문제인 줄 알 수 없었다(2026-12-28).
    """
    rule = purposes.load_test_data().groups.get(kind)
    if rule is None or not rule.families or material.family in rule.families:
        return None
    curved = [
        family.capitalize()
        for family, blocks in purposes.load_first_blocks().items()
        if "hyperelastic" in blocks
    ]
    able = list(dict.fromkeys([*rule.families, *curved]))
    if (material.family or "").capitalize() in able:
        return None
    return (
        f"이 시험은 재료 계열이 {' · '.join(able)} 일 때만 자동으로 카드가 됩니다"
        f"(이 재료는 {material.family or '계열 없음'})."
    )


def _reason(
    material: Material, kind: str, groups: Sequence[Group], pending: Sequence[Candidate]
) -> str:
    """이 원천으로 카드를 못 만드는 까닭."""
    if any(one.members for one in groups):
        other = _other_family(material, kind)
        if other:
            return other
    if any(one.members for one in groups):
        return "채택한 처리 결과에 카드로 만들 곡선(진응력 - 소성변형률 등)이 없습니다."
    if pending:
        return "기본 처리로는 카드로 만들 곡선(진응력 - 소성변형률 등)이 나오지 않습니다."
    if not any(one.pending for one in groups):
        return "시험이 모두 물성 사용 보류 중입니다."
    if default_run.planned(kind) is None:
        return "처리해서 채택한 결과가 없고, 이 시험 종류는 기본 처리 방법이 없습니다."
    return "읽은 곡선이 없어 처리할 수 없습니다."


def _held_back(kind: str, method: Method | None, purpose: purposes.PurposeDef) -> str | None:
    """채택 전 시험을 기본 처리로 카드에 쓰지 않는 까닭. 써도 되면 `None`.

    비선형은 처리가 확실한 인장만 자동으로 만든다. 굽힘 · 압축의 비선형은 역해석이 있어야 해서
    담당자에게 보낸다(2026-12-28 사용자 결정).
    """
    if method is None or kind in purposes.load_test_data().nonlinear_drafts:
        return None
    if not method.linear_only:
        return (
            "채택한 결과가 없습니다. 이 시험의 비선형 카드는 자동으로 만들지 않습니다 — "
            "담당자가 처리해야 합니다."
        )
    if purpose.plastic:
        return (
            "채택한 결과가 없고, 기본 처리로는 탄성계수만 나옵니다. 이 목적에는 소성이 "
            "필요합니다."
        )
    return None


def sources_of(
    db: Session, material: Material, groups: Sequence[Group], purpose: purposes.PurposeDef
) -> list[Source]:
    """시험이 있는 원천 전부 — 못 만드는 것도 까닭과 함께. 시험 종류의 정렬 차례."""
    by_type: dict[uuid.UUID, list[Group]] = defaultdict(list)
    for one in groups:
        # 목적이 시험을 정해 두었으면 그것만 — 인장 카드는 피로 해석에 못 쓴다.
        if not purpose.tests or one.test_type.key in purpose.tests:
            by_type[one.test_type.id].append(one)
    waiting = _pending(db, groups)
    out: list[Source] = []
    for items in by_type.values():
        kind = items[0].test_type
        adopted = [candidate(m.run, m.result) for one in items for m in one.members]
        pending = [
            waiting[run.id] for one in items for run in one.pending if run.id in waiting
        ]
        # **길은 채택한 결과가 정한다.** 그것으로 안 될 때만 기본 처리가 낼 것으로 정한다.
        method = method_of(material, kind.key, adopted)
        rule = purposes.load_test_data().groups.get(kind.key)
        tabled = rule is not None and bool(rule.needs) and kind.key in purpose.tests
        if rule is not None and tabled:
            adopted, pending = _tabled(db, items, rule.needs), []
            wanted = Method("group", scalars=tuple(rule.needs), plugin=rule.plugin)
            method = wanted if any(wanted.takes(one) for one in adopted) else None
        held = _held_back(kind.key, method or method_of(material, kind.key, pending), purpose)
        if held:
            pending = []
        method = method or method_of(material, kind.key, pending)
        skipped = 0
        branches: list[Branch] = []
        for one in items if method else []:
            assert method is not None
            ids = {m.run.id for m in one.members} | {run.id for run in one.pending}
            usable = [c for c in [*adopted, *pending] if c.run.id in ids and method.takes(c)]
            skipped += len(one.members) + one.skipped_unadopted - len(usable)
            if usable:
                branches.append(Branch(one, bundles_of(usable)))
        reason = None
        if method is None:
            # 채택한 결과가 있는데 못 쓰는 것이면 그 까닭이 먼저다.
            looked = any(one.members for one in items)
            reason = (
                "응력 진폭과 파단 수명이 함께 적힌 시험이 없습니다."
                if tabled
                else (None if looked else held) or _reason(material, kind.key, items, pending)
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

    채택한 시험이 있는 묶음이 먼저다. 사람이 보고 채택을 안 한 시험일 수도 있다 — 채택한 것이
    하나도 없을 때만 채택 전 시험이 기본이 된다.

    상온이 없으면 기본이 없다. 80 °C 시험이 가장 새것이라고 그것을 기본 카드로 내면 받는
    사람은 고온 물성인 줄 모른다.
    """
    room = [one for one in source.branches if is_room(one.group.temperature_k)]
    found = [
        (one, next(b for b in one.bundles if b.adopted))
        for one in room
        if any(b.adopted for b in one.bundles)
    ] or [(one, one.bundles[0]) for one in room]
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


def default_source(sources: Sequence[Source], purpose: purposes.PurposeDef) -> Source | None:
    """기본 원천 — 채택한 시험이 있는 것 먼저, 그 안에서 인장 먼저.

    소성이 있어야 하는 목적이면 탄성만 나오는 원천(굽힘)은 채택돼 있어도 저절로 고르지 않는다 —
    인장이 채택 전이라는 까닭으로 소성 없는 카드가 기본이 됐다(2026-12-28 사용자 지적).
    """
    found = [
        (one, default_of(one))
        for one in sources
        if one.method and not (purpose.plastic and one.method.linear_only)
    ]
    able = [one for one, pick in found if pick and pick[1].adopted] or [
        one for one, pick in found if pick
    ]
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
    group: Group,
    runs: Sequence[TestRun],
    result_ids: Sequence[str],
    stat: str,
    unadopted: int,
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
        # 나중에 채택되면 같은 결과라도 새 카드다 — 옛 카드에는 「미채택」 이 적혀 있다.
        **({"unadopted": unadopted} if unadopted else {}),
        # 표로 적은 시험은 결과가 없다 — 어느 시험인지로 가른다.
        **({} if result_ids else {"test_run_ids": sorted(str(one.id) for one in runs)}),
    }
