"""matfit 사본과 그것을 부르는 자리(ADR 0110).

    사본    한 글자도 안 고쳐졌다 — 고치면 두 프로그램이 같은 시편에서 다른 값을 낸다
    시작값  곧은 곡선 · 점이 모자란 곡선은 몇 시간 돌리기 전에 거절한다
    실행    가상 솔버로 처음부터 끝까지 — 식 · 표 · 단위, 멈춤, 이어서 돌기

형상 · 재료값은 모두 지어낸 것이다.
"""

from __future__ import annotations

import json
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from matcore.inverse import engine, launch, three_point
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


def fast_curve(noise: float = 0.0) -> tuple[list[float], list[float]]:
    """저장 빈도가 높은 기록 — 앞 30행이 0, 0 이고 변위가 0.001 mm 눈금이라 같은 값이
    이어진다."""
    x, y = (np.asarray(one) for one in bend_curve(points=4000))
    rng = np.random.default_rng(0)
    x = np.round((x + rng.normal(0, noise * 1e-6, x.size)) / 1e-6) * 1e-6
    y = y + rng.normal(0, noise * 0.05, y.size)
    return np.r_[np.zeros(30), x].tolist(), np.r_[np.zeros(30), y].tolist()


class Test저장_빈도가_높은_기록:
    """전에는 변위가 처음 멈춘 행에서 곡선을 잘랐다(2026-12-31, matfit PR 172)."""

    @pytest.mark.parametrize("noise", [0.0, 1.0])
    def test_앞이_0_이고_같은_변위가_이어져도_끝까지_쓴다(
        self, tmp_path: Path, noise: float
    ) -> None:
        x, y = fast_curve(noise)
        given = replace(setup(), deflection=x, force=y)
        out = three_point.run(tmp_path / "w", given, Solver("mock"), every_s=0.1)
        assert out.status == "passed", out.message
        assert max(out.measured[0]) == pytest.approx(0.002, rel=0.01)
        load = next(one for one in out.metrics if one["name"] == "max_load")
        assert load["observed"] == pytest.approx(max(y), rel=0.005)

    def test_가운데서_한_번_멈춰도_뒤를_버리지_않는다(self, tmp_path: Path) -> None:
        """두 점의 변위가 같기만 해도 뒤가 말없이 잘려, 틀린 최대 하중으로 합격했다."""
        x, y = bend_curve()
        x[80] = x[79]
        given = replace(setup(), deflection=x, force=y)
        out = three_point.run(tmp_path / "w", given, Solver("mock"), every_s=0.1)
        assert max(out.measured[0]) == pytest.approx(0.002, rel=0.01)
        load = next(one for one in out.metrics if one["name"] == "max_load")
        assert load["observed"] == pytest.approx(max(y), rel=0.005)

    def test_잡음_한_점을_항복으로_읽지_않는다(self) -> None:
        x, y = fast_curve(1.0)
        noisy = three_point.estimate(replace(setup(), deflection=x, force=y))
        clean = three_point.estimate(setup())
        assert noisy["swift_n"] == pytest.approx(clean["swift_n"], rel=0.3)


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


# --- LS-DYNA 를 띄우는 명령 ----------------------------------------------------------

INTEL = "ls-dyna_mpp_s_R17_winx64_ifort190_avx2_impi2019.exe"
MICROSOFT = "ls-dyna_mpp_s_R17_winx64_ifort190_avx2_msmpi.exe"


def _files(tmp_path: Path, exe: str, mpi: str) -> tuple[str, str]:
    launcher = tmp_path / mpi / "bin" / "mpiexec.exe"
    launcher.parent.mkdir(parents=True, exist_ok=True)
    launcher.touch()
    (tmp_path / exe).touch()
    return str(tmp_path / exe), str(launcher)


def test_실행_파일과_다른_MPI_는_돌리기_전에_말한다(tmp_path: Path) -> None:
    said = launch.problem(*_files(tmp_path, INTEL, "Microsoft MPI"))
    assert said and "Intel MPI 용인데" in said and "Microsoft MPI 의 것" in said
    assert launch.problem(*_files(tmp_path, MICROSOFT, "Microsoft MPI")) is None
    assert launch.problem(*_files(tmp_path, INTEL, "Intel")) is None
    # 경로로 알 수 없으면 막지 않는다.
    assert launch.problem(*_files(tmp_path, INTEL, "tools")) is None


def test_없는_파일과_빠진_mpiexec_도_말한다(tmp_path: Path) -> None:
    exe, _ = _files(tmp_path, INTEL, "Intel")
    assert "mpiexec 경로가 필요" in (launch.problem(exe, "") or "")
    assert "mpiexec 가 없습니다" in (launch.problem(exe, str(tmp_path / "no.exe")) or "")
    assert "실행 파일이 없습니다" in (launch.problem(str(tmp_path / "no.exe"), "") or "")
    smp = tmp_path / "ls-dyna_smp_d_R17.exe"
    smp.touch()
    assert launch.problem(str(smp), "") is None


def test_명령은_MPI_마다_다르다() -> None:
    tail = ["i={input}", "memory={memory}"]
    assert launch.command(MICROSOFT, "m.exe") == ["m.exe", "-n", "{ncpu}", MICROSOFT, *tail]
    assert launch.command(INTEL, "m.exe")[:2] == ["m.exe", "-localonly"]
    assert launch.command("ls-dyna_smp_d.exe", "")[1:3] == ["i={input}", "ncpu={ncpu}"]
    assert launch.is_single(INTEL) and not launch.is_single("ls-dyna_mpp_d_R16_impi.exe")
    # 폴더 이름이 아니라 파일 이름을 본다.
    assert launch.mpi_of_solver(rf"D:\impi2019\{MICROSOFT}") == "msmpi"


@pytest.mark.skipif(sys.platform == "win32", reason="셸 스크립트로 해석 프로그램을 흉내 낸다")
def test_해석이_못_뜨면_프로그램이_남긴_말을_보인다(tmp_path: Path) -> None:
    fake = tmp_path / "Microsoft MPI" / "mpiexec"
    fake.parent.mkdir()
    fake.write_text(
        '#!/bin/sh\nprintf "%s " "$@" > args.txt\necho "msmpi.dll not found" >&2\nexit 1\n'
    )
    fake.chmod(0o755)
    exe = tmp_path / MICROSOFT
    exe.touch()
    solver = Solver("lsdyna", executable=str(exe), mpiexec=str(fake), ncpu=3)
    out = three_point.run(tmp_path / "w", setup(), solver, every_s=0.1)
    assert out.status == "failed" and "msmpi.dll not found" in out.message
    args = next((tmp_path / "w").rglob("args.txt")).read_text()
    assert args.split()[:3] == ["-n", "3", str(exe)] and "memory=200m" in args
