"""어느 경화식으로 맞출 것인가 — 재료 전문가(ADR 0111)에게 묻는 자리.

경화 곡선의 기울기가 줄어들며 눕는 재료(수렴형)는 Hockett-Sherby, 계속 오르는 재료(발산형)는
Swift 가 맞는다. 판정은 `matcore.expert.hardening` 이 하고, 여기서는 그 재료의 곡선을
모아 넘기고 답을 실행 기록과 matfit 이 읽는 모양으로 옮긴다.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from matcore.expert import hardening

#: 오차 차이가 이만큼(%p) 안이면 전문가가 먼저 꼽은 식을 쓴다. 시편마다의 흩어짐보다 작은
#: 차이로 식을 바꾸지 않는다 — Hockett-Sherby 는 계수가 하나 많아 늘 조금은 더 잘 맞는다.
TIE_PERCENT = 2.0


@dataclass(frozen=True)
class TensileCurve:
    """같은 재료의 인장 처리 결과 — 있으면 굽힘보다 먼저 본다."""

    label: str
    strain: Sequence[float]
    stress: Sequence[float]


@dataclass(frozen=True)
class Verdict:
    """판정 한 번. `laws` 는 돌릴 식(유리한 것부터), `starts` 는 식마다의 계수 시작값(matfit
    단위), `record` 는 실행 기록에 그대로 남길 것."""

    laws: tuple[str, ...]
    reasons: tuple[str, ...]
    starts: Mapping[str, Mapping[str, float]] = field(default_factory=dict)
    record: Mapping[str, Any] = field(default_factory=dict)


def judge(
    *,
    deflection: Sequence[float],
    force: Sequence[float],
    span: float,
    width: float,
    thickness: float,
    youngs_modulus: float | None,
    tensile: Sequence[TensileCurve] = (),
    material_name: str = "",
) -> Verdict | None:
    """판정할 수 없으면 `None` — 화면이 사람에게 묻는다."""
    try:
        found = hardening.judge(
            [
                *(
                    hardening.from_tensile(one.strain, one.stress, one.label)
                    for one in tensile
                ),
                hardening.from_three_point_bend(
                    force, deflection, span, width, thickness, youngs_modulus
                ),
            ],
            material_name,
        )
    except hardening.ExpertError:
        return None
    return Verdict(
        laws=tuple(hardening.MATFIT_KIND[one] for one in found.run),
        reasons=found.reasons,
        starts={
            hardening.MATFIT_KIND[key]: hardening.to_matfit(key, dict(value))
            for key, value in found.starts.items()
        },
        record=found.as_dict(),
    )
