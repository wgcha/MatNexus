"""matfit 사본과 그것을 부르는 자리(ADR 0110).

    사본    한 글자도 안 고쳐졌다 — 고치면 두 프로그램이 같은 시편에서 다른 값을 낸다
    시작값  곧은 곡선 · 점이 모자란 곡선은 몇 시간 돌리기 전에 거절한다
    실행    가상 솔버로 처음부터 끝까지 — 식 · 표 · 단위, 멈춤, 이어서 돌기

형상 · 재료값은 모두 지어낸 것이다.
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from matcore.inverse import engine, three_point
from matcore.inverse.three_point import InverseError, Setup, Solver

SPAN, WIDTH, THICK = 0.030, 0.010, 0.0015
E = 70e9


def bend_curve(top: float = 0.002, points: int = 200) -> tuple[list[float], list[float]]:
    """처음엔 E 만큼 곧고, 항복 하중 근처에서 눕는 하중-처짐."""
    x = np.linspace(0, top, points)
    slope = 4 * E * WIDTH * THICK**3 / SPAN**3
    limit = 1.4 * 2 * 150e6 * WIDTH * THICK**2 / (3 * SPAN)
    y = slope * x / (1 + (slope * x / limit) ** 4) ** 0.25 * (1 + 20 * x)
    return x.tolist(), y.tolist()


def setup(law: str = "swift") -> Setup:
    x, y = bend_curve()
    return Setup(
        law=law,
        deflection=x,
        force=y,
        width=WIDTH,
        thickness=THICK,
        total_length=0.050,
        span=SPAN,
        support_radius=0.002,
        nose_radius=0.002,
        density=2700.0,
        poisson_ratio=0.33,
    )


@pytest.fixture(autouse=True)
def _own_user_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """matfit 의 동시 해석 자리표를 시험 폴더에 둔다."""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    for name in ("SETTINGS", "LIBRARY", "MACHINE_PROFILE"):
        monkeypatch.setenv(f"AP_PKG_MATFIT_{name}", "")  # 실행이 바꾼 것을 되돌린다


def test_사본은_가져온_그대로다() -> None:
    """사본을 고쳤으면 여기서 멈춘다 — matfit 에서 고치고 `scripts/vendor_matfit.py` 로 다시
    가져온다."""
    facts = engine.source()
    assert facts["fingerprint"] == engine.fingerprint()
    assert len(facts["commit"]) == 40
    assert not (engine.ENGINE_DIR / "ap_pkg_matfit" / "ui").exists()


class Test시작값:
    def test_기울기와_항복을_읽는다(self) -> None:
        found = three_point.estimate(setup("hs"))
        assert found["static_e"] == pytest.approx(E / 1e6, rel=0.1)
        assert 100 < found["sigma_y"] < 250
        assert found["hs_sat"] > found["sigma_y"]

    def test_등록된_탄성률과_판정의_시작값이_먼저다(self) -> None:
        given = replace(setup(), youngs_modulus=72e9, starts={"swift_n": 0.12, "hs_sat": 1.0})
        found = three_point.estimate(given)
        assert found["static_e"] == pytest.approx(72e3)
        assert found["swift_n"] == 0.12
        assert "hs_sat" not in found  # 이 식이 안 쓰는 계수는 안 받는다

    def test_곧은_곡선은_거절한다(self) -> None:
        x = np.linspace(0, 0.001, 50)
        with pytest.raises(InverseError, match="항복이 보이지 않아"):
            three_point.estimate(
                replace(setup(), deflection=x.tolist(), force=(x * 1e5).tolist())
            )

    def test_점이_모자라면_거절한다(self) -> None:
        with pytest.raises(InverseError, match="열 개보다"):
            three_point.estimate(replace(setup(), deflection=[0, 1e-3], force=[0, 10]))

    def test_아래로_누른_장비의_부호를_뒤집는다(self) -> None:
        x, y = bend_curve()
        down = replace(setup(), deflection=[-a for a in x], force=[-b for b in y])
        assert three_point.estimate(down) == pytest.approx(three_point.estimate(setup()))


class Test가상_솔버로_끝까지:
    @pytest.mark.parametrize("law", ["swift", "hs"])
    def test_식과_표가_SI_로_나온다(self, tmp_path: Path, law: str) -> None:
        seen: list[int] = []

        def tick(done: int) -> bool:
            seen.append(done)
            return False

        out = three_point.run(tmp_path / "w", setup(law), Solver("mock"), tick, 0.1)
        assert out.status == "passed", out.message
        assert out.error < 10
        assert 0 < out.jobs_done <= three_point.evaluations(law)
        assert seen and seen == sorted(seen)

        found = out.coefficients
        strain = np.asarray(out.strain)
        if law == "swift":
            expected = found["swift_k"] * (found["swift_e0"] + strain) ** found["swift_n"]
        else:
            gap = found["hs_sat"] - found["sigma_y"]
            expected = found["hs_sat"] - gap * np.exp(-found["hs_m"] * strain ** found["hs_p"])
        assert out.stress == pytest.approx(expected.tolist(), rel=1e-6)
        assert out.youngs_modulus == pytest.approx(E, rel=0.5)
        # 비교 곡선도 m · N 이다.
        assert max(out.measured[0]) == pytest.approx(0.002, rel=0.05)
        assert max(out.measured[1]) == pytest.approx(max(bend_curve()[1]), rel=0.05)
        assert out.simulated[0]
        assert out.tested_strain == pytest.approx(6 * THICK * 0.002 / SPAN**2)

    def test_끝난_폴더를_다시_부르면_새로_풀지_않는다(self, tmp_path: Path) -> None:
        first = three_point.run(tmp_path / "w", setup(), Solver("mock"), every_s=0.1)
        again = three_point.run(tmp_path / "w", setup(), Solver("mock"), every_s=0.1)
        assert again == first
        assert len(list((tmp_path / "w" / "project" / "runs").iterdir())) == 1

    def test_멈추라면_멈춘다(self, tmp_path: Path) -> None:
        out = three_point.run(tmp_path / "w", setup(), Solver("mock"), lambda _: True, 0.02)
        assert out.status == "cancelled"


def test_솔버_설정이_이_실행의_폴더에만_적힌다(tmp_path: Path) -> None:
    solver = Solver("lsdyna", ncpu=4, parallel=2)
    three_point._isolate(tmp_path, solver)
    told: dict[str, Any] = json.loads(
        (tmp_path / "machine_profile.json").read_text(encoding="utf-8")
    )
    mpp = told["execution"]["local_dyna_mpp"]
    assert (mpp["ncpu"], mpp["max_parallel_jobs"]) == (4, 2)
    assert mpp["solver_command"][:2] == ["cmd", "/c"]
    assert Path(mpp["solver_command"][2]).is_file()
    assert mpp["solver_command"][-1] == "i={input}"
