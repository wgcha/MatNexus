"""경화식 판정(ADR 0111). 답을 아는 가상 곡선으로 본다 — 실제 재료 값은 쓰지 않는다."""

from __future__ import annotations

import json
from typing import Any

import numpy as np
import pytest

from matcore.expert import hardening as h

type FloatArray = np.ndarray[Any, np.dtype[np.float64]]
MODULUS = 100e9
SPAN, WIDTH, THICK = 0.032, 0.010, 0.002


def swift(e: FloatArray) -> FloatArray:
    return np.asarray(500e6 * (0.005 + e) ** 0.2)


def sherby(e: FloatArray) -> FloatArray:
    return np.asarray(200e6 + 150e6 * (1 - np.exp(-25.0 * np.maximum(e, 0) ** 0.9)))


LAWS = {h.SWIFT: swift, h.HOCKETT_SHERBY: sherby}


def tensile(law: str, end: float = 0.25, label: str = "") -> h.Evidence:
    noise = np.random.default_rng(1).standard_normal(400) * 0.001
    strain = np.linspace(0.0, end, 400)
    return h.from_tensile(strain, LAWS[law](strain) * (1 + noise), label)


def bent(law: str, surface: float = 0.09) -> tuple[FloatArray, FloatArray]:
    """보 이론 정해로 만든 3점 굽힘 (하중, 처짐)."""
    plastic = np.concatenate([[0.0], np.geomspace(1e-6, surface * 1.5, 800)])
    flow = LAWS[law](plastic)
    total = plastic + flow / MODULUS
    kappa = np.linspace(0, 2 * surface / THICK, 1200)
    z = np.linspace(0, THICK / 2, 200)
    strain = kappa[:, None] * z[None, :]
    stress = np.where(strain < total[0], strain * MODULUS, np.interp(strain, total, flow))
    moment: FloatArray = np.asarray(2 * WIDTH * np.trapezoid(stress * z, z, axis=1))
    pieces = np.diff(moment) * (kappa[1:] * moment[1:] + kappa[:-1] * moment[:-1]) / 2
    sag = SPAN**2 / (4 * moment[1:] ** 2) * np.cumsum(pieces)
    even = np.linspace(float(sag[0]), float(sag[-1]), 600)
    return np.interp(even, sag, 4 * moment[1:] / SPAN), even


@pytest.mark.parametrize(
    ("law", "trend", "kind"),
    [(h.SWIFT, "diverging", "swift"), (h.HOCKETT_SHERBY, "converging", "hs")],
)
def test_tensile_picks_the_law_that_made_the_curve(law: str, trend: str, kind: str) -> None:
    verdict = h.judge([tensile(law)])
    assert (verdict.law, verdict.trend, verdict.matfit_kind) == (law, trend, kind)
    assert verdict.run == (law,)
    assert verdict.confidence in ("high", "medium")


def test_bend_estimate_recovers_the_surface_stress() -> None:
    """추정식 자체가 맞는가 — 정해로 만든 하중에서 원래 경화 곡선이 돌아와야 한다."""
    force, sag = bent(h.HOCKETT_SHERBY)
    one = h.from_three_point_bend(force, sag, SPAN, WIDTH, THICK, MODULUS)
    middle = (one.plastic_strain > 0.01) & (one.plastic_strain < 0.06)
    assert int(np.sum(middle)) > 10
    ratio = one.true_stress[middle] / sherby(one.plastic_strain[middle])
    assert np.all(np.abs(ratio - 1) < 0.03)


@pytest.mark.parametrize("law", [h.SWIFT, h.HOCKETT_SHERBY])
def test_bend_never_claims_high_confidence_and_keeps_the_right_law(law: str) -> None:
    force, sag = bent(law)
    verdict = h.judge([h.from_three_point_bend(force, sag, SPAN, WIDTH, THICK, MODULUS)])
    assert law in verdict.run
    assert verdict.confidence != "high"
    assert (len(verdict.run) == 2) == (verdict.confidence == "low")


def test_tensile_wins_over_bend() -> None:
    force, sag = bent(h.SWIFT)
    bend = h.from_three_point_bend(force, sag, SPAN, WIDTH, THICK, MODULUS)
    verdict = h.judge([bend, tensile(h.HOCKETT_SHERBY)])
    assert verdict.law == h.HOCKETT_SHERBY
    assert [one["source"] for one in verdict.evidence] == ["tensile"]


def test_disagreeing_specimens_run_both() -> None:
    verdict = h.judge([tensile(h.SWIFT), tensile(h.HOCKETT_SHERBY)])
    assert verdict.confidence == "low"
    assert set(verdict.run) == {h.SWIFT, h.HOCKETT_SHERBY}


def test_saturating_curve_cut_early_is_not_called_swift_alone() -> None:
    """누울 곡선이 네킹에서 일찍 끊긴 것 — 발산형으로 확정하면 외삽이 크게 틀린다."""
    assert h.HOCKETT_SHERBY in h.judge([tensile(h.HOCKETT_SHERBY, end=0.05)]).run


def test_short_plastic_range_is_refused_with_a_reason() -> None:
    verdict = h.judge([tensile(h.SWIFT, end=0.01, label="A-1")])
    assert verdict.law is None
    assert len(verdict.run) == 2
    assert any("A-1" in one and "제외" in one for one in verdict.reasons)


def test_unusable_bend_does_not_raise() -> None:
    flat = np.ones(100)
    one = h.from_three_point_bend(flat, np.linspace(0, 1e-3, 100), SPAN, WIDTH, THICK)
    assert one.problem
    assert len(h.judge([one]).run) == 2


def test_family_only_orders_the_undecided() -> None:
    assert h.judge([], "Al 6061").run[0] == h.HOCKETT_SHERBY
    assert h.judge([], "모르는 재료").run[0] == h.SWIFT
    # 곡선이 정한 것은 재료 이름이 뒤집지 않는다.
    assert h.judge([tensile(h.SWIFT)], "Al 6061").run == (h.SWIFT,)


def test_record_is_json_and_starts_convert_to_matfit() -> None:
    verdict = h.judge([tensile(h.HOCKETT_SHERBY)])
    record = json.loads(json.dumps(verdict.as_dict(), allow_nan=False))
    assert record["run_matfit"] == ["hs"]
    assert record["rule_version"] == h.RULE_VERSION
    start = h.to_matfit(h.HOCKETT_SHERBY, verdict.starts[h.HOCKETT_SHERBY])
    assert start["sigma_y"] == pytest.approx(200, rel=0.05)
    assert start["hs_sat"] == pytest.approx(350, rel=0.05)
    swift_start = h.to_matfit(h.SWIFT, h.judge([tensile(h.SWIFT)]).starts[h.SWIFT])
    assert swift_start["swift_k"] == pytest.approx(500, rel=0.05)
    assert swift_start["swift_n"] == pytest.approx(0.2, abs=0.02)
