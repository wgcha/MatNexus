"""경화식 판정의 임계값을 가상 곡선으로 점검한다(ADR 0111).

    python scripts/calibrate_hardening_expert.py [tensile|necked|flexural|partial ...]

정답을 아는 곡선(Swift · Hockett-Sherby)을 만들어 잡음을 얹고, 인장 곡선과 3점 굽힘 하중-처짐
양쪽으로 판정이 얼마나 맞는지 센다. 실제 재료 값은 쓰지 않는다 — 계수는 넓은 범위에서 뽑는다.
"""

from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from _console import survive_cp949
from matcore.expert import hardening as h

survive_cp949()

MODULUS = 100e9


def draw(rng: np.random.Generator, law: str, end: float):  # type: ignore[no-untyped-def]
    """경화식 하나. Hockett-Sherby 는 `end` 에서 95% 이상 포화한 것."""
    if law == h.SWIFT:
        k = 500e6
        n, e0 = rng.uniform(0.08, 0.4), 10 ** rng.uniform(-3.3, -1.7)
        return lambda e: k * (e0 + e) ** n
    s0, q = 200e6, 200e6 * rng.uniform(0.15, 1.5)
    p = rng.uniform(0.6, 1.0)
    b = rng.uniform(3.0, 6.0) / end**p
    return lambda e: s0 + q * (1 - np.exp(-b * np.maximum(e, 0) ** p))


def necked(rng: np.random.Generator, law: str):  # type: ignore[no-untyped-def]
    """네킹(dσ/dε = σ)에서 끊긴 인장 곡선. 수렴형도 덜 누운 채 끝난다 — 실제 인장에 가깝다."""
    while True:
        if law == h.SWIFT:
            flow = draw(rng, law, 0.2)
        else:
            q, p, b = (
                200e6 * rng.uniform(0.3, 1.5),
                rng.uniform(0.6, 1.0),
                10 ** rng.uniform(0.5, 1.6),
            )

            def flow(e, q=q, p=p, b=b):  # type: ignore[no-untyped-def]
                return 200e6 + q * (1 - np.exp(-b * np.maximum(e, 0) ** p))

        e = np.linspace(1e-5, 0.6, 6000)
        s = flow(e)
        past = np.flatnonzero(np.gradient(s, e) <= s)
        if past.size and 0.04 < e[past[0]] < 0.4:
            return flow, float(e[past[0]])


def bend(flow, end: float):  # type: ignore[no-untyped-def]
    """보 이론으로 만든 3점 굽힘 하중-처짐 (폭 10 mm · 두께 2 mm). 표면이 `end` 까지 간다."""
    span, width, thick = 0.032, 0.010, 0.002
    plastic = np.concatenate([[0.0], np.geomspace(1e-6, end * 1.5, 800)])
    total = plastic + flow(plastic) / MODULUS
    kappa = np.linspace(0, 2 * end / thick, 1200)
    z = np.linspace(0, thick / 2, 200)
    strain = kappa[:, None] * z[None, :]
    stress = np.where(
        strain < total[0], strain * MODULUS, np.interp(strain, total, flow(plastic))
    )
    moment = 2 * width * np.trapezoid(stress * z, z, axis=1)
    peak = moment[1:]
    sums = np.concatenate(
        [
            [0.0],
            np.cumsum(
                np.diff(moment) * (kappa[1:] * moment[1:] + kappa[:-1] * moment[:-1]) / 2
            ),
        ]
    )[1:]
    sag = span**2 / (4 * peak**2) * sums
    return 4 * peak / span, sag, (span, width, thick)


def main() -> None:
    rng = np.random.default_rng(7)
    for source in sys.argv[1:] or ("tensile", "necked", "flexural", "partial"):
        for noise in (0.0, 0.002, 0.005):
            for law in (h.SWIFT, h.HOCKETT_SHERBY):
                count: Counter[str] = Counter()
                ratios, changes = [], []
                trials = 80
                for _ in range(trials):
                    end = rng.uniform(0.04, 0.25)
                    if source in ("flexural", "partial"):
                        end = rng.uniform(0.03, 0.10)
                    # partial = 표면이 95% 포화의 0.5~0.9 배 변형률에서 끝난 굽힘.
                    reach = rng.uniform(0.5, 0.9) if source == "partial" else 1.0
                    flow = draw(rng, law, end / reach)
                    if source == "necked":
                        flow, end = necked(rng, law)
                    if source in ("tensile", "necked"):
                        e = np.linspace(0.0, end, 400)
                        s = flow(e) * (1 + noise * rng.standard_normal(e.size))
                        one = h.from_tensile(e, s)
                    else:
                        force, sag, (span, width, thick) = bend(flow, end)
                        even = np.linspace(sag[0], sag[-1], 600)
                        load = np.interp(even, sag, force)
                        load = load + noise * load[-1] * rng.standard_normal(load.size)
                        one = h.from_three_point_bend(load, even, span, width, thick, MODULUS)
                    verdict = h.judge([one])
                    if verdict.metrics:
                        ratios.append(verdict.metrics["end_slope_ratio"])
                        changes.append(verdict.metrics["slope_change"])
                    if one.problem:
                        count["판정 불가"] += 1
                    elif len(verdict.run) == 2:
                        count["둘 다"] += 1
                    else:
                        count["맞음" if verdict.law == law else "틀림"] += 1
                spread = np.percentile(ratios, [5, 50, 95]) if ratios else [np.nan] * 3
                change = np.percentile(changes, [5, 50, 95]) if changes else [np.nan] * 3
                print(
                    f"{source:8} 잡음 {noise:.1%} 정답 {law:15} "
                    + " ".join(
                        f"{k} {count[k] / trials:4.0%}"
                        for k in ("맞음", "틀림", "둘 다", "판정 불가")
                    )
                    + f"  끝/평균 {spread[0]:.2f} {spread[1]:.2f} {spread[2]:.2f}"
                    + f"  변화 {change[0]:.2f} {change[1]:.2f} {change[2]:.2f}"
                )


if __name__ == "__main__":
    main()
