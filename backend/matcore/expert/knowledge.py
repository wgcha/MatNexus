"""재료 지식 — pkg_matfit 의 「재료 추천」을 SI 로 감싼다.

**규칙과 자료를 여기 다시 적지 않는다.** 계열 분류 · 범위 · 한계 · 출처는
`backend/vendor/matfit` 의 사본(커밋 eb07723, 원본과 바이트까지 같다)이 정한다. 두 벌로 두면
matfit 과 nexus 가 같은 재료에 다른 값을 권한다. 여기서 하는 일은 단위 변환(ton-mm-s ↔ SI)과
결과 모양 맞추기뿐이다.

DB 도 HTTP 도 모른다.
"""

from __future__ import annotations

import importlib
import sys
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

SOURCE_COMMIT = "eb0772303fd0987ea2fd589d2cd51568494ce717"
VENDOR = Path(__file__).resolve().parents[2] / "vendor" / "matfit"

#: matfit 단위 → SI 로 바꾸는 배수. 여기 없는 단위를 쓰는 계수는 돌려주지 않는다.
TO_SI = {"MPa": (1e6, "Pa"), "t/mm^3": (1e12, "kg/m3"), "1/s": (1.0, "1/s"), "-": (1.0, "1")}


class KnowledgeError(Exception):
    """재료 지식을 읽지 못했다."""


@dataclass(frozen=True)
class Start:
    """계수 하나의 시작값과 문헌 범위(SI)."""

    typical: float
    lower: float
    upper: float
    si_unit: str
    estimate: bool
    """직접 잰 값이 없어 문헌에서 어림한 것."""
    sources: tuple[str, ...]
    note: str


@dataclass(frozen=True)
class Advice:
    family_id: str
    """재료 계열. 이름으로 확신하지 못하면 빈 문자열이고 `candidates` 만 있다."""
    label: str
    confidence: str
    """`high` · `medium` · `low`"""
    candidates: tuple[str, ...]
    starts: dict[str, Start]
    warnings: tuple[str, ...]
    """문헌 범위나 물리 한계를 벗어난 값의 설명. 단위는 matfit 그대로(MPa)다."""
    unphysical: bool

    def as_dict(self) -> dict[str, Any]:
        return {**asdict(self), "source_commit": SOURCE_COMMIT}


def _matfit(name: str) -> Any:
    # 앞이 아니라 **뒤에** 붙인다 — 사본이 우리 모듈을 가리면 안 된다.
    if str(VENDOR) not in sys.path:
        sys.path.append(str(VENDOR))
    return importlib.import_module(f"ap_pkg_matfit.{name}")


@lru_cache(maxsize=1)
def _loaded() -> tuple[Any, dict[str, Any]]:
    """(카탈로그, 계수 이름 → 규격). 파일은 배포본에 들어 있어 도는 중에 바뀌지 않는다."""
    parse = _matfit("domain.knowledge.catalog")
    model = _matfit("plugins.materials.plastic_erosion")
    folder = VENDOR / "ap_pkg_matfit" / "resources" / "knowledge"
    data = yaml.safe_load((folder / "catalog.yaml").read_text(encoding="utf-8"))
    sources = yaml.safe_load((folder / "sources.yaml").read_text(encoding="utf-8"))
    # 시험 ID 는 matfit 의 시험 목록과 대조하는 자리다. 여기에는 목록이 없어 적힌 것을 믿는다.
    tests = {
        one
        for family in data["families"].values()
        for hint in family.get("models") or []
        for one in hint.get("tests") or []
    } | {
        one
        for family in data["families"].values()
        for names in (family.get("identifiable_by") or {}).values()
        for one in names
    }
    specs = {one.name: one for one in model._SPECS}
    layer, issues = parse.parse_layer(
        {**data, "sources": sources["sources"]}, "builtin", specs, tests
    )
    if layer is None:
        raise KnowledgeError(f"matfit 재료 카탈로그를 읽지 못했습니다: {issues}")
    return parse.merge([layer], specs)[0], specs


def _factor(spec: Any) -> tuple[float, str] | None:
    return TO_SI.get(spec.unit)


def advise(names: Sequence[str], values: Mapping[str, float] | None = None) -> Advice:
    """재료 이름들과 지금 값(matfit 계수 이름, SI)으로 계열 · 시작값 · 경고를 낸다.

    같은 재료를 부르는 이름이 여럿이면 모두 준다(재료명 · 규격 · 별칭).
    """
    catalog, specs = _loaded()
    parse = _matfit("domain.knowledge.catalog")
    matching = _matfit("domain.knowledge.matching")
    judge = _matfit("domain.knowledge.plausibility")

    native: dict[str, float] = {}
    for key, value in (values or {}).items():
        factor = _factor(specs[key]) if key in specs else None
        if factor is None:
            raise KnowledgeError(f"재료 지식이 모르는 계수입니다: {key}")
        native[key] = value / factor[0]

    given = [one for one in names if one]
    found = matching.classify(given, native, None, catalog)
    confidence = found.confidence
    if not found.family_id and native:
        # 값이 계열과 너무 어긋나 이름으로 짚은 계열까지 버려진 경우. 여기서 멈추면 「말이
        # 안 되는 값」 일수록 경고가 안 나온다 → 이름만으로 짚어 경고를 내고 확신은 낮게 둔다.
        by_name = matching.classify(given, {}, None, catalog)
        if by_name.confidence == "high":
            found = by_name
    candidates = tuple(catalog.family(one.family_id).label_ko for one in found.candidates)
    family = catalog.family(found.family_id) if found.family_id else None
    if family is None:
        return Advice("", "", confidence, candidates, {}, (), False)

    starts: dict[str, Start] = {}
    for one in family.params:
        spec = specs.get(one.name)
        factor = _factor(spec) if spec is not None else None
        # 비율로 적힌 항목(다른 계수의 몇 배)은 값이 아니라 시작값이 되지 못한다.
        if factor is None or one.ratio_to:
            continue
        starts[one.name] = Start(
            typical=one.typical * factor[0],
            lower=one.range[0] * factor[0],
            upper=one.range[1] * factor[0],
            si_unit=factor[1],
            estimate=one.estimate,
            sources=tuple(one.src),
            note=one.note,
        )

    material = "material"
    basis = parse.basis_from(
        catalog, [parse.MaterialFamily(material, family.family_id)], specs
    )
    verdict = judge.check(
        basis,
        {f"{material}.{key}": value for key, value in native.items()},
        scope_materials=[material],
        units={key: spec.unit for key, spec in specs.items()},
    )
    lines = tuple(line.replace(f"{material}.", "") for line in judge.verdict_lines(verdict))
    return Advice(
        family_id=family.family_id,
        label=family.label_ko,
        confidence=confidence,
        candidates=candidates,
        starts=starts,
        warnings=lines,
        unphysical=bool(verdict.keys_with(judge.Grade.UNPHYSICAL)),
    )
