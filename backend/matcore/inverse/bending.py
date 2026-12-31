"""절차 `bending.3point.plastic` 을 시험 · 카드와 잇는다. 계산은 `bend3_plastic.py` 에 있다.

채택된 굽힘 결과에서 곡선과 치수를 꺼내고, 화면이 보낸 칸(글자)을 SI 로 바꾸고, 추정값을 카드
블록으로 옮긴다.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np

from matcore import fitting
from matcore.groups import GroupError, GroupOutcome, Member
from matcore.inverse import PLACE
from matcore.inverse import bend3_plastic as core
from matcore.registry import ParamSpec, Produced, register

#: 굽힘 처리(`flexural.engineering`)가 채택 결과에 남기는 열.
FORCE = "force"
STRAIN = "flexural_strain"

DEFLECTION_BY = {"deflectometer": "처짐계", "crosshead": "크로스헤드"}

SWIFT = fitting.FAMILIES["swift"]
HOCKETT = fitting.FAMILIES["hockett_sherby"]


def specimen_of(member: Member) -> core.Specimen:
    """채택된 결과 하나 → 맞출 곡선."""
    values = member.values
    layout: dict[str, float] = {}
    for key, name in (
        ("support_span", "지지 스팬"),
        ("beam_width", "시편 폭"),
        ("beam_thickness", "시편 두께"),
    ):
        found = values.get(key)
        if not isinstance(found, int | float) or not found > 0:
            raise GroupError(
                f"{member.label} 의 채택된 결과에 {name}이 없습니다 — 「굽힘 "
                "응력-변형률」 단계를 다시 돌린 결과를 채택하세요."
            )
        layout[key] = float(found)
    if float(values.get("load_span") or 0.0) > 0:
        raise GroupError(f"{member.label} 은 4점 굽힘입니다 — 이 계산은 3점 굽힘만 다룹니다.")
    span, thickness = layout["support_span"], layout["beam_thickness"]
    # **처짐은 변형률 열에서 되돌린다**(ε = 6hδ/L²) — 토우 보정은 그 열만 옮긴다. 하중은 잰
    # 열을 쓴다. 굽힘 응력에는 큰 처짐 보정이 들어 있을 수 있고, 큰 처짐은 여기서 따로 푼다.
    strain = np.asarray(member.columns[STRAIN], dtype=np.float64)
    return core.prepare(
        member.label,
        strain * span**2 / (6.0 * thickness),
        np.asarray(member.columns[FORCE], dtype=np.float64),
        span=span,
        width=layout["beam_width"],
        thickness=thickness,
    )


def _number(raw: Any, name: str) -> float | None:
    """묶음 화면은 숫자 칸을 글자로 보낸다. 비면 `None`."""
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError):
        raise GroupError(f"'{name}' 은 숫자여야 합니다: {raw}") from None
    if not math.isfinite(value) or value < 0:
        raise GroupError(f"'{name}' 은 0 이상이어야 합니다: {raw}")
    return value


def _fixed(
    *,
    wide: bool,
    state: str,
    poisson: tuple[float, bool],
    modulus: float | None,
    alpha: float | None,
    radius: float | None,
    crosshead: bool,
) -> list[dict[str, Any]]:
    """맞추지 않고 **정해 둔 것**과 그 출처. 추정값은 이 가정 아래에서만 맞다(ADR 0026 D3)."""
    rows: list[dict[str, Any]] = [
        {
            "label": "처짐 측정",
            "text": DEFLECTION_BY["crosshead" if crosshead else "deflectometer"],
            "source": "실행할 때 입력",
        },
        {
            "label": "단면 가정",
            "text": "넓은 판 (폭 방향 변형 0)" if wide else "좁은 보",
            "source": "폭/두께로 고름" if state == "auto" else "실행할 때 입력",
        },
        {
            "label": "푸아송비",
            "value": poisson[0],
            "si_unit": "1",
            "source": "재료 기본 정보" if poisson[1] else "재료에 없어 기본값",
        },
    ]
    given = (
        ("탄성계수 E", modulus, "Pa"),
        ("Swift 비중 α", alpha, "1"),
        ("받침 반지름", radius, "m"),
    )
    rows += [
        {"label": label, "value": value, "si_unit": unit, "source": "실행할 때 입력"}
        for label, value, unit in given
        if value is not None
    ]
    return rows


def elastoplastic(
    members: list[Member],
    deflection_by: Any = None,
    section_state: Any = "auto",
    swift_weight: Any = None,
    extrapolate_to: Any = None,
    youngs_modulus_gpa: Any = None,
    support_radius_mm: Any = None,
) -> GroupOutcome:
    """시편들의 3점 굽힘 하중-처짐에 경화식 한 벌을 함께 맞춘다."""
    if deflection_by not in DEFLECTION_BY:
        raise GroupError(
            "처짐을 처짐계로 쟀는지 크로스헤드로 쟀는지 고르세요 — 크로스헤드 값에는 장비 "
            "처짐이 섞여 있습니다."
        )
    crosshead = deflection_by == "crosshead"
    alpha = _number(swift_weight, "Swift 비중 α")
    modulus = _number(youngs_modulus_gpa, "탄성계수 E (GPa)")
    modulus = modulus * 1e9 if modulus else None
    radius = _number(support_radius_mm, "받침 반지름 (mm)")
    radius = radius / 1e3 if radius is not None else None
    to = _number(extrapolate_to, "표를 늘릴 소성변형률")
    known = members[0].values.get("poisson_ratio")
    has_poisson = isinstance(known, int | float) and 0 < known < 0.5
    poisson = float(known) if known is not None and has_poisson else core.POISSON
    state = str(section_state or "auto")
    try:
        specimens = [specimen_of(one) for one in members]
        found = core.estimate(
            specimens,
            section_state=state,
            poisson=poisson,
            modulus=modulus,
            alpha=alpha,
            support_radius=radius,
            extrapolate_to=to,
            crosshead=crosshead,
        )
    except core.Refused as exc:
        raise GroupError(str(exc)) from exc

    k, e0, n = (float(v) for v in found.law.swift)
    s0, q, b, m = (float(v) for v in found.law.hockett)
    return GroupOutcome(
        values={
            "youngs_modulus_fit": found.modulus,
            "yield_stress_fit": found.yield_stress,
            "swift_weight": found.law.alpha,
            "swift_k": k,
            "swift_e0": e0,
            "swift_n": n,
            "hs_sigma_0": s0,
            "hs_q": q,
            "hs_b": b,
            "hs_n": m,
            "force_rmse": found.rmse,
            "plastic_strain_max": found.measured,
            "stress_at_max": float(found.law.stress(np.array([found.measured]))[0]),
            "form_spread": found.form_spread,
            "sample_count": float(len(specimens)),
        },
        columns={"strain_true_plastic": found.plastic, "stress_true": found.stress},
        detail={
            # **층마다 한 줄이다.** 지금은 한 층(시편 전체)뿐이고, 층이 여럿인 절차(오픈셀)가
            # 오면 같은 자리에 재료 · 두께 · 추정했는지를 층마다 적는다.
            "layers": [
                {
                    "position": 1,
                    "thickness": float(np.mean([one.thickness for one in specimens])),
                    "estimated": True,
                }
            ],
            "fixed": _fixed(
                wide=found.wide,
                state=state,
                poisson=(poisson, has_poisson),
                modulus=modulus,
                alpha=alpha,
                radius=radius,
                crosshead=crosshead,
            ),
            "section": "wide" if found.wide else "beam",
            "modulus_given": modulus is not None,
            "extrapolated_to": to,
            "rows": [
                {"plastic_strain": float(x), "true_stress": float(y)}
                for x, y in zip(found.plastic, found.stress, strict=True)
            ],
            "single": {
                "swift_rmse": found.swift_rmse,
                "hockett_sherby_rmse": found.hockett_rmse,
            },
            "members": [dict(one) for one in found.curves],
        },
        warnings=list(found.warnings),
        used=[one.label for one in specimens],
    )


def card_blocks(
    values: Mapping[str, float], detail: Mapping[str, Any], warnings: Sequence[str]
) -> dict[str, dict[str, Any]]:
    """묶음 → 탄성 E · 경화식 · 소성 표. 푸아송비 · 밀도는 중심이 물려받는다."""
    rows = [dict(one) for one in detail.get("rows") or []]
    if len(rows) < 2:
        raise ValueError("이 묶음에 소성 표가 없습니다.")
    alpha = float(values["swift_weight"])
    label = f"Swift {alpha:.3g} + Hockett-Sherby {1 - alpha:.3g}"
    measured = float(values["plastic_strain_max"])
    to = detail.get("extrapolated_to")
    wide = detail.get("section") == "wide"
    unverified = (
        "역공학 절차 bending.3point.plastic 은 검증 전입니다(실제 시험과 비교한 적 없음)."
    )
    note = (
        f"3점 굽힘 {int(values.get('sample_count', 0))}개의 하중-처짐에 맞춘 값입니다"
        f"(보 계산, {'넓은 판' if wide else '좁은 보'}). 인장 곡선이 아닙니다 — 인장과 압축이 "
        "같게 변형한다고 봤습니다."
    )
    coefficients = [
        *zip(
            (f"Swift·{name}" for name in SWIFT.parameter_names),
            (values["swift_k"], values["swift_e0"], values["swift_n"]),
            SWIFT.parameter_units,
            strict=True,
        ),
        *zip(
            (f"Hockett-Sherby·{name}" for name in HOCKETT.parameter_names),
            (values["hs_sigma_0"], values["hs_q"], values["hs_b"], values["hs_n"]),
            HOCKETT.parameter_units,
            strict=True,
        ),
        ("Swift 비중 α", alpha, "1"),
    ]
    source = "equivalent:3점 굽힘"
    return {
        "elastic": {
            "values": {
                "youngs_modulus": float(values["youngs_modulus_fit"]),
                "youngs_modulus_source": "manual" if detail.get("modulus_given") else source,
            },
            "notes": [note, unverified],
        },
        "hardening": {
            "values": {
                "label": label,
                # 응력이 아니라 **하중**에 맞췄다 — 오차도 최대 하중 대비다.
                "relative_rmse": float(values["force_rmse"]),
                "strain_min": 0.0,
                "strain_max": measured,
            },
            "rows": [
                {"name": name, "value": float(value), "si_unit": unit}
                for name, value, unit in coefficients
            ],
            "notes": [
                "상대 RMSE 는 응력이 아니라 하중-처짐의 하중에서 잰 것입니다(최대 하중 대비).",
                *warnings,
            ],
        },
        "table": {
            "values": {
                "source": "외삽" if to else "굽힘 역해석",
                "measured_max": measured,
                **({"extrapolated_to": float(to)} if to else {}),
                "family": label,
            },
            "rows": rows,
            "notes": [note, unverified],
        },
    }


register(
    id="bending.3point.plastic",
    kind="grouping",
    label="3점 굽힘 탄소성 (Swift + Hockett-Sherby)",
    applies_to=("flexural",),
    params=(
        ParamSpec(
            name="deflection_by",
            label="처짐 측정",
            type="choice",
            required=True,
            choices=tuple(DEFLECTION_BY),
            choice_labels=DEFLECTION_BY,
            help="크로스헤드로 쟀으면 장비 처짐이 섞입니다 — 아는 E 를 함께 넣으세요.",
        ),
        ParamSpec(
            name="section_state",
            label="단면 가정",
            type="choice",
            default="auto",
            choices=("auto", "beam", "wide"),
            choice_labels={
                "auto": "자동 (폭/두께 8 이상이면 넓은 판)",
                "beam": "좁은 보",
                "wide": "넓은 판 (폭 방향 변형 0)",
            },
            help="판재처럼 폭이 넓으면 폭 방향이 구속돼 같은 재료도 응력이 최대 15% 큽니다.",
        ),
        ParamSpec(
            name="swift_weight",
            label="Swift 비중 α (0~1)",
            type="float",
            unit="1",
            help=(
                "비우면 함께 맞춥니다. 굽힘만으로는 대개 안 정해져 표를 늘린 구간의 높낮이를 "
                "정하는 값입니다 — 1 이면 계속 오르고 0 이면 포화합니다."
            ),
        ),
        ParamSpec(
            name="extrapolate_to",
            label="표를 늘릴 소성변형률",
            type="float",
            unit="1",
            help=(
                "예: 1.0 (= 100%). 비우면 시험이 이른 데까지만 냅니다. 늘린 구간은 식이 답한 "
                "것입니다."
            ),
        ),
        ParamSpec(
            name="youngs_modulus_gpa",
            label="탄성계수 E (GPa)",
            type="float",
            help=(
                "인장 등으로 아는 값. 넣으면 모자란 기울기를 장비 처짐으로 보고 뺍니다 — "
                "크로스헤드로 쟀으면 넣는 것이 좋습니다. 비우면 E 도 함께 맞춥니다."
            ),
        ),
        ParamSpec(
            name="support_radius_mm",
            label="받침 반지름 (mm)",
            type="float",
            help="깊이 누를수록 닿는 자리가 안으로 옮겨 스팬이 줄어듭니다. 비우면 0.",
        ),
    ),
    makes_values=(
        Produced(key="youngs_modulus_fit", label="탄성계수 E", si_unit="Pa"),
        Produced(key="yield_stress_fit", label="항복응력 (소성변형률 0.2%)", si_unit="Pa"),
        Produced(key="swift_weight", label="Swift 비중 α", si_unit="1"),
        Produced(key="swift_k", label="Swift K", si_unit="Pa"),
        Produced(key="swift_e0", label="Swift ε₀", si_unit="1"),
        Produced(key="swift_n", label="Swift n", si_unit="1"),
        Produced(key="hs_sigma_0", label="Hockett-Sherby σ₀", si_unit="Pa"),
        Produced(key="hs_q", label="Hockett-Sherby Q", si_unit="Pa"),
        Produced(key="hs_b", label="Hockett-Sherby b", si_unit="1"),
        Produced(key="hs_n", label="Hockett-Sherby n", si_unit="1"),
        Produced(
            key="force_rmse",
            label="하중 오차 (최대 하중 대비)",
            si_unit="1",
            help="계산한 하중-처짐과 잰 것의 차이(RMSE).",
        ),
        Produced(
            key="plastic_strain_max",
            label="시험이 이른 소성변형률",
            si_unit="1",
            help="바깥 면의 값. 표는 여기까지가 시험이 답한 범위다.",
        ),
        Produced(key="stress_at_max", label="그 자리의 진응력", si_unit="Pa"),
        Produced(
            key="form_spread",
            label="식에 따른 차이",
            si_unit="1",
            help="그 자리에서 두 식을 따로 맞춘 응력의 차이. 크면 표 끝을 덜 믿는다.",
        ),
        Produced(key="sample_count", label="시편 수", si_unit="1"),
    ),
    makes_columns=(
        Produced(key="strain_true_plastic", label="진소성변형률", si_unit="1"),
        Produced(key="stress_true", label="진응력", si_unit="Pa"),
    ),
    members={
        "from": "adopted_result",
        "columns": [FORCE, STRAIN],
        "values": ["support_span", "beam_width", "beam_thickness"],
        "optional": ["load_span"],
        "material_fields": ["poisson_ratio"],
    },
    card=card_blocks,
    # 시편 하나로도 카드가 된다 — 인장 카드와 같다.
    min_members=1,
    order=45,
    place=PLACE,
    verification=(
        "닫힌 해 · 유한요소(CalculiX) 4가지 경우와 비교 확인. 실제 시험 데이터로는 확인 전."
    ),
    version=core.VERSION,
)(elastoplastic)
