"""어느 경화식으로 맞출 것인가 — **재료 전문가의 판정이 들어올 자리.**

경화 곡선의 기울기가 줄어들며 눕는 재료(수렴형)는 Hockett-Sherby, 계속 오르는 재료(발산형)는
Swift 가 맞는다. 그 판정은 `matcore/expert` 의 재료 전문가가 한다 — 아직 없어서 `judge` 는 늘
모른다고 답하고, 그때는 사람이 고른다.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any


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
) -> Verdict | None:
    """하중-처짐의 모양으로 판정한다. 판정할 수 없으면 `None` — 화면이 사람에게 묻는다."""
    return None
