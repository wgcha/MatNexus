"""3점 굽힘 역공학 — matfit 의 `bending.3point@1` 을 화면 없이 처음부터 끝까지 돌린다(ADR
0110).

## 하는 일

    시편 치수 · 롤러 반지름 · 하중-처짐  →  matfit 프로젝트 하나
    matfit 이 해석을 되풀이하며 경화식 계수를 찾는다(시편 하나에 40~50번)
    가장 잘 맞은 계수  →  탄성계수와 소성변형률-응력 표

**새 계산은 여기 없다.** 형상 · 메쉬 · 덱 · 탐색 · 채점 · 합격 기준 · 경화식 표가 모두 matfit
것이고, 이 파일은 넣을 값을 matfit 단위(mm · N · MPa · ton/mm³)로 옮기고 결과를 SI 로 되돌린다.
여기서 정하는 것은 **탐색을 시작할 값** 하나뿐이다(`estimate`).

## 이어서 돌기

해석 하나에 수 분이 걸려 한 건이 몇 시간이다. 작업 폴더에 matfit 실행 번호를 적어 두므로,
워커가 죽었다 살아나도 같은 폴더로 다시 부르면 끝난 해석을 건너뛰고 이어서 돈다.
"""

from __future__ import annotations

import csv
import json
import math
import os
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from matcore import slopes
from matcore.inverse import engine, launch

PROCEDURE = "bending.3point@1"

#: 경화식 — matfit 이 부르는 이름과 화면에 보이는 이름.
LAWS = {"swift": "Swift", "hs": "Hockett-Sherby"}

#: 식마다 찾는 계수(`재료.이름` 의 이름). 탄성계수도 함께 찾는다.
_KEYS = {
    "swift": ("static_e", "swift_k", "swift_e0", "swift_n"),
    "hs": ("static_e", "sigma_y", "hs_sat", "hs_m", "hs_p"),
}
#: 응력 단위인 계수 — SI 로 되돌릴 때 곱한다.
_STRESS = {"static_e", "swift_k", "sigma_y", "hs_sat"}

_MATERIAL = "specimen"
_CASE = "bend"
_STAGE = "static_fit"
_OBJECTIVE = "bend_no_fracture"

#: 압입 속도(mm/s). 준정적 시험을 짧은 시간으로 줄여 푸는 matfit 기본값이다 — 시험 속도가
#: 아니다.
_PUNCH_SPEED = 100.0

_M_TO_MM = 1e3
_PA_TO_MPA = 1e-6
_KG_M3_TO_TON_MM3 = 1e-12


class InverseError(ValueError):
    """사람이 고칠 수 있는 까닭으로 못 돌린다."""


@dataclass(frozen=True)
class Setup:
    """시험 하나를 해석으로 다시 만드는 데 드는 값. 모두 SI."""

    law: str
    deflection: Sequence[float]
    force: Sequence[float]
    width: float
    thickness: float
    total_length: float
    span: float
    support_radius: float
    nose_radius: float
    density: float
    poisson_ratio: float
    youngs_modulus: float | None = None
    """이미 낸 굽힘 탄성률. 있으면 탐색을 여기서 시작한다 — 고정하는 것은 아니다."""
    starts: Mapping[str, float] = field(default_factory=dict)
    """재료 전문가가 짚어 준 계수 시작값(matfit 이름 · matfit 단위). 없는 것은 곡선에서
    어림한다."""


@dataclass(frozen=True)
class Solver:
    """해석 프로그램을 어떻게 부르는가. `kind` 는 `lsdyna` 또는 `mock`(시험용 가상 솔버)."""

    kind: str
    command: str = ""
    """부르는 파일(배치). 있으면 이것만 쓴다 — MPI 도 그 안에서 정한다."""
    executable: str = ""
    """LS-DYNA 실행 파일. 있으면 명령을 여기서 만든다(`launch`)."""
    mpiexec: str = ""
    memory: str = "200m"
    """LS-DYNA 의 `memory=` — 단위는 워드다(단정밀도 4 B · 배정밀도 8 B)."""
    ncpu: int = 2
    parallel: int = 1
    timeout_s: float = 7200.0


@dataclass(frozen=True)
class Outcome:
    """한 경화식으로 맞춘 결과. 모두 SI.

    `status` — `passed` 합격 기준 안 · `blocked` 끝까지 돌았지만 기준 밖 · `cancelled` 사람이
    멈춤 · `failed` 해석이나 탐색이 실패.
    """

    status: str
    law: str
    message: str = ""
    jobs_done: int = 0
    coefficients: Mapping[str, float] = field(default_factory=dict)
    youngs_modulus: float | None = None
    strain: tuple[float, ...] = ()
    stress: tuple[float, ...] = ()
    measured: tuple[tuple[float, ...], tuple[float, ...]] = ((), ())
    simulated: tuple[tuple[float, ...], tuple[float, ...]] = ((), ())
    metrics: tuple[Mapping[str, Any], ...] = ()
    r2: float | None = None
    tested_strain: float | None = None
    """시험에서 바깥 표면이 겪은 굽힘 변형률. 표의 그 너머는 식을 늘인 것이다."""

    @property
    def error(self) -> float:
        """식 둘을 견줄 때 쓰는 값 — 지표 오차 중 가장 큰 것(%)."""
        found = [
            float(one["error_pct"]) for one in self.metrics if one["error_pct"] is not None
        ]
        return max(found) if found else math.inf


def evaluations(law: str) -> int:
    """이 식으로 맞출 때 많아야 몇 번 해석하는가 — matfit 의 기본 규칙."""
    return max(12, 10 * len(_KEYS[law]))


def estimate(setup: Setup) -> dict[str, float]:
    """탐색을 시작할 값(matfit 단위). **결과가 아니다** — 이 값의 0.5~2배 안을 matfit 이
    찾는다.

    바깥 표면의 굽힘 응력 3FL/2bh² 과 변형률 6hδ/L² 로 어림한다. 항복한 뒤에는 응력이 두께에
    퍼지므로 이 응력은 실제보다 크다(직사각형 단면에서 많아야 1.5배) — 그만큼 나눠 시작한다.
    """
    x, y = _clean(setup.deflection, setup.force)
    span, width, thick = setup.span, setup.width, setup.thickness
    strain = 6 * thick * x / span**2
    stress = 3 * y * span / (2 * width * thick**2) * _PA_TO_MPA
    top = float(stress.max())
    early = (stress >= 0.05 * top) & (stress <= 0.3 * top) & (np.arange(len(x)) <= y.argmax())
    if early.sum() < 3:
        raise InverseError(
            "하중-처짐의 앞쪽 점이 모자라 기울기를 읽지 못합니다 — 최대 하중의 5 ~ 30 % "
            "사이에 점이 셋 이상 있어야 합니다."
        )
    slope, start = np.polyfit(strain[early], stress[early], 1)
    if slope <= 0:
        raise InverseError("하중이 처짐과 함께 늘지 않습니다 — 하중과 처짐 채널을 확인하세요.")
    strain = strain + start / slope  # 처짐의 영점 — 처음 닿을 때의 늘어짐을 뺀다
    bent = slopes.first_reach(
        (stress < 0.97 * slope * strain) & (stress > 0.3 * top) & (strain > 0), 1
    )  # 저장 빈도가 높으면 잡음 한 점이 먼저 걸린다 — 이어서 벗어난 자리를 본다
    if bent is None:
        raise InverseError(
            "하중-처짐이 끝까지 곧습니다 — 항복이 보이지 않아 소성 곡선을 찾을 수 없습니다."
        )
    first = float(stress[bent])
    end = max(top / 1.4, 1.02 * first)
    reach = max(float(strain.max()) - end / slope, 1e-3)
    modulus = (setup.youngs_modulus or 0) * _PA_TO_MPA or float(slope)
    found = {"static_e": modulus}
    if setup.law == "swift":
        base = 0.005
        power = math.log(end / first) / math.log((base + reach) / base)
        power = min(max(power, 0.02), 0.5)
        found |= {"swift_e0": base, "swift_n": power, "swift_k": end / (base + reach) ** power}
    else:
        found |= {
            "sigma_y": first,
            "hs_sat": 1.1 * end,
            "hs_p": 0.8,
            "hs_m": 2.0 / reach**0.8,
        }
    known = {key: float(value) for key, value in setup.starts.items() if key in found}
    return found | known


def run(
    work: Path,
    setup: Setup,
    solver: Solver,
    tick: Callable[[int], bool] = lambda _done: False,
    every_s: float = 2.0,
) -> Outcome:
    """맞춘다. `tick(끝난 해석 수)` 를 `every_s` 마다 부르고, 참을 돌려주면 멈춘다.

    `work` 는 이 실행만 쓰는 폴더다. 같은 폴더로 다시 부르면 이어서 돈다.
    """
    if setup.law not in LAWS:
        raise InverseError(f"모르는 경화식입니다: {setup.law}")
    starts = estimate(setup)
    _isolate(work, solver)
    engine.attach()
    from ap_pkg_matfit.application.events import TERMINAL, RunStatus
    from ap_pkg_matfit.application.run_service import RunRequest
    from ap_pkg_matfit.bootstrap import AppOverrides, build_app

    root = work / "project"
    profile = "mock_test" if solver.kind == "mock" else "local_dyna_mpp"
    note = work / "matfit-run.json"

    def app() -> Any:
        return build_app(root, profile, AppOverrides(launch_worker=False))

    if note.exists():
        run_id = json.loads(note.read_text(encoding="utf-8"))["run_id"]
        made = app()
        if made.run_service.status(run_id).status == RunStatus.INTERRUPTED:
            made.run_service.resume(run_id)
    else:
        root.mkdir(parents=True, exist_ok=True)
        made = app()
        _prepare(made, root, setup, starts, profile)
        run_id = str(made.run_service.submit(RunRequest("recipe", "recipes/bend.yaml")))
        note.write_text(json.dumps({"run_id": run_id}), encoding="utf-8")

    trouble: list[BaseException] = []
    finished = threading.Event()

    def solve() -> None:
        # 해석은 다른 스레드가 돈다 — 그 사이 여기서 진행을 알리고 멈춤을 받는다.
        try:
            mine = app()
            while mine.run_service.status(run_id).status not in TERMINAL:
                if mine.worker.run_once() is None and finished.wait(every_s):
                    return
        except BaseException as exc:
            trouble.append(exc)

    thread = threading.Thread(target=solve, name="matfit", daemon=True)
    thread.start()
    asked = False
    while thread.is_alive():
        thread.join(every_s)
        if tick(int(made.run_service.status(run_id).done_count)) and not asked:
            made.run_service.cancel(run_id)
            asked = True
    if trouble:
        raise trouble[0]
    return _collect(made, root / "runs" / run_id, run_id, setup)


def _clean(x: Sequence[float], y: Sequence[float]) -> tuple[Any, Any]:
    xs, ys = np.asarray(x, dtype=float), np.asarray(y, dtype=float)
    keep = np.isfinite(xs) & np.isfinite(ys)
    xs, ys = xs[keep], ys[keep]
    if len(xs) < 10:
        raise InverseError("하중-처짐 점이 열 개보다 적습니다.")
    if ys[np.abs(ys).argmax()] < 0:
        ys = -ys
    if xs[np.abs(xs).argmax()] < 0:
        xs = -xs
    return xs - xs[0], ys


def _isolate(work: Path, solver: Solver) -> None:
    """matfit 이 쓰는 사용자 설정 · 라이브러리를 이 실행의 폴더로 돌린다.

    그냥 두면 같은 PC 에 깔린 matfit 의 설정(솔버 경로 · 탐색 범위 규칙 · 재료 이력)이 섞여,
    같은 시험이 서버마다 다르게 풀린다."""
    work.mkdir(parents=True, exist_ok=True)
    os.environ["AP_PKG_MATFIT_SETTINGS"] = str(work / "settings" / "settings.json")
    os.environ["AP_PKG_MATFIT_LIBRARY"] = str(work / "settings" / "library")
    machine = work / "machine_profile.json"
    os.environ["AP_PKG_MATFIT_MACHINE_PROFILE"] = str(machine)
    mpp: dict[str, Any] = {
        "ncpu": solver.ncpu,
        "memory": solver.memory,
        "max_parallel_jobs": solver.parallel,
        "job_timeout_s": solver.timeout_s,
    }
    if solver.executable and not solver.command:
        mpp["solver_command"] = launch.command(solver.executable, solver.mpiexec)
        launch.add_to_path(launch.library_folders(solver.mpiexec))
    else:
        command = solver.command or str(engine.ENGINE_DIR / "dyna" / "run_lsdyna_mpp.bat")
        batch = command.lower().endswith((".bat", ".cmd"))
        mpp["solver_command"] = [*(("cmd", "/c") if batch else ()), command, "i={input}"]
    machine.write_text(json.dumps({"execution": {"local_dyna_mpp": mpp}}), encoding="utf-8")


def _prepare(
    app: Any, root: Path, setup: Setup, starts: Mapping[str, float], profile: str
) -> None:
    from ap_pkg_matfit.application.curve_table import TableMapping
    from ap_pkg_matfit.application.project_service import PROJECT_SCHEMA, ProjectManifest
    from ap_pkg_matfit.domain import units
    from ap_pkg_matfit.domain.geometry import Layer, PackageSpec
    from ap_pkg_matfit.domain.materials import ParameterSet
    from ap_pkg_matfit.domain.specimens import CaseSpec, Specimen

    projects = app.project_service
    made = projects.init_project("bend", "bend")
    layer = Layer(_MATERIAL, setup.thickness * _M_TO_MM, _MATERIAL, material_model="plastic")
    case = CaseSpec(
        _CASE,
        "one",
        PROCEDURE,
        "jig.3pt.std@1",
        "front",
        None,
        "fit",
        (("end_time", 0.01), ("velocity", _PUNCH_SPEED)),
        jig_overrides=(
            ("punch_radius_mm", setup.nose_radius * _M_TO_MM),
            ("support_radius_mm", setup.support_radius * _M_TO_MM),
            ("support_span_mm", setup.span * _M_TO_MM),
        ),
    )
    baseline = {
        "rho": setup.density * _KG_M3_TO_TON_MM3,
        "nu": setup.poisson_ratio,
        **starts,
    }
    bounds: tuple[tuple[str, float, float], ...] = ()
    if setup.law == "hs":
        # 포화 응력이 항복 응력보다 낮은 조합이 하나라도 나오면 matfit 이 실행을 멈춘다. 자동
        # 범위(0.5 ~ 2배)는 둘이 겹치므로 가운데서 갈라 준다.
        low, high = starts["sigma_y"], starts["hs_sat"]
        middle = math.sqrt(low * high)
        bounds = (
            (f"{_MATERIAL}.hs_sat", middle * 1.001, high * 2),
            (f"{_MATERIAL}.sigma_y", low * 0.5, middle * 0.999),
        )
    projects.save(
        ProjectManifest(
            schema_version=PROJECT_SCHEMA,
            project_id=made.project_id,
            name=made.name,
            unit_system=units.REQUIRED_UNIT_SYSTEM,
            packages=(
                PackageSpec(
                    "strip", setup.total_length * _M_TO_MM, setup.width * _M_TO_MM, (layer,)
                ),
            ),
            specimens=(Specimen("one", "strip"),),
            cases=(case,),
            baseline=ParameterSet.of(
                {f"{_MATERIAL}.{key}": value for key, value in baseline.items()}
            ),
            search_bounds=bounds,
            default_profile=profile,
            bounds_auto=True,
        )
    )
    x, y = _clean(setup.deflection, setup.force)
    table = root.parent / "measured.csv"
    with table.open("w", encoding="utf-8", newline="") as out:
        writer = csv.writer(out)
        writer.writerow(["deflection", "force"])
        writer.writerows(
            (f"{a * _M_TO_MM:.9g}", f"{b:.9g}") for a, b in zip(x, y, strict=True)
        )
    projects.import_table(
        [table], TableMapping("deflection", "force", "displacement", "mm", "N"), _CASE
    )
    # 소성 곡선만 찾으므로 채점은 강성과 최대 하중으로 한다. 기본 채점은 파손 변위까지 보는데,
    # 부러지지 않은 시편에는 그 값이 없어 첫 해석 뒤에 실행이 멈춘다.
    objective = {
        "curve": "force_displacement",
        "metrics": [
            {"name": name, "weight": 1.0, "required_pct": 10.0, "challenge_pct": 5.0}
            for name in ("stiffness", "max_load")
        ],
        "r2_weight": 0.5,
        "failure_weight": 0.0,
        "failure_required": False,
        "min_overlap_fraction": 0.5,
        "stiffness_fraction": 0.2,
    }
    folder = root / "config" / "profiles" / "objectives"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{_OBJECTIVE}.json").write_text(json.dumps(objective), encoding="utf-8")
    keys = ", ".join(f"{_MATERIAL}.{key}" for key in _KEYS[setup.law])
    (root / "recipes").mkdir(exist_ok=True)
    (root / "recipes" / "bend.yaml").write_text(
        f"""schema_version: 1
id: bend
revision: 1
seed: 7
execution_profile: {profile}
project_inputs:
  package: strip
  material_model: plastic_erosion@1
  mesh: aligned_hexa_v1
stages:
  - id: {_STAGE}
    test: {PROCEDURE}
    cases: [{_CASE}]
    material_keys: [{keys}]
    optimizer:
      id: adaptive_lhs@3
      max_evaluations: {evaluations(setup.law)}
    objective: {_OBJECTIVE}
    gate: {{policy: stop, profile: bending_qualification_v1}}
publish:
  approval_mode: manual
  outputs: [csv]
  retention_profile: keep_best_and_failed
""",
        encoding="utf-8",
        newline="\n",
    )


def _collect(app: Any, folder: Path, run_id: str, setup: Setup) -> Outcome:
    from ap_pkg_matfit.application.events import RunStatus
    from ap_pkg_matfit.domain.hardening import law_from_params

    summary = app.run_service.status(run_id)
    done = int(summary.done_count)
    if summary.status == RunStatus.CANCELLED:
        return Outcome("cancelled", setup.law, "사람이 멈췄습니다.", done)
    result_file = folder / "results" / "stage1" / "stage_result.json"
    result = (
        json.loads(result_file.read_text(encoding="utf-8")) if result_file.exists() else {}
    )
    # 해석이 하나도 못 끝났으면 matfit 은 「기준 밖」 으로 닫고 가장 나은 값을 비워 둔다.
    if summary.status == RunStatus.FAILED or not result.get("best_parameters"):
        said = " ".join(one for one in (_why(app, run_id), _solver_said(folder)) if one)
        return Outcome("failed", setup.law, said, done)
    best = {
        name.split(".", 1)[1]: float(value)
        for name, value in result["best_parameters"]["values"]
    }
    law, problems = law_from_params({k: v for k, v in best.items() if k != "static_e"})
    if law is None:
        raise RuntimeError(f"경화식을 만들지 못했습니다: {problems}")
    strain, stress = law.table()
    shown: dict[str, Any] = next(iter(result["best_evaluations"]), {})
    gate = json.loads(
        (folder / "results" / "stage1" / "gate.json").read_text(encoding="utf-8")
    )
    curves: dict[str, tuple[list[float], list[float]]] = {
        "observed": ([], []),
        "simulated": ([], []),
    }
    with (folder / "results" / "stage1" / "best_curves.csv").open(encoding="utf-8") as lines:
        for row in csv.DictReader(lines):
            xs, ys = curves[row["source"]]
            xs.append(float(row["x"]) / _M_TO_MM)
            ys.append(float(row["y"]))
    x, _ = _clean(setup.deflection, setup.force)
    passed = gate["outcome"] == "passed"
    return Outcome(
        status="passed" if passed else "blocked",
        law=setup.law,
        message="" if passed else "하중-처짐 오차가 matfit 의 합격 기준(10 %)을 넘었습니다.",
        jobs_done=done,
        coefficients={
            key: value / _PA_TO_MPA if key in _STRESS else value for key, value in best.items()
        },
        youngs_modulus=best["static_e"] / _PA_TO_MPA,
        strain=tuple(float(one) for one in strain),
        stress=tuple(float(one) / _PA_TO_MPA for one in stress),
        measured=(tuple(curves["observed"][0]), tuple(curves["observed"][1])),
        simulated=(tuple(curves["simulated"][0]), tuple(curves["simulated"][1])),
        metrics=tuple(
            {
                "name": one["name"],
                "observed": one["observed"] * (_M_TO_MM if one["name"] == "stiffness" else 1),
                "simulated": one["simulated"]
                * (_M_TO_MM if one["name"] == "stiffness" else 1),
                "si_unit": "N/m" if one["name"] == "stiffness" else "N",
                "error_pct": one["rel_error_pct"],
            }
            for one in shown.get("metrics", [])
        ),
        r2=shown.get("r2"),
        tested_strain=float(6 * setup.thickness * x.max() / setup.span**2),
    )


def _why(app: Any, run_id: str) -> str:
    """matfit 이 남긴 마지막 까닭 — 사람이 읽을 한 줄."""
    said = [
        str(one.detail)
        for one in app.run_service.events(run_id, 0)
        if getattr(one, "detail", "")
    ]
    return said[-1] if said else "matfit 실행이 실패했습니다."


def _solver_said(folder: Path) -> str:
    """실패한 해석이 마지막으로 남긴 줄. MPI · 라이선스 문제는 여기에만 까닭이 있다."""
    for log in sorted(
        folder.glob("jobs/*/attempt-*/solver.std*.log"),
        key=lambda one: one.stat().st_mtime,
        reverse=True,
    ):
        lines = log.read_bytes().decode("utf-8", errors="replace").splitlines()
        kept = [one.strip() for one in lines if one.strip()]
        if kept:
            return f"해석 프로그램의 마지막 말: {' / '.join(kept[-3:])[:400]}"
    return ""
