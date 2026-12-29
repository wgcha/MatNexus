"""사용목적 → 솔버 → 형식 — **물성 모델 이름을 몰라도 카드까지 가는 길.**

일반 사용자 화면(`frontend/src/modules/easy`)이 묻는 것은 「낙하 해석에 쓸 카드가 있나」 이고,
덱 준비도(`readiness`)가 아는 것은 「`dyna_rate` 가 나오나」 다. 그 사이의 표가
`purposes.json` 이고 여기는 그것을 재료에 대어 본다.

## 판정은 카드 목록의 `available_formats` 와 같다

형식마다 `export.missing_for` 를 부른다 — 준비됐다고 해 놓고 내려받기가 거절하면 안 된다.

## 상태 넷

    ready   그 목적에 맞는 카드가 나온다
    basic   나오기는 하지만 모자란 카드뿐이다(낙하인데 속도 의존이 없다) — `basic_note`
    data    카드는 없고, 빠진 블록을 내는 시험 데이터가 있다 — 카드를 만들 수 있다
    none    둘 다 없다 — 요청해야 한다
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.fitting.models import PropertyCard, PurposeFormat, PurposeSetting
from matcore import cards, export

State = Literal["ready", "basic", "data", "none"]
Level = Literal["full", "basic"]

PURPOSES_FILE = Path(__file__).with_name("purposes.json")

#: 좋은 것이 앞. 여럿 가운데 하나를 고를 때 이 차례로 본다.
_ORDER: tuple[State, ...] = ("ready", "basic", "data", "none")


class SolverDef(BaseModel):
    key: str
    label: str
    full: list[str]
    basic: list[str] = Field(default_factory=list)
    match: str = ""
    """서버에 등록한 정의를 이름으로 찾는다(`resolve`). key 는 서버마다 달라 표에 못 적는다."""
    added: list[str] = Field(default_factory=list)
    """관리 화면에서 이 목적에 더한 형식(`overlay`). **없는 카드를 요청할 때는 안 권한다** —
    박스에만 쓰는 형식을 더했다고 강판의 요청서가 그 계수를 달라고 하면 안 된다."""


class PurposeDef(BaseModel):
    key: str
    label: str
    hint: str
    models: str
    basic_note: str
    plastic: bool = False
    """소성이 있어야 하는 목적 — 탄성만 나오는 시험을 저절로 고르지 않는다."""
    addon: bool = False
    """구조 재료에 **덧붙이는** 카드(피로 S-N) — 그것만으로는 재료가 아니다."""
    tests: list[str] = Field(default_factory=list)
    """이 목적의 카드를 내는 시험 종류. 비면 가리지 않는다."""
    unsupported: list[str] = Field(default_factory=list)
    compare: list[str] = Field(default_factory=list)
    """대체 재료를 고를 때 견주는 물성(`load_properties` 의 key)."""
    core: list[str] = Field(default_factory=list)
    """`compare` 가운데 하나는 견줘져야 「비슷하다」 고 한다."""
    solvers: list[SolverDef]


class PropertyDef(BaseModel):
    label: str
    si_unit: str
    within: float = Field(gt=0)
    """「가깝다」 로 보는 차이의 비율."""


def load() -> list[PurposeDef]:
    """매번 읽는다 — 몇 KB 이고, 표를 고친 뒤 서버를 다시 띄우지 않아도 된다."""
    raw = json.loads(PURPOSES_FILE.read_text(encoding="utf-8"))
    return [PurposeDef.model_validate(one) for one in raw["purposes"]]


def resolve(
    table: list[PurposeDef], renderers: dict[str, export.Renderer]
) -> list[PurposeDef]:
    """`match` 솔버에 이 서버의 형식을 채운다. 맞는 것이 없으면 `unsupported` 로 내린다 —
    고를 수 있는 것처럼 세워 두면 카드 단계에 가서야 형식이 없음을 안다."""

    def plain(text: str) -> str:
        return "".join(text.casefold().split())

    out: list[PurposeDef] = []
    for purpose in table:
        blocks = {
            need.block
            for solver in purpose.solvers
            for key in solver.full
            if key in renderers
            for need in renderers[key].needs
        }
        solvers: list[SolverDef] = []
        absent: list[str] = []
        for solver in purpose.solvers:
            if solver.match:
                found = [
                    one.key
                    for one in renderers.values()
                    if solver.match in plain(f"{one.key} {one.label}")
                    and any(need.block in blocks for need in one.needs)
                ]
                if not found:
                    absent.append(solver.label)
                    continue
                solver = solver.model_copy(update={"full": [*solver.full, *found]})
            solvers.append(solver)
        out.append(
            purpose.model_copy(
                update={"solvers": solvers, "unsupported": [*purpose.unsupported, *absent]}
            )
        )
    return out


def solver_key_of(label: str) -> str:
    """새 솔버의 key — 같은 이름이면 같은 key 다(띄어쓰기 · 대소문자는 무시)."""
    plain = "".join(label.casefold().split())
    return f"solver_{hashlib.sha256(plain.encode()).hexdigest()[:8]}"


def _classified(
    purpose: PurposeDef, rows: list[PurposeFormat], renderers: dict[str, export.Renderer]
) -> PurposeDef:
    """배포본의 분류 위에 관리 화면의 분류를 얹는다. 배포본의 차례는 지킨다."""
    solvers = {
        one.key: one.model_copy(
            update={"full": list(one.full), "basic": list(one.basic), "added": []}
        )
        for one in purpose.solvers
    }
    for row in rows:
        level = (row.levels or {}).get(purpose.key)
        if level not in ("full", "basic", "off"):
            continue
        shipped = False
        for solver in solvers.values():
            for name in ("full", "basic"):
                keys: list[str] = getattr(solver, name)
                if row.format_key not in keys:
                    continue
                shipped = True
                if (solver.key, name) != (row.solver_key, level):
                    keys.remove(row.format_key)
        # 사용 중단됐거나 지운 형식은 없는 것이다 — 빈 솔버가 서지 않게.
        if level == "off" or row.format_key not in renderers:
            continue
        target = solvers.setdefault(
            row.solver_key,
            SolverDef(key=row.solver_key, label=row.solver_label, full=[]),
        )
        keys = getattr(target, level)
        if row.format_key not in keys:
            keys.append(row.format_key)
        if not shipped:
            target.added.append(row.format_key)
    kept = [one for one in solvers.values() if one.full or one.basic]
    labels = {one.label.casefold() for one in kept}
    return purpose.model_copy(
        update={
            "solvers": kept,
            "unsupported": [
                one for one in purpose.unsupported if one.casefold() not in labels
            ],
        }
    )


def overlay(
    table: list[PurposeDef],
    settings: list[PurposeSetting],
    formats: list[PurposeFormat],
    renderers: dict[str, export.Renderer],
) -> list[tuple[PurposeDef, bool]]:
    """관리 화면에서 고친 것까지 얹은 전체 표와, 일반 화면에서 숨겼는지.

    배포본의 표를 갈아치우지 않고 **고친 칸만** 얹는다 — 다음 배포가 더한 형식 · 목적이
    「한 번 고친 서버」 에서만 안 나오는 일이 없게.
    """
    rows = {one.key: one for one in settings}
    known = {one.key for one in table}
    every = [
        *table,
        *(
            PurposeDef(
                key=one.key,
                label=one.label or one.key,
                hint="",
                models="",
                basic_note="",
                solvers=[],
            )
            for one in sorted(settings, key=lambda one: one.key)
            if one.key not in known
        ),
    ]
    out: list[tuple[int, int, PurposeDef, bool]] = []
    for at, purpose in enumerate(every):
        row = rows.get(purpose.key)
        changed = {
            name: value
            for name in ("label", "hint", "models", "basic_note", "plastic", "addon")
            if row is not None and (value := getattr(row, name)) is not None
        }
        made = _classified(purpose.model_copy(update=changed), formats, renderers)
        order = row.sort_order if row is not None else None
        out.append(
            (
                order if order is not None else len(every) + 1_000,
                at,
                made,
                bool(row and row.hidden),
            )
        )
    out.sort(key=lambda one: one[:2])
    return [(purpose, hidden) for _, _, purpose, hidden in out]


def everything(
    db: Session, renderers: dict[str, export.Renderer]
) -> list[tuple[PurposeDef, bool]]:
    return overlay(
        resolve(load(), renderers),
        list(db.scalars(select(PurposeSetting))),
        list(db.scalars(select(PurposeFormat).order_by(PurposeFormat.format_key))),
        renderers,
    )


def current(db: Session, renderers: dict[str, export.Renderer]) -> list[PurposeDef]:
    """**지금 이 서버의** 목적 표. 숨긴 것과 고를 솔버가 하나도 없는 것은 뺀다."""
    return [
        one
        for one, hidden in everything(db, renderers)
        if not hidden and (one.solvers or one.unsupported)
    ]


def load_properties() -> dict[str, PropertyDef]:
    """대체 재료가 견주는 물성 — 문헌 물성 키로 적는다."""
    raw = json.loads(PURPOSES_FILE.read_text(encoding="utf-8"))
    return {key: PropertyDef.model_validate(one) for key, one in raw["properties"].items()}


def load_first_blocks() -> dict[str, list[str]]:
    """재료 계열마다 먼저 보는 블록 — 고무에 소성 표를, 강판에 초탄성을 요청하지 않게 한다."""
    raw = json.loads(PURPOSES_FILE.read_text(encoding="utf-8"))
    return {
        family.casefold(): [str(one) for one in blocks]
        for family, blocks in raw["first_blocks"].items()
    }


class GroupRoute(BaseModel):
    plugin: str
    families: list[str] = Field(default_factory=list)
    linear_only: bool = False
    """탄성계수만 나온다(굽힘 등가 E) — 소성은 없다."""
    needs: list[str] = Field(default_factory=list)
    """표로 적은 시험이면 시험마다 있어야 하는 조건 · 요약값. 비면 채택한 결과로 만든다."""


class TestDataRules(BaseModel):
    """시험데이터 단계의 규칙(`test_data`)."""

    band_k: float = Field(gt=0, le=5)
    room_c: tuple[float, float]
    nonlinear_drafts: list[str]
    """채택 전에도 기본 처리로 비선형 카드를 만드는 시험 종류."""
    groups: dict[str, GroupRoute]


def load_test_data() -> TestDataRules:
    raw = json.loads(PURPOSES_FILE.read_text(encoding="utf-8"))
    return TestDataRules.model_validate(raw["test_data"])


@dataclass(frozen=True)
class MissingPart:
    label: str
    tests: tuple[str, ...]
    """그 블록을 내는 시험 종류 key."""
    stated: bool = False
    """시험이 아니라 재료에 적어 둔 값이 채우는 칸이다(S-N 카드의 인장강도)."""


@dataclass(frozen=True)
class FormatState:
    key: str
    label: str
    extension: str
    level: Level
    card: PropertyCard | None
    """이 형식으로 나오는 카드(확정된 것 먼저). 없으면 안 나온다."""
    missing: tuple[MissingPart, ...] = ()


@dataclass(frozen=True)
class SolverState:
    key: str
    label: str
    state: State
    formats: tuple[FormatState, ...]
    wanted: str | None = None
    """이 재료에 만들 형식 — 모자란 물성과 요청 항목을 이것으로 적는다(`wanted_format`)."""


@dataclass(frozen=True)
class PurposeState:
    key: str
    state: State
    solvers: tuple[SolverState, ...] = field(default_factory=tuple)


def best(states: list[State]) -> State:
    return min(states, key=_ORDER.index, default="none")


def stated_gaps(deck: export.Deck, need: export.Need, spec: cards.BlockSpec) -> list[str]:
    """블록은 있고 **재료에 적어 둔 값이 채우는 곁칸만** 비었으면 그 칸 이름들.

    「S-N 곡선이 없다」 고 하면 피로 시험을 다시 한다 — 정작 없는 것은 인장강도 한 칸이다.
    """
    if spec.from_values or not deck.has(need.block):
        return []
    have = deck.values(need.block)
    gone = {key for key in need.values if have.get(key) is None}
    side = [slot for slot in spec.produces if slot.key in gone and slot.property_key]
    if not gone or len(side) != len(gone):
        return []
    return [slot.label for slot in side]


def _missing(deck: export.Deck, target: export.Renderer) -> tuple[MissingPart, ...]:
    out: dict[str, MissingPart] = {}
    for need in target.needs:
        if need.optional or need.block in out or not export.need_gaps(deck, need):
            continue
        try:
            spec = cards.block(need.block)
        except KeyError:
            out[need.block] = MissingPart(label=need.block, tests=())
            continue
        stated = stated_gaps(deck, need, spec)
        out[need.block] = (
            MissingPart(label=" · ".join(stated) + " — 재료에 적는 값", tests=(), stated=True)
            if stated
            else MissingPart(label=spec.label, tests=tuple(spec.from_tests))
        )
    return tuple(out.values())


def _format_state(
    target: export.Renderer,
    level: Level,
    decks: list[tuple[PropertyCard, export.Deck]],
    refuses: Callable[[export.Deck, export.Renderer], str | None],
) -> FormatState:
    nearest: tuple[MissingPart, ...] | None = None
    for card, deck in decks:
        if not export.missing_for(deck, target):
            refused = refuses(deck, target)
            if refused is None:
                return FormatState(target.key, target.label, target.extension, level, card)
            gaps: tuple[MissingPart, ...] = (MissingPart(label=refused, tests=()),)
        else:
            gaps = _missing(deck, target)
        if nearest is None or len(gaps) < len(nearest):
            nearest = gaps
    if nearest is None:
        empty = export.Deck(name="NONE", solver_id=1, blocks={}, provenance=())
        nearest = _missing(empty, target)
    return FormatState(target.key, target.label, target.extension, level, None, nearest)


def wanted_format(
    formats: list[FormatState], renderers: dict[str, export.Renderer], first: list[str]
) -> str | None:
    """목적에 맞는 카드가 없을 때 **이 재료에** 만들 형식.

    모자란 블록의 수로 고르면 안 된다 — 초탄성은 블록 하나, 탄소성은 둘(탄성 · 소성 표)이라
    카드 없는 강판이 늘 초탄성을 요청했다. 필요한 것 가운데 모자란 **비율**로 견주고, 같으면
    표에 앞선 것이다. `first`(그 재료 계열이 먼저 보는 블록)가 필요한 형식이 있으면 그 안에서만
    고르고, 목적에 맞는 형식에 없으면 기본 형식에서도 찾는다(고무 낙하 = 초탄성).
    """
    full = [one for one in formats if one.level == "full"]
    if any(one.card for one in full):
        return None

    def needs(one: FormatState) -> set[str]:
        return {need.block for need in renderers[one.key].needs if not need.optional}

    pool = full
    for block in first:
        fits = [one for one in full if block in needs(one)] or [
            one for one in formats if block in needs(one)
        ]
        if fits:
            pool = fits
            break
    # min 은 같은 값 가운데 앞의 것을 준다.
    chosen = min(
        pool, key=lambda one: len(one.missing) / max(len(needs(one)), 1), default=None
    )
    return chosen.key if chosen else None


def _with_tests(one: FormatState, tests: list[str]) -> FormatState:
    """시험을 안 적은 블록(S-N)은 목적이 적은 시험으로 채운다."""
    if not tests or not one.missing:
        return one
    return replace(
        one,
        missing=tuple(
            gap if gap.tests or gap.stated else replace(gap, tests=tuple(tests))
            for gap in one.missing
        ),
    )


def assess(
    purposes: list[PurposeDef],
    *,
    decks: list[tuple[PropertyCard, export.Deck]],
    tested: set[str],
    renderers: dict[str, export.Renderer],
    refuses: Callable[[export.Deck, export.Renderer], str | None],
    first: list[str] | None = None,
) -> list[PurposeState]:
    """재료 하나를 목적마다 대어 본다. `decks` 는 확정된 카드가 앞이다.

    `renderers` 에 없는 key(사용 중단된 형식 · 표의 오타)는 건너뛴다 — 오타는 시험이 잡는다.
    `first` 는 이 재료 계열이 먼저 보는 블록(`load_first_blocks`)이다.
    """
    done: dict[str, FormatState] = {}

    def of(key: str, level: Level) -> FormatState:
        # 같은 형식이 여러 목적에 선다(`abaqus` 는 넷) — 한 번만 대어 본다.
        found = done.get(key)
        if found is None:
            found = _format_state(renderers[key], level, decks, refuses)
            done[key] = found
        if found.level == level:
            return found
        return FormatState(
            found.key, found.label, found.extension, level, found.card, found.missing
        )

    out: list[PurposeState] = []
    for purpose in purposes:
        solvers: list[SolverState] = []
        for solver in purpose.solvers:
            formats = [of(key, "full") for key in solver.full if key in renderers]
            formats += [of(key, "basic") for key in solver.basic if key in renderers]
            formats = [_with_tests(one, purpose.tests) for one in formats]
            if not formats:
                continue
            if any(one.card and one.level == "full" for one in formats):
                state: State = "ready"
            elif any(one.card for one in formats):
                state = "basic"
            elif any(tested & set(gap.tests) for one in formats for gap in one.missing):
                state = "data"
            else:
                state = "none"
            asked = [one for one in formats if one.key not in solver.added]
            if not any(one.level == "full" for one in asked):
                asked = formats
            wanted = None if state == "ready" else wanted_format(asked, renderers, first or [])
            solvers.append(
                SolverState(solver.key, solver.label, state, tuple(formats), wanted)
            )
        out.append(
            PurposeState(purpose.key, best([one.state for one in solvers]), tuple(solvers))
        )
    return out
