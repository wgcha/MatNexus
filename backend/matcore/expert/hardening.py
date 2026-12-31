"""경화식 판정 — 경화 곡선이 **수렴형인가 발산형인가**를 보고 식을 고른다(ADR 0111).

사용자 규칙(2026-12-31): 경화 곡선의 기울기가 일정 값 이상 낮아지고 변화도 작으면 수렴형으로
보고 Hockett-Sherby, 반대면 발산형으로 보고 Swift.

## 두 수로 잰다

소성 구간을 넷으로 나눠 뒤 두 토막의 기울기를 잰다. 재료마다 응력 크기가 다르므로 둘 다
**평균 기울기**(처음부터 끝까지 오른 응력 ÷ 변형률)로 나눈다.

- `end_slope_ratio` = 마지막 토막 기울기 ÷ 평균 기울기 — 얼마나 낮아졌나
- `slope_change` = (셋째 토막 - 마지막 토막) ÷ 평균 기울기 — 얼마나 변하고 있나

문헌에는 이 판정의 임계값이 없다. 아래 값은 두 식으로 만든 가상 곡선에서 오판이 가장 적은
자리로 정했다(`scripts/calibrate_hardening_expert.py`, 표는 ADR 0111). **실제 시험으로 확인한
값이 아니다.**

## 규칙 하나로 끝내지 않는다

두 식을 직접 맞춰 오차도 견준다. 규칙과 오차가 같은 쪽이면 하나만 돌리고, 엇갈리거나 규칙이
애매하면 둘 다 돌리라고 답한다.

## 굽힘

하중-처짐에는 응력이 없다. 모멘트 면적법(Sawada · Kubo 2015)으로 곡률을, Nadai(1931) 식으로
바깥 표면의 응력을 구해 같은 규칙에 넣는다. 미분을 두 번 하는 추정이라 **판정에만 쓰고 물성으로
등록하지 않는다.**

DB 도 HTTP 도 모른다. 값은 전부 SI 다.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from typing import Any, Literal

import numpy as np

from matcore import fitting
from matcore.expert import knowledge

RULE_VERSION = "hardening-trend@1"

Trend = Literal["converging", "diverging", "undecided"]
Confidence = Literal["high", "medium", "low"]
Source = Literal["tensile", "flexural"]

SWIFT = "swift"
HOCKETT_SHERBY = "hockett_sherby"
#: 우리 식 이름 → matfit 의 경화식 이름(`domain/hardening.py` 의 `LawKind`).
MATFIT_KIND = {SWIFT: "swift", HOCKETT_SHERBY: "hs"}
LABEL = {SWIFT: "Swift", HOCKETT_SHERBY: "Hockett-Sherby"}

#: 이만큼 낮아지고(끝 기울기 ÷ 평균 기울기) 변화도 이보다 작으면 수렴형.
CONVERGED_SLOPE = 0.25
CONVERGED_CHANGE = 0.25
#: 끝 기울기가 이보다 크고 변화가 이보다 작으면 발산형. 나머지는 애매하다. 기울기가 아직 큰데
#: 빠르게 낮아지는 중이면 「누울 곡선이 일찍 끊긴 것」 일 수 있어 발산형으로 치지 않는다.
DIVERGING_SLOPE = 0.35
DIVERGING_CHANGE = 0.16
#: 한 식의 오차가 다른 식의 이 배수를 넘으면 그 식은 이 곡선을 못 따라간 것이다. 진짜 Swift
#: 곡선에서는 Swift 오차가 Hockett-Sherby 를 넘지 않았다 → 조금만 넘어도 수렴형을 의심한다.
#: 인장은 네킹에서 끊겨 수렴형도 덜 누운 채 끝나는 일이 잦다. 이 의심이 없으면 그런 곡선 셋 중
#: 하나를 Swift 로 확정했다(2026-12-31).
FIT_RATIO_SHERBY = 1.2
FIT_RATIO_SWIFT = 1.5
#: 규칙이 애매해도 인장에서 Swift 오차가 이 배수를 넘으면 수렴형으로 정한다.
FIT_RATIO_CLEAR = 3.0
#: 두 식이 모두 이보다 잘 맞으면(상대 RMSE) 오차 차이로 가르지 않는다.
FIT_FLOOR = 0.002
#: 소성변형률 폭이 이보다 좁으면 끝 모양을 말할 수 없다.
MIN_RANGE = 0.02
MIN_POINTS = 20
#: 스팬의 10% 를 넘는 처짐은 작은 처짐 식을 벗어난다(ASTM D790 이 큰 처짐 보정을 두는 자리).
MAX_DEFLECTION_RATIO = 0.10
#: 굽힘 추정 곡선은 거칠어 두 식의 오차가 이만큼 벌어져야 수렴형 쪽 근거로 친다.
BEND_FIT_RATIO = 2.5
BEND_GRID = 100
#: 로그 하중-처짐을 다듬는 스플라인의 안쪽 매듭 수. **셋으로 따로 추정해 판정이 같아야
#: 믿는다** — 매듭 하나로만 보면 가상 곡선의 12~18% 를 틀린 식으로 확정했다(2026-12-31).
BEND_KNOTS = (6, 5, 8)


class ExpertError(Exception):
    """이 데이터로는 판정할 수 없다. 메시지는 사용자가 읽는다."""


@dataclass(frozen=True)
class Evidence:
    """판정에 쓸 경화 곡선 하나 (진소성변형률 - 진응력)."""

    source: Source
    plastic_strain: np.ndarray
    true_stress: np.ndarray
    label: str = ""
    notes: tuple[str, ...] = ()
    #: 쓸 수 없으면 그 이유. 곡선 대신 이것을 사용자에게 보인다.
    problem: str = ""
    #: 같은 시험을 다르게 다듬은 추정(굽힘). 판정이 이것들과 갈리면 확신하지 않는다.
    variants: tuple[Evidence, ...] = ()


@dataclass(frozen=True)
class Verdict:
    trend: Trend
    law: str | None
    confidence: Confidence
    run: tuple[str, ...]
    """돌릴 식. 유리한 것부터. 확실하면 하나, 애매하면 둘."""
    starts: dict[str, dict[str, float]]
    """식별 계수 시작값(SI, `matcore.fitting` 의 계수 이름)."""
    reasons: tuple[str, ...]
    metrics: dict[str, float] = field(default_factory=dict)
    evidence: tuple[dict[str, str], ...] = ()
    rule_version: str = RULE_VERSION

    @property
    def matfit_kind(self) -> str | None:
        return None if self.law is None else MATFIT_KIND[self.law]

    def as_dict(self) -> dict[str, Any]:
        """실행 기록에 그대로 남기는 모양(JSON)."""
        return {
            "trend": self.trend,
            "law": self.law,
            "matfit_kind": self.matfit_kind,
            "confidence": self.confidence,
            "run": list(self.run),
            "run_matfit": [MATFIT_KIND[one] for one in self.run],
            "starts": {key: dict(value) for key, value in self.starts.items()},
            "reasons": list(self.reasons),
            "metrics": dict(self.metrics),
            "evidence": [dict(one) for one in self.evidence],
            "rule_version": self.rule_version,
        }


def to_matfit(law: str, start: dict[str, float]) -> dict[str, float]:
    """시작값을 matfit 의 계수 이름과 단위(MPa)로 바꾼다."""
    if law == SWIFT:
        return {
            "swift_k": start["k"] / 1e6,
            "swift_e0": start["epsilon_0"],
            "swift_n": start["n"],
        }
    if law == HOCKETT_SHERBY:
        return {
            "sigma_y": start["sigma_0"] / 1e6,
            "hs_sat": (start["sigma_0"] + start["q"]) / 1e6,
            "hs_m": start["b"],
            "hs_p": start["n"],
        }
    raise ExpertError(f"matfit 이 모르는 경화식입니다: {law}")


def from_tensile(
    strain_true_plastic: Sequence[float] | np.ndarray,
    stress_true: Sequence[float] | np.ndarray,
    label: str = "",
) -> Evidence:
    """인장 처리 결과의 두 열을 그대로 받는다. 진응력이 가장 높은 점까지만 쓴다."""
    strain = np.asarray(strain_true_plastic, dtype=np.float64)
    stress = np.asarray(stress_true, dtype=np.float64)
    if strain.shape != stress.shape:
        raise ExpertError("변형률과 응력의 점 수가 다릅니다.")
    keep = np.isfinite(strain) & np.isfinite(stress)
    strain, stress = strain[keep], stress[keep]
    if strain.size:
        end = int(np.argmax(stress)) + 1
        strain, stress = strain[:end], stress[:end]
        strain, stress, _ = fitting.plastic_branch(strain, stress)
    return _checked(Evidence("tensile", strain, stress, label))


def from_three_point_bend(
    force: Sequence[float] | np.ndarray,
    deflection: Sequence[float] | np.ndarray,
    span: float,
    width: float,
    thickness: float,
    youngs_modulus: float | None = None,
    label: str = "",
) -> Evidence:
    """하중-처짐에서 바깥 표면의 경화 곡선을 추정한다. **판정용이다.**

    M = F·L/4, κ = (4/L²)·(2δ + M·dδ/dM), σ = 2·(2M + κ·dM/dκ)/(b·h²), ε = κ·h/2.
    """
    if min(span, width, thickness) <= 0:
        raise ExpertError("스팬 · 폭 · 두께는 0 보다 커야 합니다.")
    load = np.asarray(force, dtype=np.float64)
    sag = np.asarray(deflection, dtype=np.float64)
    if load.shape != sag.shape:
        raise ExpertError("하중과 처짐의 점 수가 다릅니다.")
    empty = np.empty(0)
    keep = np.isfinite(load) & np.isfinite(sag)
    load, sag = load[keep], sag[keep]
    if load.size < MIN_POINTS or float(np.max(load)) <= 0:
        return Evidence(
            "flexural",
            empty,
            empty,
            label,
            problem=f"하중-처짐 점이 {MIN_POINTS}개보다 적습니다.",
        )
    end = int(np.argmax(load)) + 1
    load, sag = load[:end], sag[:end]
    notes: list[str] = []
    limit = MAX_DEFLECTION_RATIO * span
    if float(sag[-1]) > limit:
        notes.append("처짐이 스팬의 10%를 넘는 뒷부분은 추정식이 맞지 않아 뺐습니다.")
        inside = sag <= limit
        load, sag = load[inside], sag[inside]
    found: list[Evidence] = []
    for knots in BEND_KNOTS:
        curve = _surface_curve(load * span / 4.0, sag, span, width, thickness, knots)
        if curve is None:
            continue
        strain, stress = curve
        modulus = youngs_modulus or float(np.max((stress / strain)[: BEND_GRID // 4]))
        plastic = strain - stress / modulus
        # 소성이 표면 응력에 보이기 시작한 뒤부터. 그 앞은 탄성이라 경화 기울기가 아니다.
        past = np.flatnonzero(plastic < 0.002)
        first = int(past[-1]) + 1 if past.size else 0
        found.append(
            _checked(
                Evidence("flexural", plastic[first:], stress[first:], label, tuple(notes))
            )
        )
    usable = [one for one in found if not one.problem]
    if usable:
        return replace(usable[0], variants=tuple(usable[1:]))
    if found:
        return found[0]
    return Evidence(
        "flexural",
        empty,
        empty,
        label,
        tuple(notes),
        "하중-처짐 곡선이 고르게 오르지 않아 응력 곡선을 추정하지 못했습니다.",
    )


def _surface_curve(
    moment: np.ndarray,
    sag: np.ndarray,
    span: float,
    width: float,
    thickness: float,
    inner_knots: int,
) -> tuple[np.ndarray, np.ndarray] | None:
    """모멘트-처짐 → 바깥 표면의 (변형률, 응력). 못 구하면 `None`.

    **로그-로그에서 다듬는다.** 탄성은 기울기 1, 소성은 그보다 작은 기울기로 완만하게 넘어가
    매듭 몇 개로 충분하다. 처짐 축에서 바로 다듬으면 0.2% 잡음에도 두 번 미분한 뒤 기울기의
    부호가 뒤집혔다(2026-12-31). u = ln δ, s = dlnM/du 라 하면

        κ = (4/L²)·δ·(2 + 1/s)
        κ·dM/dκ = M·s·(2s + 1)/(2s + 1 - s'/s)
    """
    from scipy.interpolate import make_lsq_spline

    keep = (sag > 0.02 * float(sag[-1])) & (moment > 0)
    moment, sag = moment[keep], sag[keep]
    sag, where = np.unique(sag, return_index=True)
    moment = moment[where]
    if sag.size < MIN_POINTS:
        return None
    u = np.log(sag)
    inner = np.linspace(u[0], u[-1], inner_knots + 2)[1:-1]
    knots = np.r_[[u[0]] * 5, inner, [u[-1]] * 5]
    try:
        # 하중계 잡음은 하중과 무관하게 일정하다 → 로그에서는 하중에 비례한 가중.
        spline = make_lsq_spline(u, np.log(moment), knots, k=4, w=moment)
    except (ValueError, np.linalg.LinAlgError):
        return None
    grid = np.linspace(float(sag[0]), float(sag[-1]), BEND_GRID)
    at = np.log(grid)
    smooth = np.exp(spline(at))
    s, bend = spline.derivative()(at), spline.derivative(2)(at)
    if np.any(s <= 0):
        return None
    below = 2.0 * s + 1.0 - bend / s
    curvature = (4.0 / span**2) * grid * (2.0 + 1.0 / s)
    with np.errstate(divide="ignore", invalid="ignore"):
        stress = 2.0 * smooth * (2.0 + s * (2.0 * s + 1.0) / below) / (width * thickness**2)
    good = (below > 0) & np.isfinite(stress) & (stress > 0)
    strain = curvature * thickness / 2.0
    # 스플라인 양 끝에서 곡률이 되돌아가는 점은 버린다.
    good &= strain >= np.maximum.accumulate(strain)
    if int(np.sum(good)) < MIN_POINTS:
        return None
    return np.asarray(strain[good]), np.asarray(stress[good])


def _checked(one: Evidence) -> Evidence:
    strain = one.plastic_strain
    if strain.size < MIN_POINTS:
        return replace(one, problem=f"소성 구간의 점이 {MIN_POINTS}개보다 적습니다.")
    if float(strain[-1] - strain[0]) < MIN_RANGE:
        return replace(
            one,
            problem=f"소성변형률 폭이 {MIN_RANGE:.0%}보다 좁아 끝 모양을 볼 수 없습니다.",
        )
    if float(one.true_stress[-1]) <= float(one.true_stress[0]):
        return replace(one, problem="소성 구간에서 응력이 오르지 않습니다.")
    return one


def measure(one: Evidence) -> dict[str, float]:
    """규칙이 보는 수. 기울기는 토막마다 직선을 맞춰 잰다(점마다 미분하면 잡음을 잰다)."""
    strain, stress = one.plastic_strain, one.true_stress
    start, end = float(strain[0]), float(strain[-1])
    width = end - start

    def slope(low: float, high: float) -> float:
        inside = (strain >= start + low * width) & (strain <= start + high * width)
        if int(np.sum(inside)) < 3:
            x = np.linspace(start + low * width, start + high * width, 9)
            return float(np.polyfit(x, np.interp(x, strain, stress), 1)[0])
        return float(np.polyfit(strain[inside], stress[inside], 1)[0])

    head = float(np.polyval(np.polyfit(strain[:3], stress[:3], 1), start))
    mean = (float(np.median(stress[-3:])) - head) / width
    third, last = slope(0.5, 0.75), slope(0.75, 1.0)
    return {
        "end_slope_ratio": last / mean,
        "slope_change": (third - last) / mean,
        "plastic_strain_end": end,
        "end_slope": last,
    }


def _rule(metrics: dict[str, float]) -> Trend:
    if (
        metrics["end_slope_ratio"] >= DIVERGING_SLOPE
        and metrics["slope_change"] <= DIVERGING_CHANGE
    ):
        return "diverging"
    if (
        metrics["end_slope_ratio"] <= CONVERGED_SLOPE
        and metrics["slope_change"] <= CONVERGED_CHANGE
    ):
        return "converging"
    return "undecided"


def _by_error(errors: dict[str, float], ratio: float) -> Trend:
    swift, sherby = errors[SWIFT], errors[HOCKETT_SHERBY]
    if max(swift, sherby) < FIT_FLOOR:
        return "undecided"
    if swift > ratio * sherby:
        return "converging"
    if sherby > FIT_RATIO_SWIFT * swift:
        return "diverging"
    return "undecided"


def _thin(one: Evidence) -> tuple[np.ndarray, np.ndarray]:
    """변형률 간격을 고르게. 앞쪽에 점이 몰리면 적합이 끝 모양을 안 본다."""
    order = np.argsort(one.plastic_strain, kind="stable")
    x, y = one.plastic_strain[order], one.true_stress[order]
    if x.size <= 200:
        return x, y
    edges = np.linspace(float(x[0]), float(x[-1]), 201)
    slot = np.clip(np.searchsorted(edges, x, side="right") - 1, 0, 199)
    count = np.bincount(slot, minlength=200)
    filled = count > 0
    return (
        np.bincount(slot, x, 200)[filled] / count[filled],
        np.bincount(slot, y, 200)[filled] / count[filled],
    )


LAW_OF: dict[Trend, str] = {"converging": HOCKETT_SHERBY, "diverging": SWIFT}
TREND_TEXT: dict[Trend, str] = {
    "converging": "수렴형",
    "diverging": "발산형",
    "undecided": "애매",
}


@dataclass(frozen=True)
class _Reading:
    """곡선 하나를 읽은 결과 — 두 식의 적합과 규칙이 각각 가리키는 쪽."""

    metrics: dict[str, float]
    errors: dict[str, float]
    starts: dict[str, dict[str, float]]
    by_rule: Trend
    by_error: Trend


def _read(one: Evidence) -> _Reading:
    x, y = _thin(one)
    bend = one.source == "flexural"
    errors: dict[str, float] = {}
    starts: dict[str, dict[str, float]] = {}
    for law in (SWIFT, HOCKETT_SHERBY):
        try:
            result = fitting.fit(law, x, y)
        except fitting.FittingError:
            errors[law] = math.inf
            continue
        errors[law] = result.relative_rmse
        starts[law] = {item.name: item.value for item in result.parameters}
        if bend and law == HOCKETT_SHERBY:
            # 추정 곡선의 토막 기울기는 잡음이 크다. 계수 넷으로 다듬은 곡선에서 잰다.
            grid = np.linspace(float(x[0]), float(x[-1]), 200)
            one = replace(one, plastic_strain=grid, true_stress=result.evaluate(grid))
    metrics = measure(one)
    for law, error in errors.items():
        if math.isfinite(error):
            metrics[f"fit_error_{law}"] = error

    by_error = _by_error(errors, BEND_FIT_RATIO if bend else FIT_RATIO_SHERBY)
    return _Reading(metrics, errors, starts, _rule(metrics), by_error)


def _judge_one(one: Evidence) -> Verdict:
    reading = _read(one)
    metrics, errors, starts = reading.metrics, reading.errors, reading.starts
    by_rule, by_error = reading.by_rule, reading.by_error
    reasons = [
        f"끝 기울기가 평균 기울기의 {metrics['end_slope_ratio']:.0%}이고, 끝에서 기울기 "
        f"변화는 {metrics['slope_change']:.0%}입니다. 규칙으로는 {TREND_TEXT[by_rule]}입니다."
    ]
    if by_error == "undecided":
        reasons.append("두 식의 적합 오차는 비슷해 어느 쪽인지 가르지 못합니다.")
    else:
        reasons.append(
            f"적합 오차는 Swift {errors[SWIFT]:.2%}, Hockett-Sherby "
            f"{errors[HOCKETT_SHERBY]:.2%}로 {LABEL[LAW_OF[by_error]]} 쪽입니다."
        )

    trend: Trend
    confidence: Confidence
    if by_rule == "undecided":
        clear = (
            one.source == "tensile"
            and by_error == "converging"
            and errors[SWIFT] > FIT_RATIO_CLEAR * errors[HOCKETT_SHERBY]
        )
        trend, confidence = by_error, "medium" if clear else "low"
    elif by_error == by_rule:
        trend, confidence = by_rule, "high"
    elif by_error == "undecided":
        trend, confidence = by_rule, "medium"
    else:
        trend, confidence = by_rule, "low"
    if one.source == "flexural":
        reasons.append("하중-처짐에서 추정한 곡선이라 확신은 「보통」까지만 줍니다.")
        confidence = "medium" if confidence == "high" else confidence
        others = [_read(item).by_rule for item in one.variants]
        if len(one.variants) < len(BEND_KNOTS) - 1 or any(item != by_rule for item in others):
            reasons.append("하중-처짐을 다듬는 방법에 따라 판정이 달라집니다.")
            confidence = "low"

    law = LAW_OF.get(trend)
    first = law or SWIFT
    other = HOCKETT_SHERBY if first == SWIFT else SWIFT
    run = (first,) if confidence != "low" else (first, other)
    if len(run) == 2:
        reasons.append("확실하지 않아 두 식을 모두 맞춰 견줍니다.")
    return Verdict(
        trend=trend,
        law=law,
        confidence=confidence,
        run=run,
        starts=starts,
        reasons=(*reasons, *one.notes),
        metrics=metrics,
        evidence=({"source": one.source, "label": one.label, "trend": trend},),
    )


#: 곡선으로 못 정했을 때 **먼저 돌릴 식**만 바꾸는 재료 계열. 알루미늄 · 구리 같은 FCC 금속은
#: 큰 변형에서 응력이 눕는다고 보고 포화형을 쓴다(ADR 0111). 곡선의 판정을 뒤집지 않는다.
SATURATING_FAMILIES = ("metal.aluminum", "metal.copper")


def _family_first(verdict: Verdict, material_name: str) -> Verdict:
    if verdict.law is not None or not material_name:
        return verdict
    advice = knowledge.advise([material_name])
    if advice.family_id not in SATURATING_FAMILIES:
        return verdict
    return replace(
        verdict,
        run=(HOCKETT_SHERBY, SWIFT),
        reasons=(
            *verdict.reasons,
            f"{advice.label} 계열은 보통 수렴형이라 Hockett-Sherby를 먼저 맞춥니다.",
        ),
    )


SOURCE_TEXT: dict[Source, str] = {"tensile": "인장", "flexural": "굽힘"}


def judge(evidences: Sequence[Evidence], material_name: str = "") -> Verdict:
    """곡선들을 보고 경화식을 고른다. **인장이 있으면 인장으로 정한다.**

    같은 종류가 여럿이면 각각 판정해 모은다. 갈리면 확신을 낮추고 두 식을 모두 돌린다.
    """
    usable = [one for one in evidences if not one.problem]
    skipped = [one for one in evidences if one.problem]
    skipped_text = tuple(
        f"{SOURCE_TEXT[one.source]} 곡선{' ' + one.label if one.label else ''} 제외: "
        f"{one.problem}"
        for one in skipped
    )
    chosen = [one for one in usable if one.source == "tensile"] or usable
    if not chosen:
        nothing = Verdict(
            trend="undecided",
            law=None,
            confidence="low",
            run=(SWIFT, HOCKETT_SHERBY),
            starts={},
            reasons=(*skipped_text, "판정할 곡선이 없어 두 식을 모두 맞춰 견줍니다."),
        )
        return _family_first(nothing, material_name)
    verdicts = [_judge_one(one) for one in chosen]
    # 가장 멀리까지 잰 곡선이 끝 모양을 가장 잘 말한다.
    best = max(verdicts, key=lambda item: item.metrics["plastic_strain_end"])
    seen = tuple(item.evidence[0] for item in verdicts)
    reasons = best.reasons
    if len({item.trend for item in verdicts}) > 1:
        first = best.run[0]
        other = HOCKETT_SHERBY if first == SWIFT else SWIFT
        best = replace(best, confidence="low", run=(first, other))
        reasons = (*reasons, "시험마다 판정이 달라 두 식을 모두 맞춰 견줍니다.")
    source = SOURCE_TEXT[chosen[0].source]
    head = f"{source} 곡선 {len(chosen)}개로 판정했습니다."
    if material_name:
        head = f"{material_name}: {head}"
    whole = replace(best, reasons=(head, *reasons, *skipped_text), evidence=seen)
    return _family_first(whole, material_name)
